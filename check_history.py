from pathlib import Path
import os

os.chdir(Path(__file__).parent / "runtime")
from datetime import datetime
from market_data import DAY, MIN, Datafeed, CN, market, get_database
from vnpy.trader.object import HistoryRequest
from vnpy_ctastrategy.backtesting import BacktestingEngine
from vnpy_ctastrategy.strategies.double_ma_strategy import DoubleMaStrategy

db = get_database()
sym = "600519"
for interval in (DAY, MIN):
    req = HistoryRequest(
        symbol=sym,
        exchange=market(sym),
        interval=interval,
        start=datetime(2024, 1, 1, tzinfo=CN),
        end=datetime.now(CN),
    )
    bars = Datafeed().query_bar_history(req)
    assert len(bars) > 240 and all(
        a.datetime < b.datetime for a, b in zip(bars, bars[1:])
    )
    print(interval, len(bars), bars[0].datetime, bars[-1].datetime)
engine = BacktestingEngine()
engine.output = lambda x: None
engine.set_parameters(
    vt_symbol="600519.SSE",
    interval=DAY,
    start=datetime(2024, 1, 1, tzinfo=CN),
    end=datetime(2025, 12, 31, tzinfo=CN),
    size=1,
    pricetick=0.01,
    slippage=0,
    rate=0,
    capital=100000,
)
engine.add_strategy(DoubleMaStrategy, {})
engine.load_data()
engine.run_backtesting()
frame = engine.calculate_result()
stats = engine.calculate_statistics(output=False)
assert len(frame) > 400 and stats["total_trade_count"] > 0
print("PASS", len(frame), stats["total_trade_count"])
