"""Local controls for a read-only CTP connection. No credentials on disk or via Agent."""

import json
import sys
from datetime import datetime
from pathlib import Path
from time import monotonic

from PySide6 import QtCore as C
from PySide6 import QtWidgets as W

from automation import fresh
from ctp_model import validate
from futures_market import option
from universe import CN
from workbench import button, combo, fill, label, row, style, table


class Broker(W.QDialog):
    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.engine = panel.engine
        self.proc = None
        self.ready = False
        self.td_ready = False
        self.subs = set()
        self.last_tick = 0
        self.received_at = None
        self.changed = False
        self.setWindowTitle("CTP 接入 · 只读")
        self.setMinimumWidth(590)
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)
        self.env = combo(["SimNow 仿真", "期货公司 CTP"])
        row(layout, label("CTP 接入", "brand"), None, self.env)
        layout.addWidget(
            label(
                "只订阅行情及查询账户，不提交委托。切换来源将暂停自动化并关闭 Agent 写入。"
            )
        )
        form = W.QFormLayout()
        layout.addLayout(form)
        self.fields = {}
        for key, title, hint in [
            ("broker", "经纪商代码", "BrokerID"),
            ("md", "行情前置", "按官网填写，例如 tcp://主机:端口"),
            ("td", "交易前置", "可选，留空时只订阅行情"),
            ("user", "资金账号", "仅在本机窗口填写"),
            ("password", "密码", "不会保存到配置"),
            ("app", "产品名称", "AppID"),
            ("auth", "授权编码", "AuthCode"),
        ]:
            w = W.QLineEdit()
            w.setPlaceholderText(hint)
            if key in ("password", "auth"):
                w.setEchoMode(W.QLineEdit.EchoMode.Password)
            self.fields[key] = w
            form.addRow(title, w)
        self.env.currentIndexChanged.connect(self.defaults)
        self.defaults()
        self.note = label(
            "请核对前置地址。CTP 模式仅订阅具体合约，期货历史 K 线仍由新浪提供。"
        )
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.link = label(
            '<a style="color:#7adbc7" href="https://www.simnow.com.cn/">SimNow 官网 · 核实前置地址</a>'
        )
        self.link.setOpenExternalLinks(True)
        self.env.currentIndexChanged.connect(lambda i: self.link.setVisible(i == 0))
        layout.addWidget(self.link)
        self.start = button("连接 CTP", self.connect_ctp)
        style(self.start, "primary")
        self.stop_button = button("断开并切回新浪", self.stop)
        self.stop_button.setEnabled(False)
        row(layout, self.start, self.stop_button, None, button("关闭窗口", self.close))
        self.md = label("行情 · 未连接", "title")
        self.td = label("账户 · 未连接")
        self.funds = label("资金及持仓仅在本窗口显示，不与模拟账本合并。")
        layout.addWidget(self.md)
        layout.addWidget(self.td)
        layout.addWidget(self.funds)
        self.positions = table()
        self.positions.setFixedHeight(110)
        layout.addWidget(self.positions)
        self.reset_account()
        self.paint_timer = C.QTimer(self)
        self.paint_timer.timeout.connect(self.paint_market)
        self.paint_timer.setInterval(350)
        self.query_timer = C.QTimer(self)
        self.query_timer.timeout.connect(self.query)
        self.query_timer.setInterval(3500)
        for b in self.findChildren(W.QPushButton):
            b.setAutoDefault(False)

    def defaults(self):
        for field in self.fields.values():
            field.clear()
        if not self.env.currentIndex():
            self.fields["broker"].setText("9999")
            self.fields["app"].setText("simnow_client_test")
            self.fields["auth"].setText("0" * 16)

    def reset_account(self):
        self.td_ready = False
        self.last_cash = self.last_positions = 0
        self.funds.setText("账户数据只在此处显示，不与模拟账本合并。")
        fill(self.positions, ["柜台合约", "方向", "总仓", "今仓", "持仓盈亏"], [])

    def closeEvent(self, event):
        self.fields["password"].clear()
        self.fields["auth"].clear()
        if self.env.currentIndex() == 0:
            self.fields["auth"].setText("0" * 16)
        super().closeEvent(event)

    def connect_ctp(self):
        if self.proc:
            return
        cfg = {k: w.text() for k, w in self.fields.items()}
        cfg["production"] = bool(self.env.currentIndex())
        try:
            cfg = validate(cfg)
        except ValueError as exc:
            self.note.setText(str(exc))
            return
        self.subscribed = list(self.engine.book["watch"])
        cfg["watch"] = self.subscribed
        p = C.QProcess(self)
        self.proc = p
        p.setStandardErrorFile(C.QProcess.nullDevice())
        p.readyReadStandardOutput.connect(lambda: self.read(p))
        p.finished.connect(lambda *_: self.finished(p))
        p.errorOccurred.connect(lambda _: self.error(p))
        self.start.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.env.setEnabled(False)
        for w in self.fields.values():
            w.setEnabled(False)
        self.fields["password"].clear()
        self.fields["auth"].clear()
        self.md.setText("行情 · 启动接口")
        self.td.setText("账户 · 等待连接" if cfg.get("td") else "账户 · 未启用")
        self.note.setText("CTP 模式 · 等待行情登录和首笔推送。断线后自动化需手动恢复。")
        self.switch("ctp")
        self.since = monotonic()
        self.paint_timer.start()
        args = (
            []
            if getattr(sys, "frozen", False)
            else [str(Path(__file__).with_name("launch.py"))]
        )
        p.start(sys.executable, args + ["--ctp-worker"])
        if self.proc is p:
            self.send(cfg)

    def switch(self, source):
        e = self.engine
        self.ready = False
        self.last_tick = 0
        self.received_at = None
        self.subs.clear()
        self.changed = False
        self.panel.practice.setChecked(False)
        e.arm(False)
        e.quotes.clear()
        e.last_seen.clear()
        e.feed = source
        self.panel.pending.pop("quote", None)
        self.panel.traces.clear()
        for key in list(e.bars):
            if option(key[0]):
                e.bars.pop(key)
        self.panel.status.setText(
            "CTP · 等待连接" if source == "ctp" else "新浪 · 等待快照"
        )
        self.panel.message.setText("行情源切换 · 自动化已暂停")
        self.panel.next_quote = 0
        self.panel.render()

    def send(self, obj):
        if self.proc:
            self.proc.write(json.dumps(obj, ensure_ascii=True).encode() + b"\n")

    def stop(self):
        p = self.proc
        if p:
            self.send({"op": "stop"})
            self.proc = None
            self.restore()
            p.closeWriteChannel()
            if not p.waitForFinished(1200):
                p.kill()
                p.waitForFinished(1000)
            p.deleteLater()

    def restore(self):
        self.paint_timer.stop()
        self.query_timer.stop()
        self.reset_account()
        self.env.setEnabled(True)
        self.start.setEnabled(True)
        self.stop_button.setEnabled(False)
        for w in self.fields.values():
            w.setEnabled(True)
        if self.env.currentIndex() == 0:
            self.fields["auth"].setText("0" * 16)
        self.md.setText("行情 · 已断开")
        self.td.setText("账户 · 已断开")
        self.switch("sina")

    def error(self, p):
        if self.proc is p:
            self.note.setText("CTP 进程异常，未继续自动化。请检查本机接口。")
            if p.state() == C.QProcess.ProcessState.NotRunning:
                self.finished(p)

    def finished(self, p):
        if self.proc is not p:
            return
        self.proc = None
        self.restore()
        self.panel.message.setText("CTP 进程已停止 · 已暂停自动化并切回新浪")
        p.deleteLater()

    def read(self, p):
        while self.proc is p and p.canReadLine():
            line = bytes(p.readLine())
            if not line.startswith(b"WY:"):
                continue
            try:
                self.handle(json.loads(line[3:]))
            except (OSError, ValueError, TypeError, KeyError, OverflowError):
                self.note.setText("CTP 数据或账本异常，已断开并暂停自动化")
                self.stop()
                return

    def handle(self, msg):
        event = msg["event"]
        e = self.engine
        if event == "failure":
            self.note.setText(f"{msg['state']} · 代码 {msg['code']}，请检查登录信息")
            self.stop()
        elif event == "disconnect":
            self.switch("ctp")
            self.md.setText("行情 · 连接中断，等待重连")
        elif event == "ready":
            self.ready = True
            self.md.setText("行情 · 已登录，等待订阅")
        elif event == "subscribed":
            self.subs.add(msg["symbol"])
            self.md.setText(f"行情 · 已确认 {len(self.subs)} 个订阅")
        elif event == "md":
            self.md.setText("行情 · " + msg["state"])
        elif event == "td":
            self.td.setText("账户 · " + msg["state"])
        elif event == "td_disconnect":
            self.query_timer.stop()
            self.reset_account()
            self.td.setText("账户 · 已断开，等待重连")
            e.arm(False)
            self.panel.render()
        elif event == "account_ready":
            self.td_ready = True
            self.td.setText("账户 · 已登录，正在查询")
            self.kind = "cash"
            self.query_timer.start()
            self.query()
        elif event == "cash" and self.td_ready:
            self.last_cash = monotonic()
            self.funds.setText(
                f"柜台余额 {msg['balance']:,.2f}    可用 {msg['available']:,.2f}    保证金 {msg['margin']:,.2f} 元"
            )
        elif event == "positions" and self.td_ready:
            self.last_positions = monotonic()
            fill(
                self.positions,
                ["柜台合约", "方向", "总仓", "今仓", "持仓盈亏"],
                msg["rows"],
            )
            self.td.setText(f"账户 · 持仓更新于 {datetime.now(CN):%H:%M:%S}")
        elif event == "tick" and self.ready:
            c = msg["symbol"]
            if c not in e.book["watch"]:
                return
            q = msg["quote"]
            q["stamp"] = datetime.fromisoformat(q["stamp"])
            old = e.quotes.get(c)
            if old and old["stamp"] >= q["stamp"] and old["stamp"] <= datetime.now(CN):
                return
            # The receive callback can run before a delayed GUI timer after sleep.
            now = datetime.now(CN)
            self.guard_gap(now)
            e.update({**e.quotes, c: q}, now=now, changed=c)
            if c in e.quotes:
                self.panel.record_option(c, q)
            self.changed = True
            if fresh(q, now):
                self.last_tick = monotonic()
                self.received_at = now

    def guard_gap(self, now):
        if not self.engine.running or self.received_at is None:
            return
        # macOS monotonic time may exclude sleep. Check the wall clock as well.
        elapsed = (now - self.received_at).total_seconds()
        if not 0 <= elapsed <= 15 or monotonic() - self.last_tick > 15:
            self.engine.arm(False)
            self.panel.message.setText(
                "CTP 行情超时或系统时间异常 · 自动化已暂停，请检查后手动恢复"
            )
            self.changed = True

    def query(self):
        if self.td_ready:
            self.send({"op": self.kind})
            self.kind = "cash" if self.kind == "positions" else "positions"

    def paint_market(self):
        e = self.engine
        if self.td_ready:
            if self.last_cash and monotonic() - self.last_cash > 20:
                self.funds.setText("柜台资金超过 20 秒未更新，等待查询")
                self.last_cash = 0
            if self.last_positions and monotonic() - self.last_positions > 20:
                self.positions.setRowCount(0)
                self.td.setText("账户 · 持仓超过 20 秒未更新，等待查询")
                self.last_positions = 0
        watch = e.book["watch"]
        if watch != self.subscribed:
            self.subscribed = list(watch)
            self.subs.intersection_update(watch)
            self.send({"op": "watch", "watch": watch})
        now = datetime.now(CN)
        n = sum(fresh(q, now) for q in e.quotes.values())
        if not self.ready:
            status = (
                "等待登录"
                if monotonic() - self.since < 20
                else "未登录 · 检查前置或服务时段"
            )
        elif not e.quotes:
            status = "已登录 · 等待首笔行情"
        else:
            status = f"{len(e.quotes)} 个已推送 · {n} 个近期"
        self.panel.status.setText("CTP  ·  " + status)
        self.guard_gap(now)
        if self.changed or getattr(self, "fresh_count", None) != n:
            self.panel.render()
            self.changed = False
            self.fresh_count = n
