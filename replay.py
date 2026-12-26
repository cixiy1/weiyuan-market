"""Close-based signals, next-open execution, isolated paper ledger."""

import itertools
from datetime import datetime

import futures_market as fm
from signals_lib import signal


def replay(code, bars, r, warmup=()):
    if len(bars) < 2 or fm.continuous(code):
        raise ValueError("请选择具体合约并等待行情加载")
    times = [datetime.fromisoformat(b[0]) for b in bars]
    if any(x >= y for x, y in itertools.pairwise(times)):
        raise ValueError("历史数据时间重复或乱序")
    book = fm.initial()
    book["watch"] = [code]
    peak = book["cash"]
    curve = []
    dd = 0
    pending = None
    samples = [bar[-1] for bar in warmup]
    entries = 0
    resume = 0
    for stamp, o, _, _, close in bars:
        now = datetime.fromisoformat(stamp).replace(tzinfo=fm.CN)
        if pending:
            quotes = {code: {"last": o, "stamp": now}}
            book = fm.trade(
                book,
                quotes,
                code,
                pending,
                r["qty"],
                r["size"],
                r["rate"],
                r["fee"],
                now=now,
            )
            if pending.startswith("开"):
                entries += 1
            else:
                resume = now.timestamp() + r["cooldown"]
            pending = None
            samples = []
        p = book["positions"].get(code)
        equity = book["cash"]
        if p:
            equity += (close - p["avg"]) * p["qty"] * p["size"]
            change = (close / p["avg"] - 1) * 100 * (1 if p["qty"] > 0 else -1)
            if change <= -r["stop"] + 1e-9 or change >= r["take"] - 1e-9:
                pending = "平" + r["side"]
        elif entries < r["cycles"] and now.timestamp() >= resume:
            samples.append(close)
            if signal(samples, r):
                pending = "开" + r["side"]
        peak = max(peak, equity)
        dd = max(dd, (peak - equity) / peak * 100)
        curve.append([stamp, round(equity, 2), close])
    return {
        "curve": curve,
        "return_pct": round((equity / 1e6 - 1) * 100, 5),
        "drawdown_pct": round(dd, 5),
        "trades": book["trades"],
        "open": bool(book["positions"]),
    }


def report(code, bars, r, optimize=False):
    result = replay(code, bars, r)
    result["comparison"] = []
    result["validation"] = None
    if not optimize:
        return result
    # Never select parameters using the validation tail.
    split = len(bars) * 7 // 10
    valid = len(bars) >= 30 and (r["mode"] < 2 or split >= r["slow"] + 2)
    train = bars[:split] if valid else bars
    for stop in sorted(
        {max(0.01, r["stop"] * 0.5), r["stop"], min(100, r["stop"] * 1.5)}
    ):
        for take in sorted(
            {max(0.01, r["take"] * 0.5), r["take"], min(100, r["take"] * 1.5)}
        ):
            stop, take = round(stop, 4), round(take, 4)
            v = replay(code, train, {**r, "stop": stop, "take": take})
            result["comparison"].append(
                [stop, take, v["return_pct"], v["drawdown_pct"], len(v["trades"])]
            )
    result["comparison"].sort(key=lambda row: (-row[2], row[3]))
    if valid:
        best = result["comparison"][0]
        trial = replay(
            code, bars[split:], {**r, "stop": best[0], "take": best[1]}, train
        )
        result["validation"] = {
            "train_count": split,
            "test_count": len(bars) - split,
            "start": bars[split][0],
            "stop": best[0],
            "take": best[1],
            "return_pct": trial["return_pct"],
            "drawdown_pct": trial["drawdown_pct"],
            "fills": len(trial["trades"]),
            "open": trial["open"],
        }
    return result
