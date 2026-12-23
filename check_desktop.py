"""Smoke test on a fresh installation. Do not connect to any trading services."""
import sys
from importlib import import_module
from pathlib import Path
from launch import build_window


def check():
    app, window = build_window()
    engine = window.main_engine
    widgets = []
    try:
        import vnpy
        from vnpy.trader.database import get_database
        from vnpy.trader.utility import TEMP_DIR
        from PySide6.QtTest import QTest
        sys.excepthook = sys.__excepthook__
        print(vnpy.__file__, app.platformName(), window.windowTitle())
        assert TEMP_DIR == Path(__file__).resolve().parent / "runtime" / ".vntrader"
        db = get_database()
        print(type(db), len(db.get_bar_overview()))
        window.showMaximized()
        QTest.qWait(350)
        assert window.isVisible()
        for plugin in engine.get_all_apps():
            ui = import_module(plugin.app_module + ".ui")
            widget = getattr(ui, plugin.widget_name)(engine, window.event_engine)
            widgets.append(widget)
            widget.show()
            QTest.qWait(350)
            assert widget.isVisible()
            print(plugin.display_name, widget.windowTitle())
        assert len(widgets) == 3
        assert not any(w.isVisible() and w.windowTitle() == "触发异常" for w in app.topLevelWidgets())
        print("PASS")
    finally:
        for widget in widgets:
            widget.hide()
        window.hide()
        engine.close()


if __name__ == "__main__":
    check()
