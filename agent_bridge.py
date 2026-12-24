"""Local user-only socket. All state mutations run on the Qt event thread."""

import json

from PySide6.QtCore import QTimer
from PySide6.QtNetwork import QLocalServer


class Bridge(QLocalServer):
    def __init__(self, parent, engine):
        super().__init__(parent)
        self.engine = engine
        self.panel = parent
        self.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        path = engine.path.with_name("agent.sock")
        self.removeServer(str(path))
        self.newConnection.connect(self.accept_client)
        if not self.listen(str(path)):
            raise OSError(self.errorString())
        path.chmod(0o600)

    def accept_client(self):
        while self.hasPendingConnections():
            s = self.nextPendingConnection()
            s.setReadBufferSize(16385)
            s.disconnected.connect(s.deleteLater)
            timeout = QTimer(s)
            timeout.setSingleShot(True)
            timeout.timeout.connect(lambda sock=s: sock.abort())
            timeout.start(3000)
            s.readyRead.connect(lambda sock=s: self.read(sock))
            self.read(s)

    def read(self, s):
        if s.property("finished"):
            return
        if not s.canReadLine() and s.bytesAvailable() < 16385:
            return
        s.setProperty("finished", True)
        try:
            if s.bytesAvailable() > 16384:
                raise ValueError("请求过长")
            req = json.loads(bytes(s.readLine()))
            result = self.engine.api(req)
            response = {"ok": True, "data": result}
            if req["op"] not in ("snapshot","catalog","backtest"):
                self.panel.render()
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            OSError,
            OverflowError,
            RecursionError,
        ) as e:
            response = {"ok": False, "error": str(e)[:180]}
        s.write(
            json.dumps(
                response, default=str, ensure_ascii=True, allow_nan=False
            ).encode()
            + b"\n"
        )
        s.disconnectFromServer()
