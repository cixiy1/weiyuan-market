"""Start the local VeighNa desktop with project-specific settings."""

import os
import sys
from locations import ROOT, FROZEN


def build_window(*, check_legacy=False):
    runtime = ROOT / "runtime"
    (runtime / ".vntrader").mkdir(mode=0o700, parents=True, exist_ok=True)
    pref = runtime / ".vntrader" / "vt_setting.json"
    if not pref.exists():
        pref.write_text('{"font.family":"PingFang SC"}')
    os.chdir(runtime)  # vn.py picks its settings folder at import time.
    os.environ["LANGUAGE"] = "zh_CN"

    from vnpy.event import EventEngine
    from vnpy.trader.engine import MainEngine
    from vnpy.trader.ui import MainWindow, create_qapp
    from vnpy_ctastrategy import CtaStrategyApp
    from vnpy_ctabacktester import CtaBacktesterApp
    from vnpy_datamanager import DataManagerApp

    from ashare import SinaGateway, attach_quotes
    from vnpy.trader import datafeed
    from vnpy.trader.setting import SETTINGS

    from market_data import Datafeed, Recorder

    if not SETTINGS["datafeed.name"]:
        datafeed.datafeed = Datafeed()

    app = create_qapp()
    if check_legacy:
        from startup_guard import ready

        if not ready(runtime, "--background" in sys.argv):
            return app, None
    events = EventEngine()
    engine = MainEngine(events)
    try:
        gateway = engine.add_gateway(SinaGateway)
        for plugin in (CtaStrategyApp, CtaBacktesterApp, DataManagerApp):
            engine.add_app(plugin)
        window = MainWindow(engine, events)
        window.recorder = Recorder(gateway)
        gateway.recorder = window.recorder
        attach_quotes(window, gateway)
        from analysis_window import install

        install(window, gateway)
        from broker_access import install_broker, BROKER_CLASS

        install_broker(window, BROKER_CLASS)
        from workbench import install_desk

        install_desk(window, gateway)
        return app, window
    except BaseException:
        engine.close()
        raise


def start():
    import fcntl
    from multiprocessing import freeze_support

    freeze_support()
    runtime = ROOT / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    lock = (runtime / ".desktop.lock").open("a+")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        (runtime / ".show").touch()
        return 0
    app, window = build_window(check_legacy=True)
    if window is None:
        return 0
    from PySide6.QtCore import QTimer

    def check():
        if (runtime / ".show").exists():
            (runtime / ".show").unlink(missing_ok=True)
            window.desk.reveal()

    foreground = QTimer(window)
    foreground.timeout.connect(check)
    foreground.start(750)
    if "--background" not in sys.argv:
        window.showMaximized()
        if "--desk" in sys.argv or FROZEN:
            window.desk.reveal()
    if "--futures" in sys.argv:
        window.desk.page.setCurrentWidget(window.desk.futures)
        window.desk.reveal()
    if "--charts" in sys.argv:
        window.analysis.open_selected()
    if "--self-check" in sys.argv:
        import traceback
        from vnpy_ctastrategy.strategies.double_ma_strategy import DoubleMaStrategy
        from research import report
        from time import monotonic

        try:
            window.analysis.open_selected()
            deadline = monotonic() + 55
            while monotonic() < deadline:
                import time

                app.processEvents()
                time.sleep(0.05)
                if (
                    window.recorder.count >= 4
                    and window.recorder.changed >= 8
                    and window.analysis.bars
                ):
                    break
            if (
                window.recorder.count < 4
                or window.recorder.changed < 8
                or len(window.recorder.audit) < 8
                or window.recorder.faults
            ):
                raise RuntimeError(str(window.recorder.audit))
            if not window.analysis.bars or not window.desk.universe:
                raise RuntimeError("missing data")
            from importlib import import_module

            widgets = []
            for plugin in window.main_engine.get_all_apps():
                ui = import_module(plugin.app_module + ".ui")
                widget = getattr(ui, plugin.widget_name)(
                    window.main_engine, window.event_engine
                )
                widgets.append(widget)
                widget.show()
                app.processEvents()
                assert widget.isVisible()
                widget.hide()
            text, nav, _ = report(["600519", "000001"])
            (ROOT / "result").write_text(
                str(
                    (
                        len(window.desk.universe),
                        window.recorder.count,
                        window.recorder.changed,
                        len(nav),
                        window.windowTitle(),
                    )
                )
            )
        except BaseException:
            (ROOT / "result").write_text(traceback.format_exc())
            return 1
        finally:
            window.main_engine.close()
        return 0
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(start())
