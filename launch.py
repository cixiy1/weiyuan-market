"""Derivatives desktop with vn.py event timer and a local paper engine."""

import fcntl
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6 import QtCore as C
from PySide6 import QtGui as G
from PySide6 import QtWidgets as W
from vnpy.event import EVENT_TIMER, Event, EventEngine

from agent_bridge import Bridge
from futures_panel import FuturesPanel
from universe import HOME
from workbench import STYLE


class Desktop(C.QObject):
    pulse = C.Signal()

    def __init__(self, app):
        super().__init__()
        self.pool = ThreadPoolExecutor(3)
        self.panel = FuturesPanel(self)
        self.panel.setStyleSheet(STYLE)
        self.events = EventEngine()
        self.events.register(EVENT_TIMER, lambda _: self.pulse.emit())
        self.pulse.connect(self.tick, C.Qt.ConnectionType.QueuedConnection)
        self.events.register("market.ready", lambda _: self.pulse.emit())
        self.events.start()
        try:
            self.bridge = Bridge(self.panel, self.panel.engine)
            self.panel.agent_available = True
            self.panel.agent.setToolTip(
                str(self.panel.engine.path.with_name("agent.sock"))
                + " · 本机同用户进程可读，勾选允许写入模拟账户"
            )
        except OSError as ex:
            self.panel.agent.setToolTip(str(ex))
            self.panel.error(ex)
        self.tray = W.QSystemTrayIcon(app.windowIcon(), self)
        self.menu = W.QMenu()
        self.menu.addAction("显示未元行情", self.reveal)
        self.menu.addAction("暂停自动化", self.pause)
        self.menu.addAction("退出", app.quit)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(
            lambda reason: (
                self.reveal()
                if reason == W.QSystemTrayIcon.ActivationReason.Trigger
                else None
            )
        )
        self.tray.setToolTip("未元行情 · 仅模拟")
        self.tray.show()
        app.aboutToQuit.connect(self.stop)
        self.panel.refresh()

    def notify(self, job):
        self.events.put(Event("market.ready"))

    def tick(self):
        request = HOME.parent / ".show"
        if request.exists():
            request.unlink(missing_ok=True)
            self.reveal()
        self.panel.poll()

    def pause(self):
        self.panel.engine.arm(False)
        self.panel.render()

    def reveal(self):
        self.panel.showNormal()
        self.panel.raise_()
        self.panel.activateWindow()

    def stop(self):
        self.pause()
        self.panel.broker.stop()
        if hasattr(self, "bridge"):
            self.bridge.close()
        self.events.stop()
        self.pool.shutdown(wait=False, cancel_futures=True)


def start():
    lock = (HOME.parent / ".desktop.lock").open("a+")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        (HOME.parent / ".show").touch()
        return 0
    app = W.QApplication(sys.argv)
    app.setApplicationName("未元行情")
    app.setStyle("Fusion")
    app.setWindowIcon(
        G.QIcon(
            str(Path(__file__).resolve().parent / "vnpy/vnpy/trader/ui/ico/vnpy.ico")
        )
    )
    desk = Desktop(app)
    if "--background" not in sys.argv:
        desk.reveal()
    return app.exec()


if __name__ == "__main__":
    if "--ctp-worker" in sys.argv:
        from ctp_worker import run

        run()
    else:
        raise SystemExit(start())
