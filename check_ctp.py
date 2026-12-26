"""Read-only CTP integration checks. No external broker or user ledger needed."""

import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch

import ctp
from PySide6.QtWidgets import QApplication

from ctp_model import CN, instrument
from ctp_worker import Account, Market
from futures_panel import FuturesPanel


def fixture():
    return {
        "user": "offline",
        "password": "local-test",
        "broker": "9999",
        "app": "simnow_client_test",
        "auth": "0" * 16,
        "md": "tcp://127.0.0.1:1",
        "td": "tcp://127.0.0.1:1",
        "watch": ["RB0", "RB2705", "IO2701P3900"],
        "production": False,
    }


def test_callbacks():
    cfg = fixture()
    assert instrument("RB0") is None
    assert instrument("IO2701P3900") == "IO2701-P-3900"
    assert instrument("M2705C3000") == "m2705-C-3000"
    assert instrument("TA2705") == "TA705"
    assert instrument("RB2705P3000") == "rb2705P3000"
    api = Mock()
    for name in (
        "ReqUserLogin",
        "ReqAuthenticate",
        "SubscribeMarketData",
        "ReqQryTradingAccount",
        "ReqQryInvestorPosition",
    ):
        getattr(api, name).return_value = 0
    md = Market(api, cfg)
    td = Account(api, cfg)
    events = []
    with patch(
        "ctp_worker.emit", lambda event, **kw: events.append({"event": event, **kw})
    ):
        md.watch(cfg["watch"])
        md.OnFrontConnected()
        api.SubscribeMarketData.assert_not_called()
        md.OnRspUserLogin(None, Obj(ErrorID=3), 2, True)
        assert events[-1]["event"] == "failure" and not md.active
        api.SubscribeMarketData.assert_not_called()
        md.OnRspUserLogin(None, None, 2, True)
        api.SubscribeMarketData.assert_called_once_with(["rb2705", "IO2701-P-3900"])
        md.OnRspSubMarketData(Obj(InstrumentID="rb2705"), None, 3, True)
        md.OnRtnDepthMarketData(
            Obj(
                InstrumentID="rb2705",
                ActionDay="20261225",
                UpdateTime="09:30:01",
                UpdateMillisec=500,
                LastPrice=3100,
                PreSettlementPrice=3000,
                BidPrice1=3099,
                AskPrice1=sys.float_info.max,
                Volume=10,
                OpenInterest=12,
            )
        )
        assert events[-1]["quote"]["ask"] == 0 and events[-1]["quote"][
            "stamp"
        ].endswith(".500000+08:00")
        md.watch(["RB2705"])
        api.UnSubscribeMarketData.assert_called_once_with(["IO2701-P-3900"])
        md.OnFrontDisconnected(123)
        md.OnRspUserLogin(None, None, 4, True)
        assert api.SubscribeMarketData.call_count == 2
        td.OnFrontConnected()
        td.OnRspAuthenticate(None, Obj(ErrorID=63), 1, True)
        assert events[-1]["event"] == "failure"
        assert api.ReqUserLogin.call_count == 1
        td.OnRspAuthenticate(None, None, 1, True)
        td.OnRspUserLogin(None, None, 2, True)
        td.query("cash")
        td.OnRspQryTradingAccount(
            Obj(Balance=12345, Available=9750, CurrMargin=2595, CurrencyID="CNY"),
            None,
            3,
            True,
        )
        td.query("positions")
        td.OnRspQryInvestorPosition(
            Obj(
                InstrumentID="rb2705",
                PosiDirection=ctp.THOST_FTDC_PD_Long,
                Position=2,
                TodayPosition=1,
                PositionProfit=350,
            ),
            None,
            4,
            True,
        )
        assert events[-1]["rows"] == [["rb2705", "多", 2, 1, 350]]
        assert events[-2]["available"] == 9750
        assert not any(x in json.dumps(events) for x in ("offline", "local-test"))
        assert all(
            m[0]
            in {
                "ReqUserLogin",
                "ReqAuthenticate",
                "SubscribeMarketData",
                "UnSubscribeMarketData",
                "ReqQryTradingAccount",
                "ReqQryInvestorPosition",
            }
            for m in api.mock_calls
        )
    print("CTP callbacks PASS")


def test_panel(binary=None):
    app = QApplication.instance() or QApplication([])
    with TemporaryDirectory() as tmp, ThreadPoolExecutor(2) as pool:
        w = FuturesPanel(Obj(pool=pool), Path(tmp) / "account.json")
        b = w.broker
        e = w.engine
        c = "RB2705"
        e.configure(c, {"price": 100})
        e.arm(True)
        e.agent_write = True
        for k, v in fixture().items():
            if k in b.fields:
                b.fields[k].setText(v)
        if binary:
            with (
                patch.object(sys, "executable", str(Path(binary).resolve())),
                patch.object(sys, "frozen", True, create=True),
            ):
                b.connect_ctp()
        else:
            b.connect_ctp()
        deadline = time.monotonic() + 10
        while "连接中" not in b.td.text():
            app.processEvents()
            time.sleep(0.03)
            assert time.monotonic() < deadline, (b.td.text(), b.note.text())
        assert not e.running and not e.agent_write and e.feed == "ctp"
        assert not b.fields["password"].text()
        b.handle({"event": "ready"})
        now = datetime.now(CN) - timedelta(seconds=3)

        def push(n, price):
            b.handle(
                {
                    "event": "tick",
                    "symbol": c,
                    "quote": {
                        "stamp": (now + timedelta(milliseconds=n)).isoformat(),
                        "last": price,
                        "volume": 20,
                        "name": c,
                        "oi": 10,
                        "bid": 99,
                        "ask": 101,
                        "pct": 0.2,
                    },
                }
            )

        push(0, 90)
        w.toggle()
        # When the Mac wakes the first new tick may be queued before paint_market.
        e.agent_write = True
        b.last_tick -= 20
        e.quotes[c]["stamp"] -= timedelta(seconds=20)
        push(250, 101)
        assert not e.running and not e.agent_write and not e.book["trades"], (
            "recovery tick executed"
        )
        w.toggle()
        b.received_at -= timedelta(seconds=60)
        push(350, 101)
        assert not e.running and not e.book["trades"]
        w.toggle()
        push(500, 100)
        push(500, 105)
        assert len(e.book["trades"]) == 1
        push(1000, 105)
        assert len(e.book["trades"]) == 2
        b.handle({"event": "account_ready"})
        b.handle(
            {"event": "cash", "balance": 555555.5, "margin": 500, "available": 555055.5}
        )
        assert "555555.5" not in json.dumps(e.api({"op": "snapshot"}), default=str)
        b.handle({"event": "positions", "rows": [["rb2705", "多", 1, 1, 120]]})
        assert b.positions.rowCount() == 1 and "555,555" in b.funds.text()
        b.last_cash -= 25
        b.last_positions -= 25
        e.agent_write = True
        b.last_tick -= 17
        e.quotes[c]["stamp"] -= timedelta(seconds=17)
        b.paint_market()
        assert not b.positions.rowCount() and "未更新" in b.funds.text()
        assert not e.running and not e.agent_write
        w.toggle()
        assert not e.running
        push(1800, 104)
        assert not e.running
        w.toggle()
        assert e.running
        b.handle({"event": "disconnect", "reason": 1})
        assert not e.running and not e.quotes
        b.handle({"event": "failure", "code": 3, "state": "行情登录失败"})
        assert "失败" in b.note.text()
        assert e.feed == "sina" and not b.proc
        assert not any(
            key in e.path.read_text() for key in ("offline", "local-test", "555555.5")
        )
        for k, v in fixture().items():
            if k in b.fields:
                b.fields[k].setText(v)
        b.connect_ctp()
        assert b.proc.waitForStarted(5000)
        b.handle({"event": "ready"})
        push(2000, 100)
        w.toggle()
        assert e.running
        e.agent_write = True
        b.proc.kill()
        deadline = time.monotonic() + 5
        while b.proc:
            app.processEvents()
            assert time.monotonic() < deadline
        assert not e.running and not e.agent_write and not e.quotes and e.feed == "sina"
        assert len(e.book["trades"]) == 2
        print("CTP login rejection, stale data, worker failure PASS")
        w.close()
        reopened = FuturesPanel(Obj(pool=pool), e.path)
        restored = reopened.engine
        assert (
            not restored.running
            and not restored.agent_write
            and restored.feed == "sina"
        )
        assert not restored.quotes and not reopened.broker.proc
        assert (
            restored.book["trades"] == e.book["trades"]
            and restored.book["rules"] == e.book["rules"]
        )
        reopened.close()
        print("CTP delayed timer and cold restart PASS")
    print("CTP isolation, source switch, tick, disconnect PASS")


def test_packaged(path):
    p = subprocess.run(
        [path, "--ctp-worker"],
        input='{"op":"version"}\n',
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )
    assert "6.7.13" in p.stdout
    p = subprocess.run(
        [path, "--ctp-worker"],
        input=json.dumps(fixture()) + '\n{"op":"stop"}\n',
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )
    assert '"event": "md"' in p.stdout and '"event": "td"' in p.stdout
    assert "local-test" not in p.stdout + p.stderr
    test_panel(path)
    print("packaged CTP native APIs PASS")


if __name__ == "__main__":
    if "--packaged" in sys.argv:
        test_packaged(sys.argv[sys.argv.index("--packaged") + 1])
    else:
        test_callbacks()
        test_panel()
        if len(sys.argv) > 1 and not sys.argv[1].startswith("--"):
            test_packaged(sys.argv[1])
