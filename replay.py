"""Close-based signals, next-open execution, isolated paper ledger."""

from datetime import datetime

import futures_market as fm
from signals_lib import signal


def replay(code, bars, r):
    if len(bars) < 2 or fm.continuous(code):
        raise ValueError("请选择具体合约并等待行情加载")
    book = fm.initial()
    book["watch"] = [code]
    peak = book["cash"]
    curve = []
    dd = 0
    pending = None
    samples = []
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
    if optimize:
        for stop in sorted(
            {max(0.01, r["stop"] * 0.5), r["stop"], min(100, r["stop"] * 1.5)}
        ):
            for take in sorted(
                {max(0.01, r["take"] * 0.5), r["take"], min(100, r["take"] * 1.5)}
            ):
                v = replay(code, bars, {**r, "stop": stop, "take": take})
                result["comparison"].append(
                    [
                        round(stop, 4),
                        round(take, 4),
                        v["return_pct"],
                        v["drawdown_pct"],
                        len(v["trades"]),
                    ]
                )
        result["comparison"].sort(key=lambda row: (-row[2], row[3]))
    return result
