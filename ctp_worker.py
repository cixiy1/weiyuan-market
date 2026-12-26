"""Isolated read-only CTP process. Only accept commands on inherited stdin."""

import json
import os
import sys
from tempfile import TemporaryDirectory
from threading import Lock

import ctp

from ctp_model import instrument, quote, validate

lock = Lock()


def emit(event, **fields):
    with lock:
        print(
            "WY:"
            + json.dumps(
                {"event": event, **fields}, ensure_ascii=True, allow_nan=False
            ),
            flush=True,
        )


def error_code(info):
    return info.ErrorID if info else 0


class Market(ctp.CThostFtdcMdSpi):
    def __init__(self, api, cfg):
        super().__init__()
        self.api = api
        self.cfg = cfg
        self.mapping = {}
        self.active = False

    def OnFrontConnected(self):
        emit("md", state="前置已连接，等待登录")
        login(self, "md")

    def OnFrontDisconnected(self, reason):
        self.active = False
        emit("disconnect", reason=reason)

    def OnRspUserLogin(self, reply, info, request, last):
        if error_code(info):
            emit("failure", state="行情登录失败", code=error_code(info))
            return
        self.active = True
        emit("ready")
        self.subscribe(list(self.mapping))

    def subscribe(self, names):
        if names and self.active:
            rc = self.api.SubscribeMarketData(names)
            if rc:
                emit("md", state=f"订阅请求失败 {rc}")

    def watch(self, codes):
        wanted = {s: c for c in codes if (s := instrument(c))}
        removed = self.mapping.keys() - wanted.keys()
        added = wanted.keys() - self.mapping.keys()
        self.mapping = wanted
        if self.active and removed:
            self.api.UnSubscribeMarketData(sorted(removed))
        self.subscribe(sorted(added))

    def OnRspSubMarketData(self, data, info, request, last):
        if error_code(info):
            emit("md", state=f"订阅失败 {error_code(info)}")
        elif data and data.InstrumentID in self.mapping:
            emit("subscribed", symbol=self.mapping[data.InstrumentID])

    def OnRspError(self, info, request, last):
        emit("failure", state="行情接口异常", code=error_code(info))

    def OnRtnDepthMarketData(self, data):
        code = self.mapping.get(data.InstrumentID) if data else None
        if code:
            q = quote(data, code)
            if q:
                emit("tick", symbol=code, quote=q)


def login(spi, channel):
    x = ctp.CThostFtdcReqUserLoginField()
    x.BrokerID = spi.cfg["broker"]
    x.UserID = spi.cfg["user"]
    x.Password = spi.cfg["password"]
    rc = spi.api.ReqUserLogin(x, 2)
    if rc:
        emit("failure", state=channel + " 登录请求失败", code=rc)


class Account(ctp.CThostFtdcTraderSpi):
    """No settlement confirmation, order, cancel, or transfer methods."""

    def __init__(self, api, cfg):
        super().__init__()
        self.api = api
        self.cfg = cfg
        self.active = False
        self.rows = []
        self.seq = 2

    def OnFrontConnected(self):
        emit("td", state="前置已连接，等待认证")
        x = ctp.CThostFtdcReqAuthenticateField()
        x.BrokerID = self.cfg["broker"]
        x.UserID = self.cfg["user"]
        x.AppID = self.cfg["app"]
        x.AuthCode = self.cfg["auth"]
        rc = self.api.ReqAuthenticate(x, 1)
        if rc:
            emit("failure", state="认证请求失败", code=rc)

    def OnRspAuthenticate(self, data, info, request, last):
        if error_code(info):
            emit("failure", state="认证失败", code=error_code(info))
        else:
            login(self, "td")

    def OnRspUserLogin(self, data, info, request, last):
        if error_code(info):
            emit("failure", state="账户登录失败", code=error_code(info))
            return
        self.active = True
        emit("account_ready")

    def OnFrontDisconnected(self, reason):
        self.active = False
        emit("td_disconnect", reason=reason)

    def OnRspError(self, info, request, last):
        emit("td", state=f"查询错误 {error_code(info)}")

    def query(self, kind):
        if not self.active:
            return
        self.seq += 1
        if kind == "cash":
            x = ctp.CThostFtdcQryTradingAccountField()
            x.CurrencyID = "CNY"
            fn = self.api.ReqQryTradingAccount
        else:
            x = ctp.CThostFtdcQryInvestorPositionField()
            self.rows = []
            fn = self.api.ReqQryInvestorPosition
        x.BrokerID = self.cfg["broker"]
        x.InvestorID = self.cfg["user"]
        rc = fn(x, self.seq)
        if rc:
            emit("td", state=f"查询未受理 {rc}")

    def OnRspQryTradingAccount(self, data, info, request, last):
        if not self.active or request != self.seq:
            return
        if error_code(info) or not data:
            emit("td", state=f"资金查询无结果 {error_code(info)}")
        elif data.CurrencyID == "CNY":
            if not all(
                abs(x) < 1e16 for x in (data.Balance, data.Available, data.CurrMargin)
            ):
                emit("td", state="资金字段无效")
                return
            emit(
                "cash",
                balance=data.Balance,
                available=data.Available,
                margin=data.CurrMargin,
            )

    def OnRspQryInvestorPosition(self, data, info, request, last):
        if not self.active or request != self.seq:
            return
        if error_code(info):
            emit("td", state=f"持仓查询失败 {error_code(info)}")
            return
        if data and data.Position:
            side = {ctp.THOST_FTDC_PD_Long: "多", ctp.THOST_FTDC_PD_Short: "空"}.get(
                data.PosiDirection, "净"
            )
            self.rows.append(
                [
                    data.InstrumentID,
                    side,
                    data.Position,
                    data.TodayPosition,
                    data.PositionProfit if abs(data.PositionProfit) < 1e16 else None,
                ]
            )
        if last:
            emit("positions", rows=self.rows)


def run():
    first = json.loads(sys.stdin.buffer.readline())
    if first.get("op") == "version":
        emit(
            "version",
            md=ctp.CThostFtdcMdApi.GetApiVersion(),
            td=ctp.CThostFtdcTraderApi.GetApiVersion(),
        )
        return
    cfg = validate(first)
    with TemporaryDirectory(prefix="wy-ctp-") as tmp:
        os.chdir(tmp)
        os.mkdir("md")
        os.mkdir("td")
        md = Market(
            ctp.CThostFtdcMdApi.CreateFtdcMdApi("md/", False, False, cfg["production"]),
            cfg,
        )
        md.watch(cfg["watch"])
        sessions = [(md, "md")]
        if cfg.get("td"):
            td = Account(
                ctp.CThostFtdcTraderApi.CreateFtdcTraderApi("td/", cfg["production"]),
                cfg,
            )
            sessions.append((td, "td"))
        try:
            for spi, channel in sessions:
                spi.api.RegisterSpi(spi)
                spi.api.RegisterFront(cfg[channel])
                spi.api.Init()
                emit(channel, state="连接中")
            for line in sys.stdin.buffer:
                msg = json.loads(line)
                if msg["op"] == "stop":
                    break
                if msg["op"] == "watch":
                    md.watch(msg["watch"])
                if msg["op"] in ("cash", "positions") and cfg.get("td"):
                    td.query(msg["op"])
        finally:
            for spi, _ in sessions:
                spi.api.RegisterSpi(None)
                spi.api.Release()
            os.chdir(os.path.dirname(tmp))


if __name__ == "__main__":
    run()
