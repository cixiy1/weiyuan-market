"""Offline-only exercise of a gateway with a local test double."""

from pathlib import Path
import os
import tempfile
import time

with tempfile.TemporaryDirectory() as folder:
    original = Path.cwd()
    os.chdir(folder)
    Path(".vntrader").mkdir()
    from vnpy.trader.setting import SETTINGS

    SETTINGS["log.file"] = False
    from vnpy.trader.engine import MainEngine
    from vnpy.trader.constant import Direction, Exchange
    from vnpy.trader.object import AccountData, PositionData
    from vnpy.trader.ui import MainWindow, create_qapp
    from broker_access import install_broker, BaseGateway, EVENT_ACCOUNT, EVENT_POSITION
    from PySide6.QtWidgets import QLineEdit

    class TestGateway(BaseGateway):
        default_name = "OFFLINE_TEST"
        default_setting = {
            "账户": "",
            "密码": "",
            "端口": 3333,
            "模式": ["测试"],
            "启用": True,
        }

        def connect(self, setting):
            assert setting == {
                "账户": "local",
                "密码": "test-only",
                "端口": 3333,
                "模式": "测试",
                "启用": True,
            }
            self.closed = False
            self.queries = 0
            self.write_log("gateway log should not be forwarded")

        def query_account(self):
            self.queries += 1
            self.on_account(
                AccountData(
                    gateway_name=self.gateway_name,
                    accountid="local",
                    balance=5000,
                    frozen=50,
                )
            )

        def query_position(self):
            self.on_position(
                PositionData(
                    gateway_name=self.gateway_name,
                    symbol="600519",
                    exchange=Exchange.SSE,
                    direction=Direction.LONG,
                    volume=100,
                )
            )

        def close(self):
            self.closed = True

        def send_order(self, req):
            raise AssertionError("unexpected order")

        def cancel_order(self, req):
            raise AssertionError("unexpected cancel")

        def subscribe(self, req):
            raise AssertionError("unexpected subscription")

    app = create_qapp()
    engine = MainEngine()
    try:
        window = MainWindow(engine, engine.event_engine)
        install_broker(window, None)
        assert not window.broker.session.connect({})
        assert not window.broker.fields
        install_broker(window, TestGateway)
        dialog = window.broker
        dialog.show()
        app.processEvents()
        assert dialog.fields["密码"][0].echoMode() == QLineEdit.EchoMode.Password
        dialog.fields["账户"][0].setText("local")
        dialog.fields["密码"][0].setText("test-only")
        dialog.login.click()
        gateway = dialog.session.gateway
        assert gateway and not dialog.fields["密码"][0].text()
        assert not dialog.session.latest
        assert not engine.get_all_gateway_names()
        assert not engine.send_order(None, "OFFLINE_TEST")
        engine.cancel_order(None, "OFFLINE_TEST")
        dialog.query.click()
        for _ in range(50):
            time.sleep(0.02)
            app.processEvents()
            if engine.get_all_positions():
                break
        assert gateway.queries == 1
        assert engine.get_all_accounts()[0].available == 4950
        assert engine.get_all_positions()[0].volume == 100
        assert set(dialog.session.latest) == {EVENT_ACCOUNT, EVENT_POSITION}
        assert not list(Path(".vntrader").glob("connect*"))
        assert not any(
            "test-only" in f.read_text() for f in Path(".vntrader").rglob("*.json")
        )
        assert not dialog.session.connect({})
        dialog.session.close()
        assert gateway.closed
        print("PASS – offline only")
    finally:
        if hasattr(window, "broker"):
            window.broker.session.close()
        engine.close()
        os.chdir(original)
