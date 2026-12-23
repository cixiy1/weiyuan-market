"""Opt-in account/position interface for a vetted vn.py broker gateway."""

from copy import copy
from datetime import datetime
from PySide6 import QtWidgets as W, QtCore
from vnpy.event import EventEngine, Event
from vnpy.trader.event import EVENT_ACCOUNT, EVENT_POSITION
from vnpy.trader.gateway import BaseGateway
from vnpy.trader.object import AccountData, PositionData

# Set to the chosen, installed gateway class only after validating its SDK.
BROKER_CLASS: type[BaseGateway] | None = None


class ReadOnlySession:
    """Keep broker methods and quote events out of the strategy engine."""

    def __init__(self, main, cls):
        self.main = main
        self.cls = cls
        self.gateway = None
        self.bus = None
        self.latest = {}
        self.attempted = False

    def receive(self, event):
        data = event.data
        expected = {EVENT_ACCOUNT: AccountData, EVENT_POSITION: PositionData}
        gateway = self.gateway
        if gateway is None or not isinstance(data, expected[event.type]):
            return
        if data.gateway_name != gateway.gateway_name:
            return
        self.latest[event.type] = datetime.now().strftime("%H:%M:%S")
        self.main.event_engine.put(Event(event.type, copy(data)))

    def connect(self, settings):
        if self.cls is None or self.attempted:
            return False
        self.attempted = True
        self.bus = EventEngine()
        self.bus.register(EVENT_ACCOUNT, self.receive)
        self.bus.register(EVENT_POSITION, self.receive)
        self.bus.start()
        try:
            self.gateway = self.cls(self.bus, self.cls.default_name)
            self.gateway.connect(settings)
        except Exception:
            self.close()
            return False
        return True

    def refresh(self):
        if self.gateway is None:
            return False
        try:
            self.gateway.query_account()
            self.gateway.query_position()
        except Exception:
            return False
        return True

    def close(self):
        gateway, self.gateway = self.gateway, None
        if self.bus:
            self.bus.stop()
            self.bus = None
        if gateway:
            try:
                gateway.close()
            except Exception:
                self.main.write_log("券商接口关闭异常，请检查官方客户端")


class BrokerDialog(W.QDialog):
    def __init__(self, main, cls):
        super().__init__(main)
        self.setWindowTitle("券商账户 · 只读查询")
        self.setMinimumWidth(430)
        self.session = ReadOnlySession(main.main_engine, cls)
        self.fields = {}
        form = W.QFormLayout(self)
        self.info = W.QLabel()
        self.info.setWordWrap(True)
        form.addRow(self.info)
        if cls is None:
            self.info.setText("尚未配置券商。当前只有新浪行情，没有券商账户连接。")
            form.addRow(W.QLabel("接入前需确认券商、官方接口及运行环境。"))
            return
        self.info.setText(f"{cls.default_name} · 未连接。表单不写入本地连接配置。")
        for name, default in cls.default_setting.items():
            if isinstance(default, list):
                field = W.QComboBox()
                field.addItems([str(x) for x in default])
            elif isinstance(default, bool):
                field = W.QCheckBox()
                field.setChecked(default)
            else:
                field = W.QLineEdit(str(default))
                if any(
                    word in name.lower()
                    for word in (
                        "密码",
                        "口令",
                        "密钥",
                        "验证码",
                        "授权",
                        "pass",
                        "token",
                        "secret",
                        "key",
                        "auth",
                    )
                ):
                    field.setEchoMode(W.QLineEdit.EchoMode.Password)
            self.fields[name] = (field, default)
            form.addRow(name, field)
        self.login = W.QPushButton("连接并等待账户回报")
        self.login.clicked.connect(self.connect_account)
        self.query = W.QPushButton("查询资金及持仓")
        self.query.setEnabled(False)
        self.query.clicked.connect(self.refresh)
        form.addRow(self.login, self.query)
        self.report = W.QLabel()
        form.addRow(self.report)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.status)
        self.timer.start(500)

    def connect_account(self):
        settings = {}
        for name, (field, default) in self.fields.items():
            if isinstance(default, list):
                if field.currentIndex() < 0:
                    self.info.setText(f"未选择 {name}")
                    return
                settings[name] = default[field.currentIndex()]
            elif isinstance(default, bool):
                settings[name] = field.isChecked()
            else:
                try:
                    settings[name] = type(default)(field.text())
                except (TypeError, ValueError):
                    self.info.setText(f"请检查 {name} 的格式")
                    return
        self.login.setEnabled(False)
        for field, _ in self.fields.values():
            if isinstance(field, W.QLineEdit):
                field.clear()
            field.setEnabled(False)
        if self.session.connect(settings):
            self.info.setText(
                "已发起请求。请根据下方实际回报时间确认，资金和持仓显示在主窗口。"
            )
            self.query.setEnabled(True)
        else:
            self.info.setText("连接未建立，请检查官方客户端和接口配置后重启。")

    def refresh(self):
        self.info.setText(
            "已请求查询，请核对回报时间。"
            if self.session.refresh()
            else "未能发起查询，请检查券商客户端。"
        )

    def status(self):
        times = self.session.latest
        self.report.setText(
            f"资金回报 {times.get(EVENT_ACCOUNT, '未收到')}   |   持仓回报 {times.get(EVENT_POSITION, '未收到')}"
        )


def install_broker(main, cls=None):
    main.broker = BrokerDialog(main, cls)
    main.menuBar().addAction("券商账户", main.broker.show)
    main.widgets["BrokerAccount"] = main.broker
    W.QApplication.instance().aboutToQuit.connect(main.broker.session.close)
