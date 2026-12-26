import pyqtgraph as pg
from PySide6 import QtCore as C
from PySide6 import QtWidgets as W

from workbench import button, fill, label, row, table


class Lab(W.QDialog):
    def __init__(self, parent, data, period):
        super().__init__(parent)
        self.setWindowTitle("历史回放 · " + parent.code + " · " + period)
        self.resize(850, 585)
        layout = W.QVBoxLayout(self)
        row(
            layout,
            label(
                f"原参数全区间   收益 {data['return_pct']:+.4f}%    最大回撤 {data['drawdown_pct']:.4f}%    成交 {len(data['trades'])} 笔",
                "money",
            ),
            None,
            "期末持仓" if data["open"] else "期末空仓",
        )
        self.chart = pg.PlotWidget(background="#131e29")
        self.chart.showGrid(y=True, alpha=0.2)
        layout.addWidget(self.chart, 2)
        self.line = self.chart.plot(pen=pg.mkPen("#66dfc4", width=2))
        self.curve = data["curve"]
        self.chart.getAxis("bottom").setTicks(
            [
                [
                    (i, v[0][5:])
                    for i, v in enumerate(self.curve)
                    if i % max(1, len(self.curve) // 5) == 0
                ]
            ]
        )
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.step)
        self.cursor = W.QSlider(C.Qt.Orientation.Horizontal)
        self.cursor.setRange(1, len(self.curve))
        self.cursor.valueChanged.connect(self.draw)
        self.info = label("")
        self.play = button("回放", self.toggle)
        row(layout, self.play, self.cursor, self.info)
        self.cursor.setValue(len(self.curve))
        tabs = W.QTabWidget()
        grid = table()
        fill(
            grid,
            ["止损 %", "止盈 %", "收益 %", "最大回撤 %", "成交笔数"],
            data["comparison"],
        )
        v = data["validation"]
        tabs.addTab(grid, "参数比较 · 训练段" if v else "参数比较 · 样本内")
        if v:
            layout.addWidget(
                label(
                    f"样本外验证  ·  前 {v['train_count']} 根选参，后 {v['test_count']} 根独立测试    止损 {v['stop']:g}%   止盈 {v['take']:g}%    收益 {v['return_pct']:+.4f}%    最大回撤 {v['drawdown_pct']:.4f}%    {v['fills']} 笔成交",
                    "title",
                )
            )
        else:
            layout.addWidget(label("样本不足，未做独立验证。参数比较仅供样本内参考。"))
        trades = table()
        fill(
            trades,
            ["成交时间", "动作", "手数", "成交价", "费用", "毛平仓盈亏"],
            [[t[0], *t[2:7]] for t in data["trades"]],
        )
        trades.horizontalHeader().setSectionResizeMode(
            0, W.QHeaderView.ResizeMode.ResizeToContents
        )
        tabs.addTab(trades, "模拟成交")
        layout.addWidget(tabs, 2)
        layout.addWidget(
            label(
                "独立 100 万模拟资金 · 收盘判断，次根开盘成交 · 期末按收盘估值 · 参数比较不会修改运行策略"
            )
        )

    def draw(self, n):
        self.line.setData([v[1] for v in self.curve[:n]])
        d, v, c = self.curve[n - 1]
        self.info.setText(f"{d}  收 {c:g}   权益 {v:,.2f}")

    def toggle(self):
        if self.timer.isActive():
            self.timer.stop()
            self.play.setText("回放")
        else:
            if self.cursor.value() == len(self.curve):
                self.cursor.setValue(1)
            self.timer.start(100)
            self.play.setText("暂停")

    def step(self):
        self.cursor.setValue(self.cursor.value() + 1)
        if self.cursor.value() == len(self.curve):
            self.toggle()
