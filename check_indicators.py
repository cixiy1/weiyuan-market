"""Offline boundary checks using isolated runtime settings."""

from pathlib import Path
import os
from datetime import datetime, timedelta
import numpy as np
from tempfile import TemporaryDirectory

with TemporaryDirectory() as root:
    os.chdir(root)
    Path(".vntrader").mkdir()
    from analysis_window import live_bar, indicators
    from market_data import CN, MIN, DAY, closed
    from vnpy.trader.object import TickData
    from vnpy.trader.constant import Exchange

    at = datetime(2026, 12, 22, 9, 30, 12, tzinfo=CN)
    tick = TickData(
        symbol="600519",
        exchange=Exchange.SSE,
        gateway_name="SINA",
        datetime=at,
        last_price=11,
        open_price=10,
        high_price=12,
        low_price=9,
        volume=200,
        turnover=2140,
    )
    bars = live_bar([], tick, MIN)
    assert not closed(bars[0], at)
    assert closed(bars[0], at.replace(minute=31))
    tick.last_price = 10
    tick.datetime += timedelta(seconds=5)
    tick.volume += 10
    bars = live_bar(bars, tick, MIN)
    assert len(bars) == 1 and bars[0].high_price == 11 and bars[0].close_price == 10
    tick.datetime += timedelta(minutes=1)
    tick.volume += 30
    bars = live_bar(bars, tick, MIN)
    assert len(bars) == 2 and bars[-1].volume == 30
    tick.datetime = at.replace(hour=12)
    assert live_bar(bars, tick, MIN) is bars
    tick.datetime = at.replace(hour=15, minute=0, second=0)
    assert live_bar(bars, tick, MIN)[-1].datetime.strftime("%H:%M") == "14:59"
    daily = live_bar([], tick, DAY)[0]
    assert closed(daily, tick.datetime) and not closed(
        daily, tick.datetime - timedelta(seconds=1)
    )
    c = np.arange(100, dtype=float) + 100
    lines, hist = indicators(c + 1, c - 1, c, "MACD")
    assert np.allclose(hist[-10:], 0) and np.isclose(lines["DIF"][-1], 7)
    lines, _ = indicators(c + 1, c - 1, c, "KDJ")
    assert np.isclose(lines["K"][-1], 90) and np.isclose(lines["J"][-1], 90)
    lines, _ = indicators(c + 1, c - 1, c, "RSI")
    assert all(np.isclose(line[-1], 100) for line in lines.values())
    os.chdir(Path(__file__).parent)
    print("PASS")
