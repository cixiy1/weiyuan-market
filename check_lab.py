from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from automation import Engine
from signals_lib import signal
from universe import CN

with TemporaryDirectory() as tmp:
    e = Engine(Path(tmp) / "test.json")
    c = "RB2705"
    rows = [
        (f"2026-01-0{i + 1}", o, 120, 80, v)
        for i, (o, v) in enumerate([(90, 100), (105, 115), (110, 108)])
    ]
    e.bars[c, 0] = rows
    a = e.api({"op": "backtest", "code": c, "params": {"price": 100}, "optimize": True})
    assert [t[4] for t in a["trades"]] == [105, 110]
    assert a["curve"][-1][1] == 1000044 and len(a["comparison"]) == 9
    assert not e.book["trades"]
    for mode in (4, 5, 6, 7):
        assert signal([1, 1, 1, 2 if mode % 2 == 0 else 0.5], {"mode": mode, "slow": 3})
    e.arm(True)
    e.agent_write = True
    e.update({c: {"last": 100, "stamp": datetime.now(CN)}})

    def target(n):
        return e.api({"op": "target", "code": c, "target": n, "id": str(n)})

    target(3)
    assert target(3)["changed"] is False
    target(1)
    e.book["limits"]["loss"] = 1
    target(0)
    try:
        target(-1)
    except ValueError as ex:
        assert "亏损" in str(ex)
    else:
        raise AssertionError
    print("lab, target, risk PASS")

    # A previous no-op must not close a later position, even after restarting.
    e.book["limits"]["loss"] = 0
    noop = {"op": "target", "code": c, "id": "flat", "target": 0}
    assert not e.api(noop)["changed"]
    e.api({**noop, "id": "reopen", "target": 1})
    e = Engine(e.path)
    e.arm(True)
    e.agent_write = True
    e.update({c: {"last": 100, "stamp": datetime.now(CN)}})
    assert e.api(noop)["duplicate"] and e.book["positions"][c]["qty"] == 1
    try:
        e.api({**noop, "target": 2})
    except ValueError:
        pass
    else:
        raise AssertionError("conflicting request id")
    bars = [
        (f"2026-01-{i // 24 + 1:02d} {i % 24:02d}:00:00", 100, 115, 90, 100 + i % 8)
        for i in range(50)
    ]
    e.bars[c, 0] = bars
    req = {"op": "backtest", "code": c, "params": {"price": 90}, "optimize": True}
    first = e.api(req)
    assert first["validation"]["train_count"] == 35
    bars[-1] = (bars[-1][0], 100, 125, 90, 125)
    assert e.api(req)["comparison"] == first["comparison"]
    print("request replay and holdout PASS")
