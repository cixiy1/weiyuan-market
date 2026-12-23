"""Exercise matching on synthetic quotes; no online calls and no changes to balances."""

from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timedelta
from types import SimpleNamespace
import os

root = Path(__file__).resolve().parent
with TemporaryDirectory() as tmp:
    os.chdir(tmp)
    Path(".vntrader").mkdir()
    from research import empty, submit, settle, holding, CN
    from operations import alerts

    now = datetime(2026, 12, 21, 10, tzinfo=CN)
    code = "000001"
    t = SimpleNamespace(
        name="测试",
        datetime=now + timedelta(seconds=1),
        volume=1000,
        pre_close=10,
        last_price=10,
        ask_price_1=10,
        ask_volume_1=100,
        bid_price_1=9.99,
        bid_volume_1=100,
    )
    quotes = {code: t}
    s = empty()
    for _ in range(2):
        submit(s, code, "买", 100, 10, now)
    settle(s, quotes, now)
    assert not s["fills"]
    settle(s, quotes, t.datetime)
    settle(s, quotes, t.datetime)
    assert len(s["fills"]) == 1 and s["cash"] == 998995 and holding(s, code) == 100
    try:
        submit(s, code, "卖", 100, 9.99, t.datetime)
    except ValueError:
        pass
    else:
        raise AssertionError("T+1")
    s["alerts"].append(dict(code=code, price=10, op="≥", tag="买入观察"))
    assert alerts(s, quotes, t.datetime) and not alerts(s, quotes, t.datetime)
    t.last_price = 8.9
    assert alerts(s, quotes, t.datetime)
    now += timedelta(days=1)
    submit(s, code, "卖", 100, 9.99, now)
    t.datetime = now + timedelta(seconds=1)
    settle(s, quotes, t.datetime)
    assert (
        not holding(s, code)
        and s["cash"] == 999988.5
        and s["orders"][1]["state"] == "已过期"
    )
    for field, val in [
        ("ask_price_1", 11),
        ("volume", 0),
        ("ask_volume_1", 99),
        ("name", "ST测试"),
    ]:
        q = SimpleNamespace(**vars(t))
        setattr(q, field, val)
        s = empty()
        submit(s, code, "买", 100, 11, now)
        settle(s, {code: q}, t.datetime)
        assert not s["fills"]
    s = empty()
    s["cap"] = 0.0001
    submit(s, code, "买", 100, 10, now)
    settle(s, quotes, t.datetime)
    assert not s["fills"] and "超仓" in s["orders"][0]["state"]
    os.chdir(root)
print("PASS")
