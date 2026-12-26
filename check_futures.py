"""Offline accounting and optional live desktop check, always using a temporary book."""

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import futures_market as f

now = datetime.now(f.CN)
code = "RB2705"


def deal(book, action, price, n=1, delay=0, sym=code):
    return f.trade(
        book,
        {sym: {"last": price, "stamp": now - timedelta(seconds=delay)}},
        sym,
        action,
        n,
        10,
        15,
        3,
        now=now,
    )


def reject(*args, **kwargs):
    try:
        deal(*args, **kwargs)
    except ValueError:
        return
    raise AssertionError(args)


book = f.initial()
reject(book, "开多", 3000, delay=61)
reject(book, "开多", 3000, sym="RB0")
reject(book, "开空", 3000, 999)
for direction, sign in (("多", 1), ("空", -1)):
    b = deal(book, "开" + direction, 3000)
    b = deal(b, "开" + direction, 3100)
    assert b["positions"][code]["avg"] == 3050
    assert f.account(b, {code: {"last": 3100}})[1:] == (999994 + sign * 1000, 9300)
    reject(b, "平" + direction, 3100, 3)
    reject(b, "开" + ("空" if sign == 1 else "多"), 3100)
    b = deal(b, "平" + direction, 3090)
    b = deal(b, "平" + direction, 3110)
    assert not b["positions"] and b["cash"] == 999988 + sign * 1000
assert not book["trades"]
print("account PASS")
if "--offline" in sys.argv:

    def snapshots(codes):
        return {
            c: {
                "name": c,
                "stamp": now,
                "last": 3000.0,
                "bid": 2999.0,
                "ask": 3001.0,
                "volume": 100,
                "oi": 200,
                "pct": 0.0,
            }
            for c in codes
        }

    def history(code, minutes):
        return [
            (
                (now - timedelta(minutes=(120 - i) * (minutes or 1440))).isoformat(),
                3000,
                3015,
                2990,
                3000 + i % 10,
            )
            for i in range(120)
        ]

    f.fetch = snapshots
    f.history = history
if "--live" in sys.argv or "--offline" in sys.argv:
    from PySide6.QtWidgets import QApplication

    from futures_panel import FuturesPanel

    app = QApplication([])
    sys.excepthook = sys.__excepthook__
    with TemporaryDirectory() as tmp, ThreadPoolExecutor(3) as pool:
        path = Path(tmp) / "data" / "book.json"
        path.parent.mkdir()
        w = FuturesPanel(SimpleNamespace(pool=pool), path)
        w.resize(1250, 790)
        w.show()

        def wait(pred):
            deadline = time.monotonic() + 30
            while not pred():
                w.poll()
                app.processEvents()
                time.sleep(0.04)
                assert time.monotonic() < deadline, (w.status.text(), w.caption.text())

        wait(lambda: len(w.quotes) == 16 and w.chart.listDataItems())
        print(w.status.text(), w.caption.text(), w.quotes["IF0"])
        w.choose("RB0")
        assert not w.buttons[0].isEnabled()
        w.choose("IO2701P3900")
        assert w.rate.value() == 100 and w.buttons[1].isHidden()
        w.editor()
        w.dialog.mode.setCurrentIndex(2)
        w.dialog.apply()
        assert w.book["rules"]["IO2701P3900"]["mode"] == 2
        w.editor()
        w.dialog.apply(True)
        assert not w.book["rules"]
        w.choose(code)
        w.period.setCurrentIndex(1)
        wait(lambda: w.chart.listDataItems())
        print(w.caption.text())
        w.editor()
        w.dialog.mode.setCurrentIndex(4)
        w.dialog.test()
        assert len(w.dialog.lab.curve) > 10
        w.dialog.lab.toggle()
        w.dialog.lab.step()
        w.dialog.close()
        w.risk()
        w.risk_window.reject()
        w.practice.setChecked(True)
        for i in (0, 2, 1, 3):
            w.buttons[i].click()
        assert len(json.loads(path.read_text())["trades"]) == 4, w.message.text()
        assert not w.book["positions"]
        w.entry.setText("au2702")
        w.add()
        assert w.code == "AU2702"
        w.remove()
        assert "AU2702" not in w.book["watch"]
        w.close()
        print("desktop PASS")
