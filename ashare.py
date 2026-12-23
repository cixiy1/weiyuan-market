"""Read-only Sina A-share quote snapshots for vn.py."""
import math
import re
from datetime import datetime
from threading import Event, Lock, Thread
from zoneinfo import ZoneInfo

import requests
from vnpy.trader.constant import Exchange, Product
from vnpy.trader.gateway import BaseGateway
from vnpy.trader.object import ContractData, TickData
from vnpy.trader.utility import get_file_path

CN = ZoneInfo("Asia/Shanghai")
PREFIX = {Exchange.SSE: "sh", Exchange.SZSE: "sz", Exchange.BSE: "bj"}
DEFAULT = ("600519", "000001", "300750", "920001")
WATCH = get_file_path("ashare.txt")


def market(code):
    if re.fullmatch(r"6[0-9]{5}", code):
        return Exchange.SSE
    if re.fullmatch(r"[03][0-9]{5}", code):
        return Exchange.SZSE
    if re.fullmatch(r"(92[0-9]|[48][0-9]{2})[0-9]{3}", code):
        return Exchange.BSE
    raise ValueError(f"请检查 A 股代码 {code}，输入六位数字。")


def parse_codes(text):
    codes = tuple(dict.fromkeys(re.findall(r"[^,，;；\s]+", text)))
    if not 1 <= len(codes) <= 60:
        raise ValueError("请输入 1 至 60 个代码。")
    for code in codes:
        market(code)
    return codes


def in_session(now):
    hm = now.hour * 100 + now.minute
    return now.weekday() < 5 and (915 <= hm <= 1130 or 1300 <= hm <= 1530)


def parse(text, codes, gateway, now):
    ticks = {}
    for prefix, code, payload in re.findall(r'hq_str_(sh|sz|bj)([0-9]{6})="([^"]*)"', text):
        fields = payload.split(",")
        if code not in codes or len(fields) < 32 or not fields[0]:
            continue
        exchange = market(code)
        if PREFIX[exchange] != prefix:
            continue
        try:
            stamp = datetime.fromisoformat(f"{fields[30]} {fields[31]}").replace(tzinfo=CN)
            values = [0] + list(map(float, fields[1:30]))
            if not all(math.isfinite(x) and x >= 0 for x in values):
                continue
            depth = {}
            for side, offset in (("bid", 10), ("ask", 20)):
                for i in range(5):
                    depth[f"{side}_volume_{i+1}"] = int(values[offset+2*i])
                    depth[f"{side}_price_{i+1}"] = values[offset+2*i+1]
            ticks[code] = TickData(
                gateway_name=gateway, symbol=code, exchange=exchange, name=fields[0],
                datetime=stamp, localtime=now, open_price=values[1], pre_close=values[2],
                last_price=values[3], high_price=values[4], low_price=values[5],
                volume=int(values[8]), turnover=values[9], **depth,
            )
        except (ValueError, OverflowError):
            continue
    return ticks


class SinaGateway(BaseGateway):
    default_name = "SINA"
    exchanges = list(PREFIX)

    def __init__(self, event_engine, gateway_name):
        super().__init__(event_engine, gateway_name)
        self.lock = Lock()
        self.wake = Event()
        self.stopped = Event()
        self.thread = None
        self.status = "正在连接新浪财经…"
        self.connected = False
        try:
            self.codes = parse_codes(WATCH.read_text()) if WATCH.exists() else DEFAULT
        except (ValueError, OSError) as exc:
            self.write_log(f"读取自选失败，临时显示示例股：{exc}")
            self.codes = DEFAULT

    def connect(self, setting):
        if self.thread is None:
            self.thread = Thread(target=self.run, name="SinaQuotes", daemon=True)
            self.thread.start()
        else:
            self.wake.set()

    def replace(self, codes):
        with self.lock:
            tmp = WATCH.with_suffix(".tmp")
            tmp.write_text("\n".join(codes) + "\n", encoding="utf-8")
            tmp.replace(WATCH)
            self.codes = codes
        self.wake.set()

    def subscribe(self, req):
        try:
            if market(req.symbol) != req.exchange:
                raise ValueError(f"交易所应选 {market(req.symbol).value}")
            if req.symbol not in self.codes:
                self.replace(parse_codes(" ".join((*self.codes, req.symbol))))
        except (ValueError, OSError) as exc:
            self.write_log(str(exc))

    def run(self):
        previous = {}
        failed = False
        with requests.Session() as session:
            session.headers.update({"Referer": "https://finance.sina.com.cn/", "Cache-Control": "no-cache"})
            while not self.stopped.is_set():
                self.wake.clear()
                codes = self.codes
                symbols = ",".join(PREFIX[market(c)]+c for c in codes)
                try:
                    response = session.get("https://hq.sinajs.cn/list="+symbols, timeout=(4, 6))
                    response.raise_for_status()
                    now = datetime.now(CN)
                    ticks = parse(response.content.decode("gb18030"), codes, self.gateway_name, now)
                    if not ticks:
                        raise ValueError("未收到有效报价，请检查自选代码")
                except (requests.RequestException, ValueError) as exc:
                    self.status = f"未获取新行情 · {type(exc).__name__} · 保留旧值，15 秒后重试"
                    if not failed:
                        self.write_log(self.status)
                    failed = True
                    self.wake.wait(15)
                    continue
                if self.stopped.is_set():
                    return
                if codes != self.codes:
                    continue
                previous = {c: t for c, t in previous.items() if c in codes}
                for code, tick in ticks.items():
                    old = previous.get(code)
                    if old and tick.datetime < old.datetime:
                        continue
                    if not old or old.name != tick.name:
                        self.on_contract(ContractData(
                            gateway_name=self.gateway_name, symbol=code, exchange=tick.exchange,
                            name=tick.name, product=Product.EQUITY, size=1, pricetick=0.01,
                        ))
                    # Local receipt time alone must never create new market events.
                    if old and all(k == "localtime" or getattr(old, k) == v for k, v in vars(tick).items()):
                        continue
                    previous[code] = tick
                    self.on_tick(tick)
                active = in_session(now)
                mode = "盘中约 3 秒轮询" if active else "非交易时段 · 最近快照"
                missing = [c for c in codes if c not in ticks]
                stale = [c for c, t in ticks.items() if (now-t.datetime).total_seconds() > 30]
                detail = " · 无报价 " + " ".join(missing[:4]) if missing else ""
                if active and stale:
                    detail += f" · {len(stale)} 只报价超过 30 秒未更新"
                self.status = f"{mode}  |  检查 {now:%H:%M:%S}  |  返回 {len(ticks)}/{len(codes)}{detail}"
                if failed or not self.connected:
                    self.write_log("新浪财经 A 股五档快照（只读，可能延迟）  " + self.status)
                    self.connected = True
                failed = False
                # Check the clock during breaks so the next session starts promptly.
                if active:
                    self.wake.wait(3)
                else:
                    self.wake.wait(60 - now.second)

    def close(self):
        if hasattr(self, "recorder"):
            self.recorder.close()
        self.stopped.set()
        self.wake.set()
        if self.thread:
            self.thread.join(timeout=1)

    def send_order(self, req):
        self.write_log("只读行情，无法下单")
        return ""

    def cancel_order(self, req):
        self.write_log("只读行情，无法撤单")

    def query_account(self):
        pass

    def query_position(self):
        pass


def attach_quotes(window, gateway):
    from PySide6 import QtCore, QtWidgets
    from vnpy.event import Event as VnEvent
    from vnpy.trader.event import EVENT_TICK
    from vnpy.trader.ui.widget import TickMonitor

    bar = window.statusBar()
    label = QtWidgets.QLabel()
    bar.addWidget(label, 1)
    edit = QtWidgets.QPushButton("编辑自选股")
    refresh = QtWidgets.QPushButton("刷新行情")
    bar.addPermanentWidget(edit)
    bar.addPermanentWidget(refresh)
    refresh.clicked.connect(gateway.wake.set)
    panel = window.trading_widget
    monitor = window.findChild(TickMonitor)
    for button in panel.findChildren(QtWidgets.QPushButton):
        if button.text() in ("委托", "全撤"):
            button.setEnabled(False)
    window.setWindowTitle("VeighNa Trader 4.6.0   |   A 股行情 · 新浪财经 · 只读")
    panel.symbol_line.setPlaceholderText("六位代码，回车订阅")
    panel.symbol_line.returnPressed.disconnect(panel.set_vt_symbol)

    def select():
        code = panel.symbol_line.text().strip()
        try:
            panel.exchange_combo.setCurrentText(market(code).value)
        except ValueError as exc:
            bar.showMessage(str(exc), 4000)
            return
        panel.symbol_line.setText(code)
        panel.price_digits = 2
        panel.set_vt_symbol()

    panel.symbol_line.returnPressed.connect(select)

    def edit_list():
        text, ok = QtWidgets.QInputDialog.getMultiLineText(
            window, "编辑自选股", "六位代码，用空格、逗号或换行分隔（最多 60 只）",
            "\n".join(gateway.codes))
        if ok:
            try:
                codes = parse_codes(text)
                gateway.replace(codes)
            except (OSError, ValueError) as exc:
                QtWidgets.QMessageBox.warning(window, "未保存", str(exc))
                return
            if panel.symbol_line.text() not in codes:
                panel.symbol_line.setText(codes[0])
                select()

    edit.clicked.connect(edit_list)
    selected = None

    def update():
        nonlocal selected
        for key, cells in list(monitor.cells.items()):
            if key.split(".")[0] not in gateway.codes:
                monitor.removeRow(monitor.row(cells["name"]))
                del monitor.cells[key]
        tick = window.main_engine.get_tick(panel.vt_symbol)
        detail = ""
        if tick and tick.symbol in gateway.codes:
            if tick is not selected:
                panel.name_line.setText(tick.name)
                panel.price_digits = 2
                panel.clear_label_text()
                panel.process_tick_event(VnEvent(EVENT_TICK, tick))
            detail = f"  |  {tick.name} 报价 {tick.datetime:%m-%d %H:%M:%S}"
        selected = tick
        label.setText(f"新浪快照（可能延迟）  |  {gateway.status}{detail}")

    timer = QtCore.QTimer(window)
    timer.timeout.connect(update)
    timer.start(500)
    panel.symbol_line.setText(gateway.codes[0])
    select()
    update()
    gateway.connect({})
