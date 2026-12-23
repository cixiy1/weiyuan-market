"""Check recovery from an intentionally incomplete temporary database."""

import tempfile, os, sys, time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from datetime import datetime, timedelta

with tempfile.TemporaryDirectory() as tmp:
    os.chdir(tmp)
    Path(".vntrader").mkdir()
    from market_data import Recorder, get_database, market, DAY, MIN, BarData, CN
    import operations, plistlib

    start = datetime(2025, 3, 4, 9, 30, tzinfo=CN)
    code = "600519"

    def fixture(code, interval, count=1023):
        times = [
            start + timedelta(minutes=i)
            if interval == MIN
            else start.replace(hour=0, minute=0) + timedelta(days=i)
            for i in range(20)
        ]
        return [
            BarData(
                symbol=code,
                exchange=market(code),
                datetime=dt,
                gateway_name="SINA",
                interval=interval,
                open_price=1,
                close_price=1,
                low_price=1,
                high_price=1,
                volume=10,
            )
            for dt in times
        ]

    db = get_database()
    for it in (DAY, MIN):
        bars = fixture(code, it)
        db.save_bar_data(bars[1:10] + bars[11:])
    gw = SimpleNamespace(event_engine=Mock(), codes=(code,), write_log=print)
    with patch("market_data.fetch", fixture):
        rec = Recorder(gw)
        try:
            for _ in range(100):
                if rec.changed == 2:
                    break
                time.sleep(0.05)
            print(rec.audit)
            assert len(rec.audit) == 2 and all(
                "补齐 2 条   仍缺 0 条" in x for x in rec.audit.values()
            )
            rec.refresh.set()
            for _ in range(100):
                if rec.changed == 4:
                    break
                time.sleep(0.05)
            assert rec.changed == 4 and all(
                "补齐 0 条   仍缺 0 条" in x for x in rec.audit.values()
            )
        finally:
            rec.close()
    operations.LOGIN = Path(tmp) / "test.plist"
    operations.login(True)
    assert (
        plistlib.loads(operations.LOGIN.read_bytes())["ProgramArguments"][-1]
        == "--background"
    )
    operations.login(False)
    assert not operations.LOGIN.exists()
    os.chdir(Path(__file__).parent)
print("PASS")
