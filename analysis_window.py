"""Interactive unadjusted charts and indicator overlays for the selected A-share."""

from datetime import datetime, timedelta
from dataclasses import replace
import numpy as np
import pyqtgraph as pg
import talib as ta
from PySide6 import QtWidgets as W, QtCore
from ashare import CN, market, PREFIX
from universe import factors, transform
from concurrent.futures import ThreadPoolExecutor

POOL = ThreadPoolExecutor(2)
from market_data import DAY, MIN
from vnpy.trader.object import BarData

RED, GREEN = "#f96970", "#22c797"
COLORS = ["#55befb", "#ffcc63", "#ce98ff"]


def live_bar(rows, tick, interval):
    if not tick or tick.last_price <= 0 or not tick.open_price:
        return rows
    dt = tick.datetime.replace(second=0, microsecond=0)
    if interval == DAY:
        dt = dt.replace(hour=0, minute=0)
        prices = (
            tick.open_price,
            tick.high_price,
            tick.low_price,
            tick.volume,
            tick.turnover,
        )
    else:
        hm = dt.hour * 100 + dt.minute
        if hm in (1130, 1500):
            dt -= timedelta(minutes=1)
        elif not (930 <= hm < 1130 or 1300 <= hm < 1500):
            return rows
        today = [b for b in rows if b.datetime.date() == dt.date() and b.datetime < dt]
        vol = max(0, tick.volume - sum(b.volume for b in today))
        amount = max(0, tick.turnover - sum(b.turnover for b in today))
        prices = tick.last_price, tick.last_price, tick.last_price, vol, amount
    if rows and rows[-1].datetime == dt and rows[-1].gateway_name != "SINA":
        # Keep a completed database bar, even if a quote is late.
        return rows
    if rows and rows[-1].datetime > dt:
        return rows
    o, h, l, v, a = prices
    bar = BarData(
        gateway_name="SINA",
        symbol=tick.symbol,
        exchange=tick.exchange,
        interval=interval,
        datetime=dt,
        open_price=o,
        high_price=h,
        low_price=l,
        close_price=tick.last_price,
        volume=v,
        turnover=a,
    )
    if rows and rows[-1].datetime == dt:
        if interval == MIN:
            old = rows[-1]
            bar = replace(
                bar,
                open_price=old.open_price,
                high_price=max(h, old.high_price),
                low_price=min(l, old.low_price),
            )
        return rows[:-1] + [bar]
    return rows + [bar]


def indicators(high, low, c, signal):
    if signal == "MACD":
        dif, dea, hist = ta.MACD(c)
        return {"DIF": dif, "DEA": dea}, 2 * hist
    if signal == "RSI":
        return {f"RSI{n}": ta.RSI(c, n) for n in (6, 12, 24)}, None
    k, d = ta.STOCH(high, low, c, 9, 3, 1, 3, 1)
    return {"K": k, "D": d, "J": 3 * k - 2 * d}, None


class Analysis(W.QWidget):
    def __init__(self, main, gateway):
        super().__init__(main, QtCore.Qt.WindowType.Window)
        self.main, self.gateway, self.rec = main, gateway, main.recorder
        self.bars = []
        self.setWindowTitle("A 股分析  ·  新浪财经  /  不复权")
        self.resize(1120, 760)
        self.key = None
        self.cache = None
        layout = W.QVBoxLayout(self)
        tools = W.QHBoxLayout()
        layout.addLayout(tools)
        self.code, self.mode, self.overlay, self.signal = [
            W.QComboBox() for _ in range(4)
        ]
        for box, items in [
            (self.code, gateway.codes),
            (
                self.mode,
                [
                    "日 K",
                    "分钟 K",
                    "分时",
                    "周 K",
                    "月 K",
                    "5 分钟",
                    "15 分钟",
                    "30 分钟",
                    "60 分钟",
                ],
            ),
            (self.overlay, ["均线 MA", "布林带 BOLL"]),
            (self.signal, ["MACD", "KDJ", "RSI"]),
        ]:
            box.addItems(items)
            box.setMinimumWidth(116)
            tools.addWidget(box)
            box.currentIndexChanged.connect(self.reset)
        self.adjust = W.QComboBox()
        self.adjust.addItems(["不复权", "前复权", "后复权"])
        self.adjust.currentIndexChanged.connect(self.reset)
        tools.addWidget(self.adjust)
        self.future = None
        self.factor_key = None
        button = W.QPushButton("同步历史")
        button.clicked.connect(self.rec.refresh.set)
        tools.addWidget(button)
        tools.addStretch()
        self.status = W.QLabel()
        tools.addWidget(self.status)
        self.summary = W.QLabel()
        self.summary.setStyleSheet("color:#b5dafa;font-size:15px;padding:5px")
        layout.addWidget(self.summary)
        self.canvas = pg.GraphicsLayoutWidget()
        self.canvas.setBackground("#101924")
        layout.addWidget(self.canvas)
        self.plots = [self.canvas.addPlot(row=i, col=0) for i in range(3)]
        for i, p in enumerate(self.plots):
            p.showGrid(x=True, y=True, alpha=0.15)
            p.getAxis("left").setWidth(85)
            p.setMenuEnabled(False)
            p.setMouseEnabled(x=True, y=False)
            p.disableAutoRange()
            if i:
                p.setXLink(self.plots[0])
            if i < 2:
                p.hideAxis("bottom")
            self.canvas.ci.layout.setRowStretchFactor(i, [5, 1, 2][i])
        self.plots[0].sigXRangeChanged.connect(self.rescale)
        self.canvas.scene().sigMouseMoved.connect(self.hover)
        self.footer = W.QLabel(
            "滚轮缩放 · 拖动平移 · 指针查看数值  |  未完成 K 线由快照估算，可能延迟"
        )
        layout.addWidget(self.footer)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.update_data)
        self.timer.start(900)
        for box in (self.mode, self.signal, self.overlay, self.code, self.adjust):
            box.activated.connect(self.update_data)

    def reset(self, *args):
        self.key = None

    def open_selected(self):
        code = self.main.trading_widget.symbol_line.text()
        self.code.setCurrentText(code)
        self.show()
        self.raise_()
        self.activateWindow()
        self.update_data()

    def update_data(self):
        if not self.isVisible():
            return
        code = self.code.currentText()
        if (
            tuple(self.code.itemText(i) for i in range(self.code.count()))
            != self.gateway.codes
        ):
            self.code.clear()
            self.code.addItems(self.gateway.codes)
            self.code.setCurrentText(code)
            code = self.code.currentText()
        ex = market(code)
        tick = self.main.main_engine.get_tick(f"{code}.{ex.value}")
        self.status.setText(
            f"{self.rec.status}  ·  本次录制 {self.rec.count}  {self.rec.error}"
            + (f" · {len(self.rec.faults)} 项待重试" if self.rec.faults else "")
        )
        mode = self.mode.currentIndex()
        self.overlay.setEnabled(mode != 2)
        interval = DAY if mode in (0, 3, 4) else MIN
        self.adjust.setEnabled(mode != 2)
        kind = ["", "qfq", "hfq"][self.adjust.currentIndex()] if mode != 2 else ""
        self.price_label = self.adjust.currentText() if kind else "不复权"
        self.setWindowTitle("A 股分析  ·  新浪财经  /  " + self.price_label)
        pairs = None
        if kind:
            fk = (code, kind, datetime.now(CN).date())
            if self.factor_key != fk:
                self.future = POOL.submit(factors, PREFIX[ex] + code, kind)
                self.factor_key = fk
                for p in self.plots:
                    p.clear()
                self.bars = []
                self.footer.clear()
            if not self.future.done():
                self.summary.setText("读取复权因子…")
                return
            try:
                pairs = self.future.result()
            except Exception:
                self.summary.setText("复权因子暂不可用，请切换不复权")
                return
        else:
            self.factor_key = None
        cache = (code, interval, self.rec.changed)
        key = (cache, tick.datetime if tick else None, id(tick))
        if self.key == key:
            return
        reset = self.key is None
        if self.cache != cache:
            now = datetime.now(CN)
            self.rows = self.rec.db.load_bar_data(
                code,
                ex,
                interval,
                now - timedelta(days=2500 if interval == DAY else 30),
                now,
            )
            self.cache = cache
            former = self.live if self.key and self.key[0][:2] == cache[:2] else []
            self.live = self.rows
            if former and self.rows and former[-1].datetime > self.rows[-1].datetime:
                self.live = self.rows + [
                    b for b in former if b.datetime > self.rows[-1].datetime
                ]
        if self.rows or interval == DAY:
            self.live = live_bar(self.live, tick, interval)
        rows = self.live
        if mode == 2 and rows:
            rows = [b for b in rows if b.datetime.date() == rows[-1].datetime.date()]
        try:
            rows = transform(rows, mode, kind, pairs)
        except ValueError as e:
            self.summary.setText(str(e))
            return
        if not rows:
            self.summary.setText("等待历史数据…")
            self.footer.setText("请检查自选股及网络")
            for p in self.plots:
                p.clear()
            self.bars = []
            return
        if (
            mode == 2
            and self.bars
            and self.bars[-1].datetime.date() != rows[-1].datetime.date()
        ):
            reset = True
        self.key = key
        self.bars = rows
        self.draw(rows, mode, reset)
        self.describe(len(rows) - 1)

    def describe(self, i):
        b = self.bars[i]
        tick = self.main.main_engine.get_tick(b.vt_symbol)
        stamp = b.datetime.strftime("%Y-%m-%d" if b.interval == DAY else "%m-%d %H:%M")
        self.summary.setText(
            f"{tick.name if tick else b.symbol}    {stamp}    开 {b.open_price:.2f}    高 {b.high_price:.2f}    低 {b.low_price:.2f}    收 {b.close_price:.2f}    成交 {b.volume:,.0f} 股"
        )
        self.footer.setText(
            " &nbsp; ".join(
                f'<span style="color:{self.legend[k]}">{k} {v[i]:.3f}</span>'
                for k, v in self.lines.items()
                if np.isfinite(v[i])
            )
            + f" &nbsp; | &nbsp; {self.price_label} · 最新柱可能为快照估算"
        )

    def hover(self, pos):
        if getattr(self, "bars", None):
            i = round(self.plots[0].vb.mapSceneToView(pos).x())
            if 0 <= i < len(self.bars):
                self.describe(i)

    def rescale(self, *args):
        if not getattr(self, "bars", None):
            return
        lo, hi = self.plots[0].viewRange()[0]
        a, b = max(int(lo), 0), min(int(hi) + 1, len(self.bars))
        if a >= b:
            return
        for p, series in zip(self.plots, self.series):
            y = np.concatenate([s[a:b] for s in series])
            y = y[np.isfinite(y)]
            if y.size:
                p.setYRange(float(y.min()), float(y.max()) + 1e-6, padding=0.07)
        step = max(1, (b - a) // 7)
        fmt = (
            "%m-%d %H:%M"
            if self.mode.currentIndex() in (1, 5, 6, 7, 8)
            else "%H:%M"
            if self.mode.currentIndex() == 2
            else "%Y-%m-%d"
        )
        self.plots[-1].getAxis("bottom").setTicks(
            [[(i, self.bars[i].datetime.strftime(fmt)) for i in range(a, b, step)]]
        )

    def draw(self, rows, mode, reset):
        price, vol, osc = self.plots
        for p in self.plots:
            p.clear()
        n = len(rows)
        x = np.arange(n)
        o, h, l, c, v, amount = np.asarray(
            [
                [
                    r.open_price,
                    r.high_price,
                    r.low_price,
                    r.close_price,
                    r.volume,
                    r.turnover,
                ]
                for r in rows
            ],
            float,
        ).T
        if mode == 2:
            price.plot(x, c, pen=pg.mkPen(COLORS[0], width=2))
            avg = np.divide(
                amount.cumsum(),
                v.cumsum(),
                out=np.full(n, np.nan),
                where=v.cumsum() > 0,
            )
            avg[(avg < l.min() * 0.98) | (avg > h.max() * 1.02)] = np.nan
            main = {"分时": c, "均价": avg}
        elif self.overlay.currentIndex():
            main = dict(zip(["上轨", "中轨", "下轨"], ta.BBANDS(c, 20)))
        else:
            main = {f"MA{m}": ta.SMA(c, m) for m in (5, 10, 20)}
        sub, hist = indicators(h, l, c, self.signal.currentText())
        for mask, color in [(c >= o, RED), (c < o, GREEN)]:
            if not mask.any():
                continue
            xx = x[mask]
            if mode != 2:
                price.plot(
                    np.repeat(xx, 2),
                    np.column_stack([l[mask], h[mask]]).ravel(),
                    connect="pairs",
                    pen=color,
                )
                price.addItem(
                    pg.BarGraphItem(
                        x=xx, y0=o[mask], y1=c[mask], width=0.65, pen=color, brush=color
                    )
                )
            vol.addItem(
                pg.BarGraphItem(x=xx, height=v[mask], width=0.7, pen=None, brush=color)
            )
        for p, lines in [(price, main), (osc, sub)]:
            for color, (name, y) in zip(COLORS, lines.items()):
                if name != "分时":
                    p.plot(x, y, pen=pg.mkPen(color, width=1.5), connect="finite")
        if hist is not None:
            for mask, color in [(hist >= 0, RED), (hist < 0, GREEN)]:
                if mask.any():
                    osc.addItem(
                        pg.BarGraphItem(
                            x=x[mask],
                            height=hist[mask],
                            width=0.7,
                            pen=None,
                            brush=color,
                        )
                    )
            sub["MACD"] = hist
        self.lines = {**main, **sub}
        self.legend = {**dict(zip(main, COLORS)), **dict(zip(sub, COLORS))}
        self.legend["MACD"] = "#e5eaf0"
        self.series = [
            [l, h, *main.values()],
            [v, np.zeros(n)],
            [*sub.values(), np.zeros(n)],
        ]
        near_end = price.viewRange()[0][1] >= n - 2
        price.setLimits(xMin=-1, xMax=n + 1, minXRange=min(8, n))
        if reset or near_end:
            width = (
                (n + 2 if mode == 2 else 105)
                if reset
                else price.viewRange()[0][1] - price.viewRange()[0][0]
            )
            price.setXRange(max(-1, n - width + 1), n + 1, padding=0)
        self.rescale()


def install(main, gateway):
    main.analysis = Analysis(main, gateway)
    main.widgets["AshareAnalysis"] = main.analysis
    main.menuBar().addAction("A 股分析", main.analysis.open_selected)
    button = W.QPushButton("分时 / K 线")
    button.clicked.connect(main.analysis.open_selected)
    main.statusBar().addPermanentWidget(button)
