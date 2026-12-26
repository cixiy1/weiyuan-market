"""One screen for futures, options, strategy control and the paper account."""

from collections import deque
from datetime import datetime
from time import monotonic

import pyqtgraph as pg
from PySide6 import QtCore as C
from PySide6 import QtWidgets as W

import futures_market as fm
from automation import MODES, Engine, fresh
from ctp_panel import Broker
from operations import backup
from strategy_window import StrategyWindow
from universe import CN, HOME
from workbench import button, combo, fill, label, line, row, spin, style, table


class FuturesPanel(W.QWidget):
    def __init__(self, desk, path=HOME / "futures_paper.json"):
        super().__init__()
        self.setWindowTitle("未元行情 · 期货与期权")
        self.pool = desk.pool
        self.notify = getattr(desk, "notify", None)
        self.failures = 0
        self.engine = Engine(path)
        self.pending = {}
        self.traces = {}
        self.next_quote = self.next_chart = 0
        self.last_backup = None
        self.code = next(
            (c for c in self.book["watch"] if not fm.continuous(c)),
            self.book["watch"][0],
        )
        self.resize(1360, 900)
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(20, 15, 20, 14)
        layout.setSpacing(9)
        self.status = label("连接行情…")
        self.status.setToolTip("近期指源时间在过去 15 秒内的有效快照。旧价仅供参考。")
        self.broker = Broker(self)
        self.master = button("启动自动化", self.toggle)
        self.agent = W.QCheckBox("Agent 写入")
        self.agent.setToolTip(
            "允许同一系统用户的本机进程调整策略和模拟下单，重启后关闭"
        )
        self.agent.clicked.connect(self.agent_changed)
        row(
            layout,
            label("未元行情", "brand"),
            label("  /  模拟账户"),
            None,
            self.status,
            None,
            self.agent,
            button("CTP 接入", self.broker.show),
            button("策略与回测", self.editor),
            button("风控", self.risk),
            self.master,
        )
        self.metrics = []
        bars = W.QHBoxLayout()
        for title in ("账户权益", "可用资金", "资金占用", "浮动盈亏"):
            box = W.QVBoxLayout()
            box.setSpacing(1)
            box.addWidget(label(title + "  /  元"))
            w = label("—", "money")
            self.metrics.append(w)
            box.addWidget(w)
            bars.addLayout(box, 1)
        self.entry = line("合约代码", 175)
        self.entry.setToolTip("例如 RB2705、M2705C3000、IO2701P3900")
        self.entry.returnPressed.connect(self.add)
        for w in (
            self.entry,
            button("添加", self.add),
            button("移除", self.remove),
            button("刷新", self.refresh),
        ):
            bars.addWidget(w)
        layout.addLayout(bars)
        markets = W.QHBoxLayout()
        markets.setSpacing(14)
        self.grids = []
        for title in ("期货", "期权"):
            block = W.QVBoxLayout()
            grid = table()
            grid.cellClicked.connect(
                lambda i, j, t=grid: self.choose(t.item(i, 0).text())
            )
            head = label(title, "title")
            self.grids.append((head, grid))
            block.addWidget(head)
            block.addWidget(grid)
            markets.addLayout(block, 1)
        layout.addLayout(markets, 4)
        self.label = label("", "title")
        self.period = combo(["日线", "5 分钟", "15 分钟", "60 分钟"])
        self.period.currentIndexChanged.connect(self.reset_chart)
        self.caption = label("")
        row(layout, self.label, self.period, None, self.caption)
        self.chart = pg.PlotWidget(background="#131e29")
        self.chart.showGrid(x=False, y=True, alpha=0.2)
        self.chart.setMinimumHeight(118)
        layout.addWidget(self.chart, 3)
        self.qty = spin(1)
        self.size = spin(10, 100000)
        self.rate = spin(15, 100, 2)
        self.fee = spin(3, 100000, 2)
        self.practice = W.QCheckBox("旧价练习")
        self.practice.setToolTip("仅手动操作允许使用历史快照，成交写入同一模拟账户")
        self.buttons = [button(a, lambda a=a: self.execute(a)) for a in fm.ACTIONS]
        row(
            layout,
            "模拟",
            self.qty,
            "手",
            "乘数",
            self.size,
            "占用 %",
            self.rate,
            "元 / 手",
            self.fee,
            self.practice,
            None,
            *self.buttons,
        )
        self.tabs = W.QTabWidget()
        self.rules, self.positions, self.trades, self.events = [
            table() for _ in range(4)
        ]
        for t, title in zip(
            (self.rules, self.positions, self.trades, self.events),
            ("自动策略", "持仓", "模拟成交", "运行记录"),
        ):
            self.tabs.addTab(t, title)
        self.tabs.setMinimumHeight(120)
        self.rules.cellDoubleClicked.connect(
            lambda i, j: self.editor(
                self.rules.item(i, 0).text() if self.book["rules"] else None
            )
        )
        self.positions.cellClicked.connect(
            lambda i, j: self.choose(self.positions.item(i, 0).text())
        )
        layout.addWidget(self.tabs, 3)
        self.message = label("连续合约仅看盘，选择具体合约后设置策略。")
        self.details = label("")
        row(layout, self.message, None, self.details, button("备份", self.backup))
        self.choose(self.code)

    @property
    def book(self):
        return self.engine.book

    @property
    def quotes(self):
        return self.engine.quotes

    def backup(self):
        try:
            self.message.setText("已备份 " + backup(self.engine).name)
            self.last_backup = len(self.book["trades"])
        except OSError as e:
            self.error(e)

    def error(self, e):
        self.message.setText("提示 · " + str(e)[:64])

    def agent_changed(self, on):
        self.engine.agent_write = on

    def toggle(self):
        if (
            self.engine.feed == "ctp"
            and not self.engine.running
            and not (
                self.broker.ready
                and any(fresh(q, datetime.now(CN)) for q in self.quotes.values())
            )
        ):
            return self.error("等待 CTP 返回近期行情后再启动")

        self.engine.arm(not self.engine.running)
        self.message.setText(
            "自动化运行中 · 仅模拟"
            if self.engine.running
            else "已暂停自动化和 Agent 写入，保留持仓"
        )
        self.render()

    def risk(self):
        e = self.engine
        d = W.QDialog(self)
        d.setWindowTitle("风控中心 · 自动开仓")
        layout = W.QVBoxLayout(d)
        layout.setSpacing(14)
        layout.addWidget(
            label(f"今日已实现净额  {e.net_today(datetime.now(CN)):,.2f} 元", "money")
        )
        fields = {}
        for key, title in [
            ("lots", "总持仓手数"),
            ("daily", "当日开仓次数"),
            ("loss", "当日净亏损上限（元，0 关闭）"),
        ]:
            w = spin(
                e.book["limits"].get(key, 0),
                100000000 if key == "loss" else 999,
                2 if key == "loss" else 0,
            )
            if key != "loss":
                w.setMinimum(1)
            fields[key] = w
            row(layout, title, None, w)
        layout.addWidget(
            label("含手动已实现盈亏及全部费用，不含浮盈亏。触限仅拦截自动开仓。")
        )

        def apply():
            try:
                e.commit(
                    {**e.book, "limits": {k: w.value() for k, w in fields.items()}},
                    "更新全局风控",
                )
            except OSError as ex:
                return self.error(ex)
            d.accept()

        row(
            layout,
            button("暂停全部自动化", lambda: (e.arm(False), self.render(), d.reject())),
            None,
            button("保存", apply),
        )
        d.open()
        self.risk_window = d

    def editor(self, code=None):
        c = code or self.code
        if fm.continuous(c):
            return self.error("请先选中月份合约或期权，连续合约仅供看盘")
        if getattr(self, "dialog", None) is not None:
            self.dialog.close()
        self.dialog = StrategyWindow(self, c)
        self.dialog.finished.connect(self.clear_dialog)
        self.dialog.setAttribute(C.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.dialog.show()

    def clear_dialog(self):
        self.dialog = None

    def choose(self, code):
        changed = self.code != code
        self.code = code
        self.reset_chart()
        p = self.book["positions"].get(code, {})
        opt = fm.option(code)
        self.size.setValue(p.get("size", fm.multiplier(code)))
        self.rate.setValue(p.get("rate", 100 if opt else 15))
        self.size.setEnabled(not p)
        self.rate.setEnabled(not p and not opt)
        self.period.setVisible(not opt)
        if changed:
            self.practice.setChecked(False)
        self.message.setText(
            "连续合约仅看盘"
            if fm.continuous(code)
            else "期权买方模拟 · 全额占用权利金"
            if opt
            else "最新价模拟成交 · 请核对乘数与费率"
        )
        self.render()
        grid = self.grids[int(opt)][1]
        if grid.currentItem():
            grid.scrollToItem(grid.currentItem())

    def add(self):
        try:
            self.choose(self.engine.watch(self.entry.text()))
            self.entry.clear()
            self.next_quote = 0
        except (ValueError, OSError) as e:
            self.error(e)

    def remove(self):
        try:
            self.engine.watch(self.code, False)
            self.traces.pop(self.code, None)
            self.choose(self.book["watch"][0])
            self.next_quote = 0
        except (ValueError, OSError) as e:
            self.error(e)

    def reset_chart(self):
        self.chart.clear()
        self.chart.getAxis("bottom").setTicks(None)
        self.caption.setText("加载中…")
        self.next_chart = 0

    def refresh(self):
        self.next_quote = self.next_chart = 0
        self.poll()

    def submit(self, func, *args):
        job = self.pool.submit(func, *args)
        if self.notify:
            job.add_done_callback(self.notify)
        return job

    def poll(self):
        watch = tuple(self.book["watch"])
        chart = (self.code, (0, 5, 15, 60)[self.period.currentIndex()])
        now = monotonic()
        for key, (args, job) in list(self.pending.items()):
            if not job.done():
                continue
            del self.pending[key]
            if args != (watch if key == "quote" else chart):
                continue
            try:
                data = job.result()
                if key == "chart":
                    self.engine.bars[chart] = data
                    self.draw(data)
                    continue
                if not data:
                    raise ValueError("缺少行情")
                self.failures = 0
                self.engine.update(data)
                stamp = datetime.now(CN)
                count = sum(fresh(q, stamp) for q in self.quotes.values())
                self.status.setText(
                    f"新浪  ·  {stamp:%H:%M:%S}   {len(self.quotes)}/{len(watch)}   "
                    + (f"近期 {count}" if count else "等待新行情")
                    + "   /   约 3 秒"
                )
                for c, q in self.quotes.items():
                    self.record_option(c, q)
                self.render()
            except (ValueError, KeyError, TypeError, IndexError, OSError) as e:
                if key == "quote":
                    if (
                        not isinstance(e, ConnectionError)
                        and isinstance(e, OSError)
                        and getattr(e, "errno", None)
                    ):
                        self.engine.arm(False)
                    self.engine.update({})
                    self.failures += 1
                    delay = min(30, 2 ** min(5, self.failures))
                    self.next_quote = now + delay
                    self.status.setText(f"行情中断 · {delay} 秒后重试")
                    self.error(e)
                    self.render()
                else:
                    self.caption.setText("K 线不可用 · 等待重试")
        if (
            self.engine.feed == "sina"
            and now >= self.next_quote
            and "quote" not in self.pending
        ):
            self.pending["quote"] = (watch, self.submit(fm.fetch, watch))
            self.next_quote = now + 2.9
        if (
            not fm.option(self.code)
            and now >= self.next_chart
            and "chart" not in self.pending
        ):
            self.pending["chart"] = (chart, self.submit(fm.history, *chart))
            self.next_chart = now + 60
        if self.engine.running and not any(
            fresh(q, datetime.now(CN)) for q in self.quotes.values()
        ):
            self.details.setText("等待新行情 · 自动化拒绝旧价")
        if self.last_backup != len(self.book["trades"]) and self.engine.path.exists():
            try:
                backup(self.engine)
                self.last_backup = len(self.book["trades"])
            except OSError as ex:
                self.error(ex)

    def record_option(self, c, q):
        if not fm.option(c):
            return
        buf = self.traces.setdefault(c, deque(maxlen=240))
        if not buf or buf[-1][0] < q["stamp"]:
            buf.append((q["stamp"], q["last"]))
            self.engine.bars[c, 0] = [
                (t.isoformat(sep=" "), v, v, v, v) for t, v in buf
            ]

    def draw(self, rows):
        self.chart.clear()
        for up, color in ((True, "#ff737e"), (False, "#36caa2")):
            group = [
                (i, o, h, l, c)
                for i, (_, o, h, l, c) in enumerate(rows)
                if (c >= o) == up
            ]
            if not group:
                continue
            x, o, h, l, c = map(list, zip(*group))
            self.chart.plot(
                [i for i in x for _ in range(2)],
                [v for pair in zip(l, h) for v in pair],
                connect="pairs",
                pen=color,
            )
            self.chart.addItem(
                pg.BarGraphItem(x=x, y0=o, y1=c, width=0.65, pen=color, brush=color)
            )
        self.chart.getAxis("bottom").setTicks(
            [
                [
                    (i, rows[i][0][5:16])
                    for i in range(0, len(rows), max(1, len(rows) // 5))
                ]
            ]
        )
        self.chart.enableAutoRange()
        d, o, h, l, c = rows[-1]
        self.caption.setText(f"{d}    开 {o:g}    高 {h:g}    低 {l:g}    收 {c:g}")

    def render(self):
        e = self.engine
        self.master.setText("暂停自动化" if e.running else "启动自动化")
        style(self.master, "stop" if e.running else "primary")
        self.agent.setChecked(e.agent_write)
        self.agent.setEnabled(e.running and getattr(self, "agent_available", False))
        now = datetime.now(CN)
        for opt, (title, grid) in enumerate(self.grids):
            codes = sorted(
                (c for c in self.book["watch"] if fm.option(c) == bool(opt)),
                key=fm.continuous,
            )
            title.setText(("期权" if opt else "期货") + f"    {len(codes):02d}")
            rows = []
            for c in codes:
                q = self.quotes.get(c, {})
                stamp = q.get("stamp")
                rows.append(
                    [
                        c,
                        q.get("last"),
                        q.get("pct"),
                        q.get("bid"),
                        q.get("ask"),
                        int(q["volume"]) if q else None,
                        ("" if fresh(q, now) else "旧 ") + stamp.strftime("%H:%M:%S")
                        if stamp
                        else "缺失",
                    ]
                )
            scroll = grid.verticalScrollBar().value()
            fill(
                grid,
                ["合约", "最新", "涨跌 %", "买一", "卖一", "成交量", "源时间"],
                rows,
            )
            for col in (0, 6):
                grid.horizontalHeader().setSectionResizeMode(
                    col, W.QHeaderView.ResizeMode.ResizeToContents
                )
            for i, c in enumerate(codes):
                q = self.quotes.get(c, {})
                grid.item(i, 0).setToolTip(q.get("name", "暂无报价"))
                grid.item(i, 6).setToolTip(str(q.get("stamp", "暂无报价")))
            if self.code in codes:
                grid.selectRow(codes.index(self.code))
            grid.verticalScrollBar().setValue(scroll)
        q = self.quotes.get(self.code, {})
        self.label.setText(f"{self.code}   {q.get('name', '')}   {q.get('last', '—')}")
        self.details.setText(
            f"持仓量 {q.get('oi', '—')}   源时间 {str(q.get('stamp', '—'))[:19]}  ·  快照可能延迟"
        )
        opt = fm.option(self.code)
        if opt:
            buf = self.traces.get(self.code, [])
            self.chart.clear()
            self.chart.getAxis("bottom").setTicks(
                [
                    [
                        (i, t.strftime("%H:%M:%S"))
                        for i, (t, v) in enumerate(buf)
                        if i % max(1, len(buf) // 6) == 0
                    ]
                ]
            )
            if buf:
                self.chart.plot(
                    [v for t, v in buf],
                    pen="#6ae5ca",
                    symbol="o",
                    symbolSize=4,
                    symbolBrush="#6ae5ca",
                )
                self.chart.enableAutoRange()
            self.caption.setText(f"权利金走势  /  本次监测 {len(buf)} 个时间点")
        for i, b in enumerate(self.buttons):
            b.setVisible(not opt or i in (0, 2))
            b.setText(
                (["买入开仓", "", "卖出平仓", ""] if opt else list(fm.ACTIONS))[i]
            )
            b.setEnabled(bool(q) and not fm.continuous(self.code))
        pos, eq, used = fm.account(self.book, self.quotes)
        for w, v in zip(
            self.metrics,
            (
                eq,
                eq - used if eq is not None else None,
                used,
                eq - self.book["cash"] if eq is not None else None,
            ),
        ):
            w.setText(f"{v:,.2f}" if v is not None else "缺少报价")
        fill(
            self.positions,
            [
                "合约",
                "方向",
                "手数",
                "均价",
                "最新",
                "浮盈亏",
                "资金占用",
                "乘数",
                "占用 %",
            ],
            pos,
        )
        fill(
            self.trades,
            [
                "操作时间",
                "合约",
                "动作",
                "手数",
                "成交价",
                "手续费",
                "平仓盈亏",
                "行情时间",
                "来源",
                "乘数",
                "占用 %",
            ],
            list(reversed(self.book["trades"][-200:])),
        )
        for i in (0, 7):
            self.trades.horizontalHeader().setSectionResizeMode(
                i, W.QHeaderView.ResizeMode.ResizeToContents
            )
        fill(self.events, ["时间", "事件"], list(reversed(self.book["events"])))
        self.events.horizontalHeader().setSectionResizeMode(
            0, W.QHeaderView.ResizeMode.ResizeToContents
        )
        rules = []
        for c, r in self.book["rules"].items():
            cond = MODES[r["mode"]] + (
                f" {r['price']:g}" if r["mode"] < 2 else f" {r['fast']}/{r['slow']}"
            )
            rules.append(
                [
                    c,
                    cond,
                    r["side"],
                    r["qty"],
                    r["stop"],
                    r["take"],
                    r["phase"] + f" · 余 {r.get('remaining', 1)}",
                    e.status.get(c, "监测中")
                    if e.running and r["phase"] != "已完成"
                    else "暂停"
                    if not e.running
                    else "—",
                ]
            )
        self.rules.clearSpans()
        fill(
            self.rules,
            [
                "合约",
                "入场条件",
                "方向",
                "手数",
                "止损 %",
                "止盈 %",
                "阶段",
                "监测状态",
            ],
            rules,
        )
        if not rules:
            self.rules.setRowCount(1)
            self.rules.setSpan(0, 0, 1, 8)
            self.rules.setItem(
                0,
                0,
                W.QTableWidgetItem(
                    "  暂无策略    ·    选中月份合约或期权，点击右上角「策略与回测」"
                ),
            )
        self.tabs.setTabText(0, f"自动策略  {len(rules)}")
        self.tabs.setTabText(1, f"持仓  {len(pos)}")

    def execute(self, action):
        try:
            self.engine.order(
                self.code,
                action,
                self.qty.value(),
                self.size.value(),
                self.rate.value(),
                self.fee.value(),
                practice=self.practice.isChecked(),
            )
            self.choose(self.code)
            self.message.setText(self.book["events"][-1][1])
            self.tabs.setCurrentIndex(1)
        except (ValueError, OSError) as ex:
            self.error(ex)
