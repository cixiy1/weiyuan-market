"""Deterministic simulation tests. Never modify the desktop ledger."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6 import QtWidgets as W

import futures_market as fm
from agent import call
from agent_bridge import Bridge
from automation import Engine
from universe import CN


def rejected(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError:
        return
    raise AssertionError("unexpected success")


def test_engine(path):
    e = Engine(path)
    c = "RB2705"
    t = datetime.now(CN).replace(microsecond=0)

    def tick(n, v, age=0, s=c):
        now = t + timedelta(seconds=n)
        e.update({s: {"last": v, "stamp": now - timedelta(seconds=age)}}, now)

    e.configure(c, {"price": 100, "stop": 2, "take": 5})
    tick(0, 101)
    assert not e.book["positions"]
    e.arm(True)
    tick(1, 101, 16)
    tick(2, 101, -2)
    e.update({})
    assert not e.book["positions"]
    tick(3, 99)
    tick(4, 100)
    tick(4, 100)
    assert len(e.book["trades"]) == 1
    tick(5, 106)
    tick(6, 106)
    assert e.book["cash"] == 1_000_054 and e.book["rules"][c]["phase"] == "已完成"
    e.configure(c, {"mode": 3, "fast": 1, "slow": 2, "side": "空"})
    for n, v in enumerate((100, 110, 100), 7):
        tick(n, v)
    assert e.book["positions"][c]["qty"] == -1
    tick(10, 103)
    assert not e.book["positions"]
    o = "M2705P3000"
    rejected(e.configure, o, {"side": "空", "price": 89})
    e.configure(o, {"mode": 1, "price": 89})
    tick(11, 88, s=o)
    assert e.book["positions"][o]["rate"] == 100
    assert fm.account(e.book, e.quotes)[2] == 880
    e.arm(False)
    tick(12, 60, s=o)
    assert o in e.book["positions"]
    e = Engine(path)
    assert not e.running and not e.agent_write
    e.arm(True)
    tick(13, 60, s=o)
    assert not e.book["positions"]
    e.configure(c, {"price": 100}, {"lots": 1, "daily": 1})
    tick(14, 101)
    assert not e.book["positions"] and "次数" in e.status[c]
    rejected(e.configure, c, {"mode": 2, "fast": 10, "slow": 10})
    rejected(e.configure, c, {"price": float("nan")})
    e.remove_rule(c)
    assert len(e.book["trades"]) == 6
    e.configure(
        c, {"price": 100, "cycles": 2, "cooldown": 15}, {"lots": 2, "daily": 20}
    )
    tick(15, 100)
    tick(16, 105)
    tick(20, 100)
    assert not e.book["positions"]
    tick(31, 100)
    tick(32, 98)
    assert e.book["rules"][c]["phase"] == "已完成" and not e.book["positions"]
    print("strategy PASS")


def test_agent(path):
    app = W.QApplication.instance() or W.QApplication([])
    e = Engine(path)
    c = "M2705"

    class Host(W.QWidget):
        def render(self):
            pass

    panel = Host()
    bridge = Bridge(panel, e)
    sock = path.with_name("agent.sock")
    with ThreadPoolExecutor(1) as pool:

        def request(**args):
            job = pool.submit(call, args, sock)
            while not job.done():
                app.processEvents()
                time.sleep(0.005)
            return job.result()

        assert request(op="snapshot")["data"]["mode"] == "paper"
        args = {"op": "order", "id": "unique", "code": c, "action": "开多", "qty": 1}
        assert not request(**args)["ok"]
        e.arm(True)
        e.agent_write = True
        assert not request(**args)["ok"]
        e.update({c: {"last": 3000, "stamp": datetime.now(CN)}})
        assert not request(**dict(args, qty=11))["ok"]
        assert request(**args)["ok"]
        assert request(**args)["ok"]
        assert len(e.book["trades"]) == 1
        assert request(op="configure", code="RB2705", params={"price": 3200})["ok"]
        assert request(op="remove", code="RB2705")["ok"]
        assert request(op="pause")["ok"]
        assert not e.running and not e.agent_write
        assert not request(**args)["ok"]
        assert json.loads(path.read_text())["positions"][c]["qty"] == 1
    bridge.close()
    print("local Agent PASS")


if __name__ == "__main__":
    with TemporaryDirectory(dir="/tmp") as tmp:
        test_engine(Path(tmp) / "rules.json")
        test_agent(Path(tmp) / "agent.json")
