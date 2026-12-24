"""Sina domestic futures snapshots and a local, net-position practice account."""

import json
import math
import re
from copy import deepcopy
from datetime import datetime

import requests

from universe import CN, get

DEFAULTS = ["RB0", "AU0", "M0", "TA0", "SC0", "SI0", "IF0", "RB2705", "M2705", "IF2701"]
# Practice assumptions only. Never used to construct exchange orders.
SIZES = {
    "RB": 10,
    "AU": 1000,
    "M": 10,
    "TA": 5,
    "SC": 1000,
    "SI": 5,
    "IF": 300,
    "IH": 300,
    "IC": 200,
    "IM": 200,
    "CU": 5,
    "AG": 15,
    "I": 100,
}
ACTIONS = {
    "开多": (1, True),
    "开空": (-1, True),
    "平多": (1, False),
    "平空": (-1, False),
}


def symbol(raw):
    code = raw.strip().upper()
    if not re.fullmatch(r"[A-Z]{1,3}(?:0|[0-9]{2}(?:0[1-9]|1[012]))", code):
        raise ValueError("请输入连续代码 RB0 或月份合约 RB2705 等")
    return code


def parse(text, codes):
    quotes = {}
    for code, payload in re.findall(r'hq_str_nf_([A-Z0-9]+)="([^"]+)"', text):
        if code not in codes:
            continue
        f = payload.split(",")
        try:
            if re.fullmatch(r"[0-9.]+", f[0]):  # Financial futures
                name = f[-1]
                stamp = datetime.fromisoformat(f"{f[36]} {f[37]}")
                indices = (3, 14, 16, 26, 4, 6)
            else:
                name = f[0]
                stamp = datetime.strptime(f[17] + f[1].zfill(6), "%Y-%m-%d%H%M%S")
                indices = (8, 10, 6, 7, 14, 13)
            values = [float(f[i]) for i in indices]
            if not all(math.isfinite(x) and x >= 0 for x in values) or values[0] <= 0:
                continue
            last, prev, bid, ask, volume, oi = values
            quotes[code] = {
                "name": name,
                "stamp": stamp.replace(tzinfo=CN),
                "last": last,
                "pct": (last / prev - 1) * 100 if prev else None,
                "bid": bid,
                "ask": ask,
                "volume": volume,
                "oi": oi,
            }
        except (ValueError, IndexError, OverflowError):
            continue
    return quotes


def fetch(codes):
    names = ",".join("nf_" + symbol(c) for c in codes)
    r = requests.get(
        "https://hq.sinajs.cn/list=" + names,
        headers={
            "Referer": "https://finance.sina.com.cn/",
            "User-Agent": "Mozilla/5.0 WeiyuanMarket/1.0",
        },
        timeout=(4, 6),
    )
    r.raise_for_status()
    return parse(r.content.decode("gb18030", errors="replace"), codes)


def history(code, minutes):
    url = "https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var%20data=/InnerFuturesNewService."
    params = {"symbol": symbol(code)}
    if minutes:
        params["type"] = minutes
    text = get(url + ("getFewMinLine" if minutes else "getDailyKLine"), params).text
    rows = []
    for bar in json.loads(text[text.index("[") : text.rindex("]") + 1])[-120:]:
        try:
            prices = [float(bar[k]) for k in "ohlc"]
            o, h, low, c = prices
            if (
                all(math.isfinite(p) for p in prices)
                and 0 < low <= min(o, c) <= max(o, c) <= h
            ):
                rows.append((bar["d"], o, h, low, c))
        except (ValueError, TypeError, KeyError):
            continue
    if not rows:
        raise ValueError("无可用 K 线")
    return rows


def initial():
    return {
        "watch": DEFAULTS.copy(),
        "cash": 1_000_000.0,
        "positions": {},
        "trades": [],
    }


def account(book, quotes):
    rows = []
    equity = book["cash"]
    margin = 0.0
    for code, p in book["positions"].items():
        last = quotes.get(code, {}).get("last")
        profit = (last - p["avg"]) * p["qty"] * p["size"] if last else None
        used = last * abs(p["qty"]) * p["size"] * p["rate"] / 100 if last else None
        rows.append(
            [
                code,
                "多" if p["qty"] > 0 else "空",
                abs(p["qty"]),
                p["avg"],
                last,
                profit,
                used,
                p["size"],
                p["rate"],
            ]
        )
        if last:
            equity += profit
            margin += used
    if any(r[4] is None for r in rows):
        return rows, None, None
    return rows, equity, margin


def trade(book, quotes, code, action, qty, size, rate, fee, practice=False, now=None):
    now = now or datetime.now(CN)
    side, opening = ACTIONS[action]
    if re.fullmatch(r"[A-Z]+0", symbol(code)):
        raise ValueError("连续合约仅供看盘，请选择具体月份合约")
    if not (
        isinstance(qty, int)
        and 1 <= qty <= 999
        and 1 <= size <= 100000
        and 0 < rate <= 100
        and 0 <= fee <= 100000
    ):
        raise ValueError("请检查手数、乘数、保证金和费用")
    for key in {code, *book["positions"]} if opening else {code}:
        q = quotes.get(key)
        if not q or not math.isfinite(q["last"]) or q["last"] <= 0:
            raise ValueError(key + " 缺少有效报价")
        if not practice and not 0 <= (now - q["stamp"]).total_seconds() <= 60:
            raise ValueError(key + " 快照超过 60 秒或时间异常，练习请勾选允许旧快照")
    result = deepcopy(book)
    positions = result["positions"]
    p = positions.get(code)
    price = quotes[code]["last"]
    realized = 0.0
    if opening:
        if p and p["qty"] * side < 0:
            raise ValueError("请先平掉反向持仓")
        if p and (size, rate) != (p["size"], p["rate"]):
            raise ValueError("加仓须沿用已有乘数和保证金率")
        old = abs(p["qty"]) if p else 0
        avg = ((p["avg"] * old if p else 0) + price * qty) / (old + qty)
        positions[code] = {
            "avg": avg,
            "qty": side * (old + qty),
            "size": size,
            "rate": rate,
        }
    else:
        if not p or p["qty"] * side < qty:
            raise ValueError("该方向可平手数不足")
        realized = (price - p["avg"]) * side * qty * p["size"]
        size, rate = p["size"], p["rate"]
        p["qty"] -= side * qty
        if not p["qty"]:
            del positions[code]
    result["cash"] += realized - fee * qty
    _, equity, margin = account(result, quotes)
    if opening and equity < margin:
        raise ValueError("模拟可用资金不足")
    result["trades"].append(
        [
            now.strftime("%Y-%m-%d %H:%M:%S"),
            code,
            action,
            qty,
            price,
            fee * qty,
            realized,
            str(quotes[code]["stamp"])[:19],
            "允许旧价" if practice else "近期快照",
            size,
            rate,
        ]
    )
    return result
