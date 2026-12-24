"""Domestic futures tab. No broker access."""

import json
from datetime import datetime
from time import monotonic

import pyqtgraph as pg
from PySide6 import QtCore as C
from PySide6 import QtWidgets as W

import futures_market as fm
from universe import CN, HOME, save
from workbench import button, combo, fill, line, row, spin, table


class FuturesPanel(W.QWidget):
    def __init__(self, desk, path=HOME / "futures_paper.json"):
        super().__init__()
        self.path = path
        self.pool = desk.pool
        self.book = json.loads(path.read_text()) if path.exists() else fm.initial()
        self.quotes = {}
        self.pending = {}
        self.next_quote = self.next_chart = 0
        self.code = self.book["watch"][0]
        layout = W.QVBoxLayout(self)
        self.entry = line("如 AU0、RB2705", 160)
        self.entry.returnPressed.connect(self.add)
        self.status = W.QLabel("等待行情")
        row(
            layout,
            self.entry,
            button("添加", self.add),
            button("移除所选", self.remove),
            button("刷新", self.refresh),
            None,
            self.status,
        )
        self.grid = table()
        self.grid.setSortingEnabled(False)
        self.grid.cellClicked.connect(
            lambda i, j: self.choose(self.grid.item(i, 0).text())
        )
        self.grid.horizontalHeader().setSectionResizeMode(
            W.QHeaderView.ResizeMode.Stretch
        )
        layout.addWidget(self.grid, 3)
        self.label = W.QLabel()
        self.label.setStyleSheet("color:#80d4ff;font-weight:bold")
        self.period = combo(["日线", "5 分钟", "15 分钟", "60 分钟"])
        self.period.currentIndexChanged.connect(self.reset_chart)
        self.caption = W.QLabel()
        row(layout, self.label, self.period, None, self.caption)
        self.chart = pg.PlotWidget(background="#15202b")
        self.chart.showGrid(x=False, y=True, alpha=0.2)
        self.chart.setMinimumHeight(125)
        layout.addWidget(self.chart, 3)
        self.balance = W.QLabel()
        self.balance.setStyleSheet("font-weight:bold;color:#9ed6ff")
        layout.addWidget(self.balance)
        self.qty = spin(1)
        self.size = spin(10, 100000)
        self.rate = spin(15, 100, 2)
        self.fee = spin(3, 100000, 2)
        self.practice = W.QCheckBox("允许旧快照练习")
        row(
            layout,
            "手数",
            self.qty,
            "模拟乘数",
            self.size,
            "保证金 %",
            self.rate,
            "单边元/手",
            self.fee,
            None,
            self.practice,
        )
        self.message = W.QLabel("模拟按最新价立即成交，连续合约仅看盘。")
        self.buttons = []
        for action in fm.ACTIONS:
            b = button("模拟" + action, lambda a=action: self.execute(a))
            b.setStyleSheet(
                "color:" + ("#ff8993" if action.endswith("多") else "#4bdbb6")
            )
            self.buttons.append(b)
        row(layout, *self.buttons, None, self.message)
        self.tabs = W.QTabWidget()
        self.positions, self.trades = table(), table()
        self.tabs.addTab(self.positions, "期货持仓")
        self.tabs.addTab(self.trades, "模拟成交")
        self.positions.cellClicked.connect(
            lambda i, j: self.choose(self.positions.item(i, 0).text())
        )
        layout.addWidget(self.tabs, 2)
        self.choose(self.code)
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.poll)

    def showEvent(self, event):
        super().showEvent(event)
        self.timer.start(250)
        self.refresh()

    def hideEvent(self, event):
        self.timer.stop()
        self.practice.setChecked(False)
        super().hideEvent(event)

    def refresh(self):
        self.next_quote = self.next_chart = 0
        self.poll()

    def reset_chart(self):
        self.chart.clear()
        self.caption.setText("加载 K 线…")
        self.next_chart = 0

    def choose(self, code):
        self.code = code
        self.reset_chart()
        p = self.book["positions"].get(code, {})
        self.size.setValue(p.get("size", fm.SIZES.get(code.rstrip("0123456789"), 0)))
        self.rate.setValue(p.get("rate", 15))
        self.size.setEnabled(not p)
        self.rate.setEnabled(not p)
        self.message.setText(
            "连续合约仅看盘，请选月份合约"
            if code.endswith("0") and code[-2].isalpha()
            else "按最新价模拟成交，请核对乘数与费率"
        )
        self.render()

    def change_watch(self, codes):
        book = dict(self.book, watch=codes)
        save(self.path, book)
        self.book = book
        self.next_quote = 0

    def add(self):
        try:
            code = fm.symbol(self.entry.text())
            if code not in self.book["watch"]:
                if len(self.book["watch"]) >= 40:
                    raise ValueError("最多 40 个合约")
                self.change_watch(self.book["watch"] + [code])
            self.entry.clear()
            self.choose(code)
        except (ValueError, OSError) as e:
            self.message.setText(str(e)[:50])

    def remove(self):
        if self.code in self.book["positions"] or len(self.book["watch"]) == 1:
            self.message.setText("请保留持仓合约及至少一个自选")
            return
        try:
            self.change_watch([c for c in self.book["watch"] if c != self.code])
            self.quotes.pop(self.code, None)
            self.choose(self.book["watch"][0])
        except OSError as e:
            self.message.setText(str(e)[:50])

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
                if key == "quote":
                    self.quotes = data
                    self.status.setText(
                        f"新浪快照  {datetime.now(CN):%H:%M:%S}   {len(data)}/{len(watch)}   每约 3 秒刷新 · 可能延迟"
                    )
                    self.render()
                else:
                    self.draw(data)
            except (OSError, ValueError, TypeError, KeyError, IndexError) as e:
                if key == "quote":
                    self.quotes = {}
                    self.status.setText("行情失败，自动重试 · " + str(e)[:50])
                    self.render()
                else:
                    self.caption.setText("K 线未更新 · " + str(e)[:50])
        if now >= self.next_quote and "quote" not in self.pending:
            self.pending["quote"] = (watch, self.pool.submit(fm.fetch, watch))
            self.next_quote = now + 3
        if now >= self.next_chart and "chart" not in self.pending:
            self.pending["chart"] = (chart, self.pool.submit(fm.history, *chart))
            self.next_chart = now + 60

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
        codes = self.book["watch"]
        rows = []
        for code in codes:
            q = self.quotes.get(code, {})
            rows.append(
                [
                    code,
                    q.get("name", "暂无报价"),
                    *[q.get(k) for k in ("last", "pct", "bid", "ask", "volume", "oi")],
                    str(q["stamp"])[:19] if q else "—",
                ]
            )
        fill(
            self.grid,
            [
                "合约",
                "名称",
                "最新",
                "涨跌 %",
                "买一",
                "卖一",
                "成交量",
                "持仓量",
                "源时间",
            ],
            rows,
        )
        self.grid.setSortingEnabled(False)
        self.grid.horizontalHeader().setSectionResizeMode(
            8, W.QHeaderView.ResizeMode.ResizeToContents
        )
        for i in range(self.grid.rowCount()):
            if self.grid.item(i, 0).text() == self.code:
                self.grid.selectRow(i)
        q = self.quotes.get(self.code, {})
        self.label.setText(
            f"{self.code}   {q.get('name', '')}   最新 {q.get('last', '—')}"
        )
        for b in self.buttons:
            b.setEnabled(bool(q) and self.code[-2].isdigit())
        pos, equity, margin = fm.account(self.book, self.quotes)
        self.balance.setText(
            f"期货模拟   余额 {self.book['cash']:,.2f}     "
            + (
                f"权益 {equity:,.2f}     保证金 {margin:,.2f}     可用 {equity - margin:,.2f}"
                if equity is not None
                else "持仓缺少报价，暂停估值"
            )
        )
        fill(
            self.positions,
            [
                "合约",
                "方向",
                "手数",
                "均价",
                "最新",
                "浮盈亏",
                "保证金",
                "乘数",
                "保证金 %",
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
                "价格",
                "手续费",
                "毛平仓盈亏",
                "行情时间",
                "模式",
                "乘数",
                "保证金 %",
            ],
            list(reversed(self.book["trades"][-200:])),
        )
        for i in (0, 7):
            self.trades.setColumnWidth(i, 170)

    def execute(self, action):
        try:
            book = fm.trade(
                self.book,
                self.quotes,
                self.code,
                action,
                self.qty.value(),
                self.size.value(),
                self.rate.value(),
                self.fee.value(),
                self.practice.isChecked(),
            )
            save(self.path, book)
        except (ValueError, OSError) as e:
            self.message.setText(str(e)[:55])
            return
        self.book = book
        self.choose(self.code)
        self.message.setText(
            f"{self.code} 模拟{action} {self.qty.value()} 手 @ {self.quotes[self.code]['last']:g}"
        )
