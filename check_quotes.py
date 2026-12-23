"""Read-only integration check for the A-share desktop."""
from launch import build_window


def check():
    app, window = build_window()
    engine = window.main_engine
    from vnpy.trader.ui.widget import TickMonitor
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QPushButton
    from ashare import market
    gateway = engine.get_gateway("SINA")
    monitor = window.findChild(TickMonitor)
    panel = window.trading_widget

    def wait_for(check, seconds=16):
        for _ in range(10*seconds):
            QTest.qWait(100)
            if check():
                return
        raise AssertionError(gateway.status)

    try:
        window.showMaximized()
        wait_for(lambda: monitor.rowCount() == len(gateway.codes))
        print("Quotes", gateway.status)
        for code in gateway.codes:
            vt = code + "." + market(code).value
            tick = engine.get_tick(vt)
            panel.symbol_line.setText(code)
            panel.symbol_line.returnPressed.emit()
            wait_for(lambda: panel.name_line.text() == tick.name and panel.lp_label.text() == f"{tick.last_price:.2f}")
            assert panel.bp1_label.text() == f"{tick.bid_price_1:.2f}"
            assert panel.ap1_label.text() == f"{tick.ask_price_1:.2f}"
            print(vt, tick.name, tick.datetime, panel.lp_label.text(), panel.bp5_label.text(), panel.ap5_label.text())
        QTest.qWait(1100)
        status = gateway.status
        next(b for b in window.findChildren(QPushButton) if b.text()=="刷新行情").click()
        wait_for(lambda: status != gateway.status)
        print(gateway.status, "unchanged snapshot retained:", tick is engine.get_tick(vt))
        assert monitor.rowCount() == len(gateway.codes)
        assert engine.get_tick(vt).datetime >= tick.datetime
        assert not any(w.isVisible() and w.windowTitle() == "触发异常" for w in app.topLevelWidgets())
        print("PASS")
    finally:
        window.hide()
        engine.close()


if __name__ == "__main__":
    check()
