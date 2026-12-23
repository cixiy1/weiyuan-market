"""Exercise both wait and cancel using a temporary legacy desktop double."""

import sys
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from PySide6 import QtWidgets, QtCore
from startup_guard import ready, legacy_recorders

app = QtWidgets.QApplication([])
with TemporaryDirectory() as d:
    root = Path(d)
    runtime = root / "runtime"
    (runtime / ".vntrader").mkdir(parents=True)
    assert ready(runtime)
    (root / "launch.py").write_text("""
from pathlib import Path
import time
db = (Path(__file__).parent/'runtime/.vntrader/database.db').open('a+')
print('started',flush=True)
time.sleep(12)
""")
    with subprocess.Popen(
        [sys.executable, str(root / "launch.py")], stdout=subprocess.PIPE, text=True
    ) as old:
        try:
            assert old.stdout.readline().strip() == "started"
            assert legacy_recorders(runtime) == {old.pid}
            assert not ready(runtime, True)
            QtCore.QTimer.singleShot(100, lambda: app.activeModalWidget().reject())
            assert not ready(runtime) and old.poll() is None
            QtCore.QTimer.singleShot(100, old.terminate)
            QtCore.QTimer.singleShot(
                6000,
                lambda: app.activeModalWidget() and app.activeModalWidget().reject(),
            )
            assert ready(runtime)
            assert old.poll() is not None
            assert not legacy_recorders(runtime)
        finally:
            if old.poll() is None:
                old.terminate()
print("PASS")
