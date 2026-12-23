"""Offline research, walk-forward ridge regression, and local-only paper orders."""

import sqlite3, json
from datetime import datetime
import numpy as np
import pandas as pd
from universe import HOME, CN, atomic, factors
from ashare import market, PREFIX

DB = HOME / "database.db"
PAPER = HOME / "paper.json"
REPORTS = HOME.parent / "reports"
REPORTS.mkdir(exist_ok=True)


def history(code):
    with sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True) as db:
        df = pd.read_sql_query(
            "select datetime,open_price,close_price,volume from dbbardata where symbol=? and exchange=? and interval='d' order by datetime",
            db,
            params=[code, market(code).value],
        )
    if len(df) < 180:
        raise ValueError(f"{code} 日线不足 180 根，请先加入自选并同步")
    df.index = pd.to_datetime(df.pop("datetime"))
    a = factors(PREFIX[market(code)] + code, "qfq")
    adj = [next(v for d, v in a if d <= t.date().isoformat()) for t in df.index]
    for col in ("open_price", "close_price"):
        df[col] = df[col] / adj
    return df


def ml(df):
    c = df.close_price
    v = df.volume
    x = pd.concat(
        [c.pct_change(k) for k in (1, 5, 20)]
        + [c.pct_change().rolling(10).std(), v / v.rolling(20).mean() - 1],
        axis=1,
    )
    y = c.pct_change().shift(-1)
    z = x.assign(target=y).replace([np.inf, -np.inf], np.nan).dropna()
    if len(z) < 120:
        raise ValueError("有效样本不足")
    X = z.iloc[:, :-1].values
    Y = z.target.values
    pred = []
    for end in range(len(z) - 60, len(z), 10):
        m = X[:end].mean(0)
        s = X[:end].std(0) + 1e-10
        A = (X[:end] - m) / s
        coef = np.linalg.solve(
            A.T @ A + 10 * np.eye(A.shape[1]), A.T @ (Y[:end] - Y[:end].mean())
        )
        pred.extend((X[end : end + 10] - m) / s @ coef + Y[:end].mean())
    actual = Y[-60:]
    return f"方向命中 {np.mean(np.sign(pred) == np.sign(actual)):.1%}，误差 MAE {np.mean(np.abs(pred - actual)):.2%}，零收益基线 {np.mean(np.abs(actual)):.2%}"


def backtest(frames, fast, slow, fee=0.00025, tax=0.0005):
    if not 1 <= fast < slow:
        raise ValueError("短均线必须小于长均线")
    curves = []
    trades = 0
    for code, frame in frames.items():
        c = frame.close_price
        if len(c) < slow + 30:
            raise ValueError("数据不足")
        # Trade yesterday's MA signal at the following open; no shorting.
        pos = (
            (c.rolling(fast).mean() > c.rolling(slow).mean())
            .astype(float)
            .shift(1, fill_value=0)
        )
        pos = pos.where((frame.volume > 0) & (frame.open_price > 0)).ffill().fillna(0)
        change = pos.diff().fillna(0)
        trades += int((change != 0).sum())
        gap = frame.open_price / c.shift(1) - 1
        intraday = c / frame.open_price - 1
        factor = (
            (1 + pos.shift(1, fill_value=0) * gap.fillna(0))
            * (1 + pos * intraday)
            * (1 - (fee + 0.0002) * abs(change) - tax * (-change.clip(upper=0)))
        )
        curves.append(factor.cumprod().rename(code))
    data = pd.concat(curves, axis=1).sort_index().ffill().fillna(1.0)
    nav = data.mean(axis=1)
    return dict(
        fast=fast,
        slow=slow,
        total=float(nav.iloc[-1] - 1),
        dd=float((nav / nav.cummax() - 1).min()),
        trades=trades,
        nav=nav,
    )


def report(codes, fast=5, slow=20, fee=0.00025, tax=0.0005):
    frames = {code: history(code) for code in codes}
    begin = max(df.index[0] for df in frames.values())
    end = min(df.index[-1] for df in frames.values())
    frames = {k: v.loc[begin:end] for k, v in frames.items()}
    if min(map(len, frames.values())) < 180:
        raise ValueError("共同区间不足 180 个交易日")
    baseline = backtest(frames, fast, slow, fee, tax)
    split = baseline["nav"].index[int(len(baseline["nav"]) * 0.7)]
    train = {k: v.loc[v.index < split] for k, v in frames.items()}
    grid = [
        backtest(train, i, j, fee, tax)
        for i in (3, 5, 10, 15)
        for j in (20, 30, 45, 60)
    ]
    best = max(grid, key=lambda x: x["total"])
    test = backtest(frames, best["fast"], best["slow"], fee, tax)["nav"]
    out = test.iloc[-1] / test[test.index < split].iloc[-1] - 1
    lines = [
        "# 自选组合研究",
        "",
        f"{begin.date()} 至 {end.date()} · 初始等权 · 前复权 · {len(frames)} 只",
        "、".join(frames),
        "",
        f"## 双均线 {fast} / {slow}",
        f"区间收益 {baseline['total']:.2%}，最大回撤 {baseline['dd']:.2%}，买卖合计 {baseline['trades']} 次。",
        "",
        f"## 参数验证 · {split.date()} 起留出测试",
        f"前 70% 样本筛选 16 组参数，训练收益最高为 {best['fast']} / {best['slow']}，训练收益 {best['total']:.2%}，后 30% 样本收益 {out:.2%}。",
        "",
        "## 本地机器学习检验",
        "以价格动量、波动和成交量变化训练岭回归，滚动预测次日收益，每 10 日重训，末 60 个样本检验。",
        "",
    ]
    for code, df in frames.items():
        lines.append(f"- {code}　{ml(df)}")
    lines += ["", "## 参数对照", "短线 / 长线　训练收益　最大回撤"] + [
        f"- {r['fast']} / {r['slow']}　{r['total']:.2%}　{r['dd']:.2%}"
        for r in sorted(grid, key=lambda r: -r["total"])
    ]
    lines += [
        "",
        f"昨收信号，次日开盘调仓。佣金 {fee:.4%}，卖出税 {tax:.4%}，单边滑点 0.02%。模拟连续份额，不计最低佣金、涨跌停和整手约束；停牌沿用持仓。历史研究不代表未来表现。",
    ]
    text = "\n".join(lines)
    path = REPORTS / datetime.now(CN).strftime("组合研究-%Y%m%d-%H%M%S-%f.md")
    atomic(path, text)
    return text, baseline["nav"], path


def empty():
    return dict(
        cash=1000000.0,
        lots=[],
        orders=[],
        fills=[],
        fee=0.00025,
        tax=0.0005,
        cap=0.3,
        stop=0.08,
        take=0.15,
        alerts=[],
        high=1000000.0,
    )


def load():
    return json.loads(PAPER.read_text()) if PAPER.exists() else empty()


def holding(s, code, day=None):
    return sum(
        l["qty"] for l in s["lots"] if l["code"] == code and (not day or l["day"] < day)
    )


def value(s, quotes):
    return s["cash"] + sum(
        (getattr(quotes.get(l["code"]), "last_price", 0) or l["cost"]) * l["qty"]
        for l in s["lots"]
    )


def lot(code):
    return (
        (200, 1)
        if code.startswith("688")
        else (100, 1)
        if code.startswith("92")
        else (100, 100)
    )


def submit(s, code, side, qty, price, now):
    market(code)
    minimum, step = lot(code)
    if side not in ("买", "卖") or qty <= 0 or price <= 0 or not np.isfinite(price):
        raise ValueError("委托参数错误")
    if (qty < minimum or qty % step) and not (side == "卖" and qty == holding(s, code)):
        raise ValueError(f"最低 {minimum} 股，增量 {step} 股")
    day = now.date().isoformat()
    pending = [o for o in s["orders"] if o["state"] == "待撮合" and o["day"] == day]
    if side == "卖" and qty + sum(
        o["qty"] for o in pending if o["side"] == "卖" and o["code"] == code
    ) > holding(s, code, day):
        raise ValueError("可卖数量不足，执行 T+1")

    def cost(n, p):
        return n * p + max(5, n * p * s["fee"])

    if (
        side == "买"
        and cost(qty, price)
        + sum(cost(o["qty"], o["limit"]) for o in pending if o["side"] == "买")
        > s["cash"]
    ):
        raise ValueError("可用资金不足")
    s["orders"].append(
        dict(
            code=code,
            side=side,
            qty=qty,
            limit=price,
            state="待撮合",
            day=day,
            time=now.isoformat(),
        )
    )


def settle(s, quotes, now):
    day = now.date().isoformat()
    hm = now.hour * 100 + now.minute
    for order in s["orders"]:
        if order["state"] != "待撮合":
            continue
        if day != order["day"] or hm >= 1500:
            order["state"] = "已过期"
            continue
        if now.weekday() > 4 or not (930 <= hm < 1130 or 1300 <= hm < 1457):
            continue
        code = order["code"]
        tick = quotes.get(code)
        if (
            not tick
            or tick.datetime.date() != now.date()
            or not 0 <= (now - tick.datetime).total_seconds() <= 15
            or tick.datetime <= datetime.fromisoformat(order["time"])
            or tick.volume <= 0
        ):
            continue
        buy = order["side"] == "买"
        price = tick.ask_price_1 if buy else tick.bid_price_1
        size = tick.ask_volume_1 if buy else tick.bid_volume_1
        q = order["qty"]
        size -= sum(
            f["qty"]
            for f in reversed(s["fills"])
            if f["code"] == code
            and f["side"] == order["side"]
            and f["at"] == tick.datetime.isoformat()
        )
        if (
            price <= 0
            or size < q
            or (price > order["limit"] if buy else price < order["limit"])
        ):
            continue
        if not tick.pre_close:
            continue
        # Conservative guardrails for ordinary listed shares.
        band = (
            0.30
            if code.startswith("92")
            else 0.20
            if code.startswith(("30", "688"))
            else 0.10
        )
        if "ST" in tick.name.upper() or tick.name.startswith(("N", "C", "退")):
            order["state"] = "特殊股票未模拟"
            continue
        up = round(tick.pre_close * (1 + band) + 1e-8, 2)
        low = round(tick.pre_close * (1 - band) + 1e-8, 2)
        if not low <= order["limit"] <= up:
            order["state"] = "超限价"
            continue
        if (
            not low <= price <= up
            or (buy and price == up)
            or (not buy and price == low)
        ):
            continue
        amt = price * q
        commission = round(max(5, amt * s["fee"]), 2)
        stamp = 0 if buy else round(amt * s["tax"], 2)
        if buy:
            if (
                amt + commission > s["cash"]
                or (holding(s, code) + q) * price > value(s, quotes) * s["cap"]
            ):
                order["state"] = "超仓位或资金"
                continue
            s["cash"] -= amt + commission
            s["lots"].append(
                dict(day=day, code=code, qty=q, cost=(amt + commission) / q)
            )
        else:
            if holding(s, code, day) < q:
                order["state"] = "可卖不足"
                continue
            left = q
            for l in s["lots"]:
                if l["code"] == code and l["day"] < day:
                    cut = min(left, l["qty"])
                    l["qty"] -= cut
                    left -= cut
            s["lots"] = [l for l in s["lots"] if l["qty"]]
            s["cash"] += amt - commission - stamp
        s["cash"] = round(s["cash"], 2)
        order["state"] = "成交"
        s["fills"].append(
            dict(
                **order,
                price=price,
                commission=commission,
                stamp=stamp,
                at=tick.datetime.isoformat(),
            )
        )
