"""Modeless strategy editor for a single symbol."""

from PySide6 import QtWidgets as W

import futures_market as fm
from lab import Lab
from signals_lib import CATALOG
from workbench import button, combo, label, row, spin, style


class StrategyWindow(W.QDialog):
    def __init__(self, panel, code):
        super().__init__(panel)
        self.panel = panel
        self.code = code
        self.setWindowTitle("自动化策略 · " + code)
        self.setMinimumWidth(475)
        e = panel.engine
        r = e.book["rules"].get(code, {})
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(11)
        row(layout, label(code, "brand"), None, label("模拟交易  /  信号与风控"))
        self.mode = combo([k + " · " + n for k, n, _ in CATALOG])
        self.mode.setCurrentIndex(r.get("mode", 0))
        self.side = combo(["多"] if fm.option(code) else ["多", "空"])
        self.side.setCurrentText(r.get("side", "多"))
        row(layout, "触发条件", self.mode, None, "方向", self.side)
        self.params = {}

        def field(key, value, cap=999, dec=0):
            w = spin(r.get(key, value), cap, dec)
            self.params[key] = w
            return w

        row(
            layout,
            "触发价",
            field("price", e.quotes.get(code, {}).get("last", 0), 1e8, 4),
            None,
            "快线",
            field("fast", 3, 99),
            "慢线",
            field("slow", 10, 100),
        )
        self.mode.currentIndexChanged.connect(self.update_fields)
        self.update_fields()
        layout.addWidget(
            label("监测按快照采样，回测按 K 线采样。通道与布林带用慢线窗口。")
        )
        row(
            layout,
            "开仓手数",
            field("qty", 1),
            None,
            "乘数",
            field("size", fm.multiplier(code), 100000),
        )
        row(
            layout,
            "止损 %",
            field("stop", 2, 100, 2),
            None,
            "止盈 %",
            field("take", 4, 100, 2),
        )
        row(
            layout,
            "资金占用 %",
            field("rate", 100 if fm.option(code) else 15, 100, 2),
            None,
            "元 / 手",
            field("fee", 3, 100000, 2),
        )
        row(
            layout,
            "最多轮次",
            field("cycles", 1, 99),
            None,
            "平仓后冷却秒数",
            field("cooldown", 60, 86400),
        )
        self.params["rate"].setEnabled(not fm.option(code))
        self.period = 0 if fm.option(code) else panel.period.currentIndex()
        self.note = label("保存后待入场。自动化运行中，下一次新行情即可触发。")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        submit = button("保存策略", self.apply)
        style(submit, "primary")
        row(
            layout,
            button("回测与参数比较", self.test),
            button("删除策略", lambda: self.apply(True)),
            None,
            button("取消", self.reject),
            submit,
        )

    def update_fields(self):
        for k in ("price", "fast", "slow"):
            self.params[k].setEnabled((k == "price") == (self.mode.currentIndex() < 2))

        self.params["fast"].setEnabled(self.mode.currentIndex() in (2, 3))

    def test(self):
        try:
            params = {k: w.value() for k, w in self.params.items()}
            params.update(mode=self.mode.currentIndex(), side=self.side.currentText())
            data = self.panel.engine.api(
                {
                    "op": "backtest",
                    "code": self.code,
                    "minutes": (0, 5, 15, 60)[self.period],
                    "params": params,
                    "optimize": True,
                }
            )
            self.lab = Lab(
                self,
                data,
                "本次快照"
                if fm.option(self.code)
                else self.panel.period.itemText(self.period),
            )
            self.lab.show()
        except ValueError as ex:
            self.note.setText(str(ex))

    def apply(self, remove=False):
        e = self.panel.engine
        try:
            if remove:
                e.remove_rule(self.code)
            else:
                params = {k: w.value() for k, w in self.params.items()}
                params.update(
                    mode=self.mode.currentIndex(), side=self.side.currentText()
                )
                e.configure(
                    self.code,
                    params,
                )
        except (ValueError, OSError, KeyError) as ex:
            self.note.setText(
                str(ex) if not isinstance(ex, KeyError) else "暂无可删除策略"
            )
            return
        self.panel.render()
        self.panel.tabs.setCurrentIndex(0)
        self.accept()
