"""Desktop research and local portfolio tools; deliberately no order gateway."""

import json
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from PySide6 import QtWidgets as W, QtCore as C, QtGui as G
import pyqtgraph as pg
from universe import STATEMENTS, statement
from universe import (
    CN,
    HOME,
    CACHE,
    save,
    num,
    snapshot,
    node,
    rank,
    spelling,
    sectors,
    fundamentals,
)
from research import REPORTS, PAPER, report, load, value, holding, submit, settle
from operations import BACKUPS, LOGIN, login, backup, recap, alerts
from ashare import market, parse_codes


def button(text, func):
    b = W.QPushButton(text)
    b.clicked.connect(lambda: func())
    return b


def line(ph, width=115):
    w = W.QLineEdit()
    w.setPlaceholderText(ph)
    w.setMaximumWidth(width)
    return w


def combo(items):
    w = W.QComboBox()
    w.addItems(items)
    return w


def spin(value, maximum=999, decimals=0):
    w = W.QDoubleSpinBox() if decimals else W.QSpinBox()
    if decimals:
        w.setDecimals(decimals)
    w.setRange(0, maximum)
    w.setValue(value)
    return w


def row(parent, *controls):
    h = W.QHBoxLayout()
    for c in controls:
        if c is None:
            h.addStretch()
        else:
            h.addWidget(W.QLabel(c) if isinstance(c, str) else c)
    parent.addLayout(h)


def table():
    t = W.QTableWidget()
    t.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(W.QAbstractItemView.SelectionMode.SingleSelection)
    t.verticalHeader().setDefaultSectionSize(29)
    t.setAlternatingRowColors(True)
    t.horizontalHeader().setStretchLastSection(True)
    return t


def fill(t, headers, rows):
    t.setSortingEnabled(False)
    t.clearContents()
    t.setColumnCount(len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setRowCount(len(rows))
    for i, values in enumerate(rows):
        for j, v in enumerate(values):
            item = W.QTableWidgetItem()
            if isinstance(v, float):
                v = round(v, 3)
            item.setData(C.Qt.ItemDataRole.DisplayRole, v if v is not None else "—")
            if headers[j] == "涨跌 %" and v:
                item.setForeground(G.QColor("#ff727e" if v > 0 else "#39d7aa"))
            t.setItem(i, j, item)
    t.horizontalHeader().setSortIndicator(-1, C.Qt.SortOrder.AscendingOrder)
    t.setSortingEnabled(True)


class Desk(W.QWidget):
    def __init__(self, main, gateway):
        super().__init__(main, C.Qt.WindowType.Window)
        self.main = main
        self.gw = gateway
        self.setWindowTitle("未元  ·  A 股与期货研究模拟")
        self.resize(1260, 820)
        self.pool = ThreadPoolExecutor(3)
        self.jobs = {}
        self.s = load()
        self.doc = {"rows": [], "stamp": "无"}
        self.universe = []
        self.member = None
        self.auto = ""
        self.retry_at = 0
        self.last_report = ""
        self.last_refresh = 0
        self.quotes = {}
        self.selection = None
        self.page = W.QTabWidget()
        self.setStyleSheet(
            "QTabBar::tab {padding:9px 15px;} QTabBar::tab:selected {color:#95d8ff;border-bottom:2px solid #4eb8fe;} QPushButton {padding:6px 10px;} QHeaderView::section {padding:5px;}"
        )
        layout = W.QVBoxLayout(self)
        layout.addWidget(self.page)
        self.notice = W.QLabel("新浪公开快照可能延迟。模拟操作仅存本机。")
        layout.addWidget(self.notice)
        self.market_ui()
        self.sector_ui()
        self.research_ui()
        self.paper_ui()
        self.system_ui()
        from futures_panel import FuturesPanel

        self.futures = FuturesPanel(self)
        self.page.addTab(self.futures, "期货行情与模拟")
        if self.home.currentIndex() == 6:
            self.page.setCurrentIndex(6)
        self.tray = W.QSystemTrayIcon(main.windowIcon(), self)
        menu = W.QMenu(self)
        menu.addAction("显示研究台", self.reveal)
        menu.addAction("显示主窗口", self.restore)
        menu.addAction("退出", self.exit_app)
        self.tray.setContextMenu(menu)
        self.tray.setToolTip("未元行情 · 仅模拟")
        self.tray.activated.connect(
            lambda reason: (
                self.reveal()
                if reason == W.QSystemTrayIcon.ActivationReason.Trigger
                else None
            )
        )
        self.tray.show()
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.pulse)
        self.timer.start(1000)
        path = CACHE / "market.json"
        if path.exists():
            self.apply(json.loads(path.read_text()))
        else:
            self.reload()
        self.render_account()
        if self.page.currentIndex() == 2:
            self.fetch_fin()

    def reveal(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def exit_app(self):
        self.restore()
        self.main.close()

    def restore(self):
        self.main.showMaximized()
        self.main.raise_()
        self.main.activateWindow()

    def tab(self, name):
        w = W.QWidget()
        self.page.addTab(w, name)
        return W.QVBoxLayout(w)

    def run(self, name, task, callback):
        if name in self.jobs:
            return
        self.jobs[name] = (self.pool.submit(task), callback)
        self.notice.setText(name + "处理中…")

    def error(self, e):
        self.notice.setText("未完成 · " + str(e)[:155])

    def market_ui(self):
        l = self.tab("市场与选股")
        self.head = W.QLabel()
        self.head.setStyleSheet("font-size:17px;color:#92d6fa;padding:9px")
        self.search = line("代码、名称、拼音", 205)
        self.search.textChanged.connect(self.filter)
        self.sort = combo(["涨幅", "跌幅", "成交额", "换手", "多因子", "市值"])
        self.sort.currentIndexChanged.connect(self.filter)
        self.board = combo(["沪深京", "沪市", "深市", "北交所"])
        self.board.currentIndexChanged.connect(self.filter)
        self.minpct = line("最低涨幅 %")
        self.maxpe = line("最高正 PE")
        self.amount = line("最低成交额 亿", 135)
        for w in [self.minpct, self.maxpe, self.amount]:
            w.returnPressed.connect(self.filter)
        self.count = W.QLabel()
        self.stamp = W.QLabel()
        self.prev = button("上一页", lambda: self.turn(-1))
        self.next = button("下一页", lambda: self.turn(1))
        self.t = table()
        self.t.cellDoubleClicked.connect(lambda *_: self.add(True))
        self.t.currentCellChanged.connect(self.pick)
        l.addWidget(self.head)
        row(
            l,
            self.search,
            self.board,
            self.sort,
            self.minpct,
            self.maxpe,
            self.amount,
            button("筛选", self.filter),
            button("清空", self.clear),
            None,
            button("刷新全市场", self.reload),
        )
        row(l, self.count, None, self.stamp)
        l.addWidget(self.t)
        row(
            l,
            button("加入自选", self.add),
            button("打开图表", lambda: self.add(True)),
            button("财务与估值", self.finance),
            button("设置提醒 / 模拟", self.go_paper),
            None,
            self.prev,
            self.next,
        )
        l.addWidget(
            W.QLabel(
                "排名按全部筛选结果计算，表头只排序本页。多因子分为正 PE、正 PB 的逆序及成交额、涨幅的正序百分位等权合成，满分 100。"
            )
        )

    def pick(self, i, *args):
        if i >= 0 and self.t.item(i, 0):
            self.selection = self.t.item(i, 0).text()

    def selected(self):
        i = self.t.currentRow()
        if i < 0:
            self.error("请先选中一只股票")
            return
        return self.t.item(i, 0).text()

    def clear(self):
        self.member = None
        for w in (self.search, self.minpct, self.maxpe, self.amount):
            w.clear()
        self.board.setCurrentIndex(0)
        self.filter()

    def reload(self):
        self.run("全市场行情", snapshot, self.apply)

    def apply(self, doc):
        self.doc = doc
        self.universe = rank(doc["rows"])
        for r in self.universe:
            r["search"] = r["code"] + " " + spelling(r["name"])
        n = len(self.universe)
        up = sum(num(r, "changepercent") > 0 for r in self.universe)
        down = sum(num(r, "changepercent") < 0 for r in self.universe)
        total = sum(num(r, "amount") for r in self.universe) / 1e8
        self.head.setText(
            f"沪深京   {n:,}    /    上涨  {up:,}     下跌  {down:,}    /    成交额  {total:,.1f} 亿"
        )
        self.stamp.setText("新浪 · 分页快照抓取于 " + doc["stamp"])
        self.filter()

    def filter(self, *args):
        q = self.search.text().strip().lower()
        try:
            a, b, c = [
                float(w.text()) if w.text().strip() else None
                for w in (self.minpct, self.maxpe, self.amount)
            ]
        except ValueError:
            return self.error("筛选条件应为数字")
        ex = ["", "sh", "sz", "bj"][self.board.currentIndex()]
        data = [
            r
            for r in self.universe
            if q in r["search"]
            and r["symbol"].startswith(ex)
            and (self.member is None or r["code"] in self.member[1])
            and (a is None or num(r, "changepercent") >= a)
            and (b is None or 0 < num(r, "per") <= b)
            and (c is None or num(r, "amount") >= c * 1e8)
        ]
        idx = self.sort.currentIndex()
        key = [
            "changepercent",
            "changepercent",
            "amount",
            "turnoverratio",
            "score",
            "mktcap",
        ][idx]
        self.rows = sorted(data, key=lambda r: num(r, key), reverse=idx != 1)
        self.offset = 0
        self.turn(0)

    def turn(self, delta):
        self.offset = max(self.offset + delta * 100, 0)
        part = self.rows[self.offset : self.offset + 100]
        self.prev.setEnabled(self.offset > 0)
        self.next.setEnabled(self.offset + 100 < len(self.rows))
        self.count.setText(
            (self.member[0] + " · " if self.member else "")
            + f"{len(self.rows):,} 只  /  第 {self.offset // 100 + 1} 页"
        )
        fill(
            self.t,
            [
                "代码",
                "名称",
                "现价",
                "涨跌 %",
                "成交额 亿",
                "换手 %",
                "PE",
                "PB",
                "市值 亿",
                "因子分",
                "报价时间",
            ],
            [
                (
                    r["code"],
                    r["name"],
                    num(r, "trade"),
                    num(r, "changepercent"),
                    num(r, "amount") / 1e8,
                    num(r, "turnoverratio"),
                    num(r, "per"),
                    num(r, "pb"),
                    num(r, "mktcap") / 1e4,
                    r["score"],
                    r.get("ticktime"),
                )
                for r in part
            ],
        )

    def add(self, chart=False):
        code = self.selected()
        if not code:
            return
        try:
            if code not in self.gw.codes:
                self.gw.replace(parse_codes(" ".join((*self.gw.codes, code))))
            self.notice.setText(code + " 已在自选列表，后台将同步历史")
            if chart:
                panel = self.main.trading_widget
                panel.symbol_line.setText(code)
                panel.symbol_line.returnPressed.emit()
                a = self.main.analysis
                a.open_selected()
                a.code.setCurrentText(code)
                a.update_data()
            return code
        except Exception as e:
            self.error(e)

    def sector_ui(self):
        l = self.tab("行业与概念")
        self.kind = combo(["行业", "概念"])
        row(
            l,
            self.kind,
            button("加载板块", self.load_sectors),
            button("查看成分股", self.members),
            None,
            "来源  新浪财经",
        )
        self.st = table()
        self.st.cellDoubleClicked.connect(lambda *_: self.members())
        l.addWidget(self.st)
        self.kind.activated.connect(lambda *_: self.load_sectors())
        self.page.currentChanged.connect(
            lambda i: self.load_sectors() if i == 1 and not self.st.rowCount() else None
        )
        l = self.tab("财务数据")
        self.code = line("六位代码")
        self.code.setText(self.gw.codes[0])
        self.company = W.QLabel()
        self.sheet = combo(["主要指标", *STATEMENTS])
        self.sheet.activated.connect(lambda *_: self.fetch_fin())
        self.code.returnPressed.connect(self.fetch_fin)
        row(
            l,
            self.code,
            self.sheet,
            button("查询财报", self.fetch_fin),
            self.company,
            None,
            "东方财富 · 三表摘要单位亿元",
        )
        self.ft = table()
        l.addWidget(self.ft)
        self.page.currentChanged.connect(lambda i: self.fetch_fin() if i == 2 else None)

    def load_sectors(self):
        kind = ["industry", "class"][self.kind.currentIndex()]

        def show(data):
            if kind != ["industry", "class"][self.kind.currentIndex()]:
                return
            fill(
                self.st,
                ["板块", "数量", "涨跌 %", "成交额 亿", "领涨股", "领涨 %", "标识"],
                [
                    (
                        r[1],
                        int(r[2]),
                        float(r[5]),
                        float(r[7]) / 1e8,
                        r[-1],
                        float(r[9]),
                        r[0],
                    )
                    for r in sorted(data, key=lambda x: -float(x[5]))
                ],
            )

        self.run("板块" + kind, lambda: sectors(kind), show)

    def members(self):
        i = self.st.currentRow()
        if i < 0:
            return self.error("请选择板块")
        name = self.st.item(i, 0).text()
        key = self.st.item(i, 6).text()

        def show(rows):
            self.clear()
            self.member = (name, {r["code"] for r in rows})
            self.filter()
            self.page.setCurrentIndex(0)

        self.run("成分股", lambda: node(key), show)

    def finance(self):
        code = self.selected()
        if code:
            self.code.setText(code)
            self.page.setCurrentIndex(2)

    def fetch_fin(self):
        code = self.code.text().strip()
        r = next((x for x in self.universe if x["code"] == code), None)
        self.ft.setRowCount(0)
        if r is None:
            return self.error("请检查股票代码或刷新全市场")
        self.company.setText(f"{r['name']}     PE {r['per']}    PB {r['pb']}")

        kind = self.sheet.currentText()

        def show(data):
            if self.code.text().strip() != code or self.sheet.currentText() != kind:
                return
            if not data:
                raise ValueError("暂无可用财报")
            if kind in STATEMENTS:
                fields = STATEMENTS[kind][1]
                fill(
                    self.ft,
                    ["报告日期", "公告日期", *fields.values()],
                    [
                        [
                            entry["REPORT_DATE"][:10],
                            (entry.get("NOTICE_DATE") or "")[:10],
                            *[
                                num(entry, k) / 1e8
                                if entry.get(k) is not None
                                else None
                                for k in fields
                            ],
                        ]
                        for entry in data
                    ],
                )
                return
            fields = [
                "TOTALOPERATEREVE",
                "TOTALOPERATEREVETZ",
                "PARENTNETPROFIT",
                "PARENTNETPROFITTZ",
                "EPSJB",
                "BPS",
                "ROEJQ",
                "XSMLL",
                "ZCFZL",
                "MGJYXJJE",
            ]
            fill(
                self.ft,
                [
                    "报告日期",
                    "营收 亿",
                    "同比 %",
                    "净利 亿",
                    "同比 %",
                    "EPS",
                    "每股净资产",
                    "ROE %",
                    "毛利率 %",
                    "负债率 %",
                    "每股现金流",
                ],
                [
                    [r["REPORT_DATE"][:10]]
                    + [
                        num(r, k) / (1e8 if j in (0, 2) else 1)
                        if r.get(k) != None
                        else None
                        for j, k in enumerate(fields)
                    ]
                    for r in data
                ],
            )

        self.run(
            "财报" + code + kind,
            lambda: (
                statement(code, kind)
                if kind in STATEMENTS
                else fundamentals(r["symbol"])
            ),
            show,
        )

    def research_ui(self):
        l = self.tab("组合回测")
        self.port = line("逗号分隔的代码", 500)
        self.port.setText(",".join(self.gw.codes))
        self.fast = spin(5)
        self.slow = spin(20)
        row(
            l,
            self.port,
            button("读取自选", lambda: self.port.setText(",".join(self.gw.codes))),
            "短期",
            self.fast,
            "长期",
            self.slow,
            button("回测、优化与生成报告", self.backtest),
            None,
        )
        self.plot = pg.PlotWidget(background="#101924")
        self.plot.showGrid(x=True, y=True, alpha=0.15)
        self.plot.setLabel("left", "组合净值")
        self.plot.setLabel("bottom", "交易日序号")
        l.addWidget(self.plot, 2)
        self.output = W.QTextBrowser()
        self.output.setPlainText(
            "使用已同步的不复权日线并在内存中前复权。每只股票至少需要 180 根日线。\n本地岭回归检验只分析历史预测误差，所有报告保存在 runtime/reports。"
        )
        l.addWidget(self.output, 3)

    def backtest(self):
        try:
            codes = parse_codes(self.port.text())
        except Exception as e:
            return self.error(e)
        args = (
            codes,
            self.fast.value(),
            self.slow.value(),
            self.s["fee"],
            self.s["tax"],
        )

        def show(result):
            text, nav, path = result
            self.output.setMarkdown(text)
            self.plot.clear()
            self.plot.plot(nav.values, pen=pg.mkPen("#56cffa", width=2))
            self.notice.setText(str(path))

        self.run("回测", lambda: report(*args), show)

    def go_paper(self):
        code = self.add()
        if code:
            self.order_code.setText(code)
            self.page.setCurrentIndex(4)

    def paper_ui(self):
        l = self.tab("模拟与预警")
        self.assets = W.QLabel()
        self.assets.setStyleSheet("font-size:17px;color:#92d6fa;padding:8px")
        l.addWidget(self.assets)
        self.order_code = line("代码")
        self.order_code.setText(self.gw.codes[0])
        self.side = combo(["买", "卖"])
        self.qty = spin(100, 10000000)
        self.price = spin(0, 100000, 2)
        self.op = combo(["≥", "≤", "涨幅≥%", "跌幅≥%"])
        row(
            l,
            "代码",
            self.order_code,
            self.side,
            "股数",
            self.qty,
            "限价 / 提醒价",
            self.price,
            button("模拟委托", self.order),
            None,
            self.op,
            button("添加提醒", self.alert),
        )
        self.marketline = W.QLabel()
        l.addWidget(self.marketline)
        self.pos = table()
        l.addWidget(self.pos)
        self.book = table()
        l.addWidget(self.book)
        self.rules = table()
        l.addWidget(self.rules)
        row(
            l,
            button("撤选中模拟单", self.cancel),
            button("删除选中提醒", self.remove),
            None,
            "仅模拟 · 盘中按后续买一卖一整笔撮合，收盘失效。止盈止损只提醒。",
        )
        self.params = {}
        h = W.QHBoxLayout()
        for key, name in [
            ("fee", "佣金 ‰"),
            ("tax", "卖出税 ‰"),
            ("cap", "单股上限 %"),
            ("stop", "止损 %"),
            ("take", "止盈 %"),
        ]:
            unit = 1000 if key in ("fee", "tax") else 100
            field = spin(self.s[key] * unit, 10 if unit == 1000 else 100, 3)
            self.params[key] = (field, unit)
            h.addWidget(W.QLabel(name))
            h.addWidget(field)
        h.addWidget(button("保存参数", self.settings))
        l.addLayout(h)

    def persist(self):
        save(PAPER, self.s)
        self.render_account()

    def settings(self):
        self.s.update(
            {key: field.value() / unit for key, (field, unit) in self.params.items()}
        )
        self.persist()
        self.notice.setText("模拟参数已保存")

    def subscribe(self):
        code = self.order_code.text().strip()
        market(code)
        if code not in self.gw.codes:
            self.gw.replace(parse_codes(" ".join((*self.gw.codes, code))))
        return code

    def order(self):
        try:
            now = datetime.now(CN)
            if now.weekday() >= 5 or now.hour >= 15:
                raise ValueError("已收盘，模拟单仅当日有效，请在交易日 15:00 前提交")
            submit(
                self.s,
                self.subscribe(),
                self.side.currentText(),
                self.qty.value(),
                self.price.value(),
                now,
            )
            self.persist()
            self.notice.setText("已加入模拟队列，等待连续竞价及新快照")
        except Exception as e:
            self.error(e)

    def alert(self):
        try:
            code = self.subscribe()
            if not self.price.value():
                raise ValueError("提醒价格应大于零")
            self.s["alerts"].append(
                dict(
                    code=code,
                    op=self.op.currentText(),
                    price=self.price.value(),
                    tag="买入观察" if self.side.currentText() == "买" else "卖出观察",
                )
            )
            self.persist()
        except Exception as e:
            self.error(e)

    def cancel(self):
        i = self.book.currentRow()
        if i >= 0:
            o = self.s["orders"][int(self.book.item(i, 0).text()) - 1]
            if o["state"] == "待撮合":
                o["state"] = "已撤"
                self.persist()

    def remove(self):
        i = self.rules.currentRow()
        if i >= 0:
            del self.s["alerts"][int(self.rules.item(i, 0).text()) - 1]
            self.persist()

    def render_account(self):
        s = self.s
        nav = value(s, self.quotes)
        self.assets.setText(
            f"模拟资产  {nav:,.2f}     现金余额  {s['cash']:,.2f}     总盈亏  {nav - 1000000:+,.2f}     当前回撤  {nav / s['high'] - 1:.2%}"
        )
        rows = []
        for c in sorted({x["code"] for x in s["lots"]}):
            n = holding(s, c)
            avg = sum(l["cost"] * l["qty"] for l in s["lots"] if l["code"] == c) / n
            p = getattr(self.quotes.get(c), "last_price", 0)
            rows.append(
                [
                    c,
                    n,
                    holding(s, c, str(datetime.now(CN).date())),
                    avg,
                    p or None,
                    (p - avg) * n if p else None,
                    100 * p * n / nav if p else None,
                ]
            )
        fill(
            self.pos,
            ["模拟持仓", "股数", "T+1 可卖", "成本", "现价", "浮盈亏", "仓位 %"],
            rows,
        )
        fills = {o["time"]: o for o in s["fills"]}
        fill(
            self.book,
            [
                "序号",
                "日期",
                "代码",
                "方向",
                "股数",
                "限价",
                "状态",
                "成交价",
                "佣金",
                "印花税",
            ],
            [
                [
                    i + 1,
                    o["day"],
                    o["code"],
                    o["side"],
                    o["qty"],
                    o["limit"],
                    o["state"],
                    *[
                        fills.get(o["time"], {}).get(k)
                        for k in ("price", "commission", "stamp")
                    ],
                ]
                for i, o in reversed(list(enumerate(s["orders"])))
            ],
        )
        fill(
            self.rules,
            ["序号", "观察提醒", "代码", "条件", "价格", "触发时间"],
            [
                [i + 1, r["tag"], r["code"], r["op"], r["price"], r.get("done", "等待")]
                for i, r in enumerate(s["alerts"])
            ],
        )

    def system_ui(self):
        l = self.tab("复盘与设置")
        self.events = W.QTextBrowser()
        self.startup = W.QCheckBox("登录 Mac 后在后台启动")
        self.startup.setChecked(LOGIN.exists())
        self.startup.clicked.connect(self.toggle)
        self.home = combo(
            [
                "市场与选股",
                "行业与概念",
                "财务数据",
                "组合回测",
                "模拟与预警",
                "复盘与设置",
                "期货行情与模拟",
            ]
        )
        self.pref = HOME / "desktop.json"
        if self.pref.exists():
            index = json.loads(self.pref.read_text()).get("home", 0)
            self.home.setCurrentIndex(index)
            self.page.setCurrentIndex(index)
        controls = (self.board, self.sort, self.minpct, self.maxpe, self.amount)
        if self.pref.exists():
            vals = json.loads(self.pref.read_text()).get("filters", [])
            for w, v in zip(controls, vals):
                if isinstance(w, W.QComboBox):
                    w.setCurrentIndex(v)
                else:
                    w.setText(v)

        def store(*args):
            save(
                self.pref,
                {
                    "home": self.home.currentIndex(),
                    "filters": [
                        w.currentIndex() if isinstance(w, W.QComboBox) else w.text()
                        for w in controls
                    ],
                },
            )
            self.notice.setText("首页与市场筛选偏好已保存")

        self.home.activated.connect(store)
        row(
            l,
            "默认首页",
            self.home,
            button("记住当前筛选与排序", store),
            self.startup,
            button("隐藏到菜单栏", self.hide_all),
            None,
        )
        row(
            l,
            button("生成市场复盘", self.summary),
            button("报告目录", lambda: self.open_dir(REPORTS)),
            button("核对并补齐近期数据", self.repair),
            button("立即备份", self.backup),
            button("备份目录", lambda: self.open_dir(BACKUPS)),
            None,
        )
        l.addWidget(
            W.QLabel(
                "工作日 15:05 后启动或运行时自动复盘并备份，保留最近 14 个备份日期。\n提醒依赖程序运行、自选订阅和系统通知权限。模拟资金初始 100 万元，单笔最低佣金 5 元。"
            )
        )
        l.addWidget(self.events)
        self.events.setPlainText("本机研究环境 · 模拟账户与券商隔离\n" + str(REPORTS))

    def open_dir(self, path):
        path.mkdir(exist_ok=True)
        G.QDesktopServices.openUrl(C.QUrl.fromLocalFile(str(path)))

    def toggle(self, enabled):
        try:
            login(enabled)
        except Exception as e:
            self.startup.setChecked(LOGIN.exists())
            self.error(e)

    def hide_all(self):
        if not W.QSystemTrayIcon.isSystemTrayAvailable():
            return self.error("系统菜单栏不可用")
        self.main.analysis.hide()
        self.main.hide()
        self.hide()

    def notify(self, msg):
        self.notice.setText(msg)
        self.events.append(datetime.now(CN).strftime("%H:%M:%S ") + msg)
        self.tray.showMessage("未元行情", msg)

    def summary(self):
        if self.doc["rows"]:
            path = recap(self.doc)
            self.events.setMarkdown(path.read_text())
            self.notice.setText(str(path))

    def repair(self):
        self.main.recorder.audit.clear()
        self.main.recorder.refresh.set()
        self.events.setPlainText("正在核对自选股，范围限于公开接口返回的近期记录。")
        self.audit_running = True

    def backup(self):
        self.run(
            "备份", backup, lambda path: self.events.append("已校验备份 " + str(path))
        )

    def pulse(self):
        for name, (future, callback) in list(self.jobs.items()):
            if future.done():
                del self.jobs[name]
                try:
                    self.notice.setText(name + "已完成")
                    callback(future.result())
                except Exception as e:
                    self.error(e)
                    if name in ("收盘复盘", "备份"):
                        self.auto = ""
                        self.retry_at = datetime.now(CN).timestamp() + 600
                    self.events.append(name + "失败 " + str(e)[:170])
        if getattr(self, "audit_running", False):
            audit = self.main.recorder.audit.copy()
            if audit:
                self.events.setPlainText(
                    "近期数据核对 · 比对公开接口的时间戳，不填造停牌或无成交数据。\n"
                    + "\n".join(audit.values())
                )
                if len(audit) >= 2 * len(self.gw.codes):
                    self.audit_running = False
        now = datetime.now(CN)
        self.quotes = {
            t.symbol: t
            for t in self.main.main_engine.get_all_ticks()
            if t.gateway_name == "SINA" and t.symbol in self.gw.codes
        }
        needed = (
            {r["code"] for r in self.s["alerts"] if not r.get("done")}
            | {l["code"] for l in self.s["lots"]}
            | {o["code"] for o in self.s["orders"] if o["state"] == "待撮合"}
        )
        missing = needed - set(self.gw.codes)
        if missing:
            self.notice.setText(
                "以下标的已移出自选，提醒或撮合暂停，请加回自选  "
                + ", ".join(sorted(missing))
            )
        tick = self.quotes.get(self.order_code.text().strip())
        self.marketline.setText(
            f"{tick.name}    最新 {tick.last_price}    买一 {tick.bid_price_1}    卖一 {tick.ask_price_1}    报价 {tick.datetime:%m-%d %H:%M:%S}"
            if tick
            else "等待自选股报价"
        )
        old = json.dumps(self.s)
        n = len(self.s["fills"])
        settle(self.s, self.quotes, now)
        messages = alerts(self.s, self.quotes, now)
        self.s["high"] = max(self.s["high"], value(self.s, self.quotes))
        if json.dumps(self.s) != old:
            self.persist()
            if len(self.s["fills"]) > n:
                messages.append("模拟成交，请查看模拟账户")
            for msg in messages:
                self.notify(msg)
        elif self.s["lots"] and now.second % 5 == 0 and self.page.currentIndex() == 4:
            self.render_account()
        day = str(now.date())
        hm = now.hour * 100 + now.minute
        if (
            now.weekday() < 5
            and (930 <= hm < 1130 or 1300 <= hm < 1500)
            and now.timestamp() - self.last_refresh > 600
        ):
            self.last_refresh = now.timestamp()
            if self.isVisible() and self.page.currentIndex() == 0:
                self.reload()
        if (
            now.weekday() < 5
            and hm >= 1505
            and self.last_report != day
            and self.main.recorder.changed >= 2 * len(self.gw.codes)
        ):
            self.last_report = day
            path = REPORTS / (day + "-自选研究.md")
            if not path.exists():
                params = (self.gw.codes, 5, 20, self.s["fee"], self.s["tax"])

                def finish(res):
                    res[2].replace(path)
                    self.events.append("已生成 " + path.name)

                self.run("每日研究", lambda: report(*params), finish)

        if (
            now.weekday() < 5
            and (now.hour, now.minute) >= (15, 5)
            and self.auto != day
            and now.timestamp() >= self.retry_at
        ):
            self.auto = day
            self.backup()
            if self.doc["stamp"].startswith(day) and self.doc["stamp"][-5:] >= "15:05":
                self.summary()
            else:
                self.run(
                    "收盘复盘", snapshot, lambda d: (self.apply(d), self.summary())
                )


def install_desk(main, gateway):
    main.desk = Desk(main, gateway)
    main.widgets["ResearchDesk"] = main.desk
    main.menuBar().addAction("研究与模拟", main.desk.reveal)
