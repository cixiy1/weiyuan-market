"""Pure signal functions shared by live monitoring and historical replay."""

from statistics import fmean, pstdev


def cross(x, r):
    def gap(v):
        return fmean(v[-r["fast"] :]) - fmean(v[-r["slow"] :])

    a, b = gap(x[:-1]), gap(x)
    return a <= 0 < b if r["mode"] == 2 else a >= 0 > b


def band(x, r):
    prior = x[-r["slow"] - 1 : -1]
    center = fmean(prior)
    width = 2 * pstdev(prior)
    return x[-1] > center + width if r["mode"] == 4 else x[-1] < center - width


def channel(x, r):
    prior = x[-r["slow"] - 1 : -1]
    return x[-1] > max(prior) if r["mode"] == 6 else x[-1] < min(prior)


# Keep IDs stable for saved rules.
CATALOG = [
    ("条件", "价格 ≥", lambda x, r: x[-1] >= r["price"]),
    ("条件", "价格 ≤", lambda x, r: x[-1] <= r["price"]),
    ("趋势", "快线上穿慢线", cross),
    ("趋势", "快线下穿慢线", cross),
    ("波动", "突破布林上轨", band),
    ("波动", "跌破布林下轨", band),
    ("通道", "突破前高", channel),
    ("通道", "跌破前低", channel),
]
MODES = [name for _, name, _ in CATALOG]


def signal(x, r):
    if not x or (r["mode"] >= 2 and len(x) <= r["slow"]):
        return False
    return CATALOG[r["mode"]][2](x, r)
