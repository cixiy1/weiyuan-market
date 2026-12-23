"""Compatibility guard for pre-lock desktop versions on macOS."""

from pathlib import Path
import os
import subprocess
import sys


def legacy_recorders(runtime: Path) -> set[int]:
    database = runtime / ".vntrader" / "database.db"
    if sys.platform != "darwin" or not database.is_file():
        return set()
    output = subprocess.run(
        ["/usr/sbin/lsof", "-nP", "-t", str(database)],
        capture_output=True,
        text=True,
        timeout=6,
    )
    if output.returncode not in (0, 1) or (output.returncode and output.stderr.strip()):
        raise RuntimeError("无法检查行情数据库的使用状态")
    result = set()
    for item in set(output.stdout.split()):
        if not item.isdigit() or int(item) == os.getpid():
            continue
        cmd = subprocess.run(
            ["/bin/ps", "-p", item, "-ww", "-o", "command="],
            capture_output=True,
            text=True,
            timeout=4,
        ).stdout.strip()
        if cmd.startswith("./.venv/bin/python -E -s launch.py") or (
            "python" in cmd and str(runtime.parent / "launch.py") in cmd
        ):
            result.add(int(item))
    return result


def ready(runtime: Path, background: bool = False) -> bool:
    """Wait in a cancellable dialog without touching an existing user's session."""
    try:
        busy = legacy_recorders(runtime)
    except (OSError, subprocess.SubprocessError, RuntimeError):
        busy = None
    if busy == set():
        return True
    if background:
        return False
    from PySide6 import QtCore, QtWidgets

    assert QtWidgets.QApplication.instance() is not None
    prompt = QtWidgets.QMessageBox()
    prompt.setWindowTitle("未元行情")
    prompt.setText("正在等待旧版行情程序退出")
    prompt.setInformativeText(
        "请在旧版 VeighNa 的主窗口中正常退出。退出后新版会自动启动，取消只会关闭此提示。"
    )
    prompt.setStandardButtons(QtWidgets.QMessageBox.StandardButton.Cancel)
    timer = QtCore.QTimer(prompt)

    def verify():
        try:
            if not legacy_recorders(runtime):
                prompt.accept()
        except (OSError, subprocess.SubprocessError, RuntimeError):
            prompt.setText("无法确认数据库使用状态，稍后自动重试")

    timer.timeout.connect(verify)
    timer.start(2000)
    accepted = prompt.exec() == QtWidgets.QDialog.DialogCode.Accepted
    timer.stop()
    return accepted
