"""Single-writer paper engine. UI, rules and Agent orders use the same ledger."""

import json
import math
from collections import deque
from copy import deepcopy
from datetime import datetime

import futures_market as fm
from replay import report
from signals_lib import CATALOG, MODES, signal
from universe import CN, HOME, save

ACTIVE = ("待入场", "管理持仓")


def number(v, lo, hi, integer=False):
    if (
        type(v) not in ((int,) if integer else (int, float))
        or not lo <= v <= hi
        or not math.isfinite(v)
    ):
        raise ValueError(f"参数需在 {lo} 到 {hi} 之间")
    return v


def fresh(q, now):
    return bool(q and 0 <= (now - q["stamp"]).total_seconds() <= 15)


class Engine:
    def __init__(self, path=HOME / "futures_paper.json"):
        self.path = path
        self.book = json.loads(path.read_text()) if path.exists() else fm.initial()
        if self.book.get("version", 1) < 2:
            self.book["watch"] = list(dict.fromkeys(self.book["watch"] + fm.OPTIONS))
            self.book["version"] = 2
        self.book.setdefault("rules", {})
        self.book.setdefault("limits", {"lots": 10, "daily": 20})
        self.book.setdefault("requests", {})
        self.book.setdefault("events", [])
        self.feed = "sina"
        self.bars = {}
        self.quotes = {}
        self.samples = {}
        self.running = False
        self.agent_write = False
        self.status = {}
        self.last_seen = {}

    def commit(self, b, event):
        b["events"] = (
            b["events"] + [[datetime.now(CN).strftime("%m-%d %H:%M:%S"), event]]
        )[-300:]
        save(self.path, b)
        self.book = b

    def arm(self, value):
        self.running = value
        self.samples.clear()
        self.status.clear()
        if not value:
            self.agent_write = False

    def watch(self, raw, add=True):
        c = fm.symbol(raw)
        b = deepcopy(self.book)
        if add:
            if c in b["watch"]:
                return c
            if len(b["watch"]) >= 60:
                raise ValueError("最多监测 60 个合约")
            b["watch"].append(c)
        else:
            if c in b["positions"] or c in b["rules"] or len(b["watch"]) == 1:
                raise ValueError("保留持仓和策略合约，至少保留一个自选")
            b["watch"].remove(c)
        self.commit(b, ("添加 " if add else "移除 ") + c)
        if not add:
            for key in list(self.bars):
                if key[0] == c:
                    self.bars.pop(key)
            for d in (self.quotes, self.samples, self.last_seen, self.status):
                d.pop(c, None)
        return c

    def configure(self, c, params, limits=None, preview=False):
        if c not in self.book["watch"] or fm.continuous(c):
            raise ValueError("请选月份合约或期权")
        if not preview and c in self.book["positions"]:
            raise ValueError("已有持仓，平仓后再设置入场策略")
        r = {
            "mode": 0,
            "price": 0,
            "fast": 3,
            "slow": 10,
            "qty": 1,
            "size": fm.multiplier(c),
            "rate": 15,
            "fee": 3,
            "side": "多",
            "stop": 2,
            "take": 4,
            "cycles": 1,
            "cooldown": 60,
        }
        if not isinstance(params, dict) or set(params) - set(r):
            raise ValueError("策略参数未知")
        r.update(params)
        number(r["mode"], 0, len(MODES) - 1, True)
        number(r["fast"], 1, 99, True)
        number(r["slow"], r["fast"] + 1, 100, True)
        number(r["price"], 0 if r["mode"] >= 2 else 0.0001, 1e8)
        number(r["qty"], 1, 999, True)
        number(r["cycles"], 1, 99, True)
        number(r["cooldown"], 15, 86400, True)
        number(r["size"], 1, 100000, True)
        number(r["fee"], 0, 100000)
        number(r["rate"], 0.01, 100)
        for k in ("stop", "take"):
            number(r[k], 0.01, 100)
        if r["side"] not in ("多", "空") or (fm.option(c) and r["side"] == "空"):
            raise ValueError("方向不可用")
        if fm.option(c):
            r["rate"] = 100
        if preview:
            return r
        b = deepcopy(self.book)
        if limits is not None:
            b["limits"] = {
                k: number(limits[k], 1, 999, True) for k in ("lots", "daily")
            }
            b["limits"]["loss"] = number(
                limits.get("loss", self.book["limits"].get("loss", 0)), 0, 1e8
            )
        if r["qty"] > b["limits"]["lots"]:
            raise ValueError("手数超过自动开仓上限")
        r["phase"] = "待入场"
        r["remaining"] = r["cycles"]
        b["rules"][c] = r
        self.commit(b, c + " 已设置 " + MODES[r["mode"]] + " · 开" + r["side"])
        self.samples.pop(c, None)
        self.status.pop(c, None)

    def remove_rule(self, c):
        b = deepcopy(self.book)
        if c in b["positions"] and b["rules"][c]["phase"] == "管理持仓":
            raise ValueError("请先手动平仓或使用总暂停")
        del b["rules"][c]
        self.commit(b, c + " 删除策略")
        self.status.pop(c, None)

    def net_today(self, now):
        return sum(
            t[6] - t[5]
            for t in self.book["trades"]
            if t[0].startswith(now.date().isoformat())
        )

    def order(
        self,
        c,
        action,
        qty,
        size,
        rate,
        fee,
        source="手动",
        practice=False,
        now=None,
        receipt=None,
    ):
        now = now or datetime.now(CN)
        if c not in self.book["watch"] or action not in fm.ACTIONS:
            raise ValueError("未知合约或操作")
        number(qty, 1, 999, True)
        number(size, 1, 100000, True)
        number(rate, 0.01, 100)
        number(fee, 0, 100000)
        opening = fm.ACTIONS[action][1]
        r = self.book["rules"].get(c)
        if source != "手动":
            if not self.running or practice:
                raise ValueError("自动化已暂停")
            for key in {c, *self.book["positions"]} if opening else {c}:
                if not fresh(self.quotes.get(key), now):
                    raise ValueError(key + " 无近期行情")
            if opening:
                limits = self.book["limits"]
                if (
                    sum(abs(p["qty"]) for p in self.book["positions"].values()) + qty
                    > limits["lots"]
                ):
                    raise ValueError("超过总持仓上限")
                today = now.date().isoformat()
                loss = limits.get("loss", 0)
                if loss and self.net_today(now) <= -loss:
                    raise ValueError("达到当日净亏损限额")
                if (
                    sum(
                        t[0].startswith(today)
                        and t[2].startswith("开")
                        and t[8] in ("策略", "Agent")
                        for t in self.book["trades"]
                    )
                    >= limits["daily"]
                ):
                    raise ValueError("达到当日自动开仓次数上限")
        if source == "Agent" and r and r["phase"] in ACTIVE:
            raise ValueError("此合约由策略管理")
        if source == "手动" and opening and r and r["phase"] in ACTIVE:
            raise ValueError("此合约由策略管理")
        b = fm.trade(
            self.book, self.quotes, c, action, qty, size, rate, fee, practice, now
        )
        if not practice:
            b["trades"][-1][8] = source
        if r and r["phase"] in ACTIVE:
            if source == "策略" and opening:
                b["rules"][c]["phase"] = "管理持仓"
            elif c not in b["positions"]:
                current = b["rules"][c]
                current["remaining"] = (
                    max(0, current.get("remaining", 1) - 1) if source == "策略" else 0
                )
                current["phase"] = "待入场" if current["remaining"] else "已完成"
                current["resume"] = now.timestamp() + current.get("cooldown", 60)
        if receipt:
            key, intent = receipt
            b["requests"][key] = {"intent": intent, "index": len(b["trades"]) - 1}
        self.commit(b, f"{source} · {c} {action} {qty} 手 @ {self.quotes[c]['last']:g}")
        self.status.pop(c, None)
        self.samples.pop(c, None)
        return b["trades"][-1]

    def update(self, quotes, now=None, *, changed=None):
        now = now or datetime.now(CN)
        self.quotes = {}
        for c, q in quotes.items():
            prev = self.last_seen.get(c)
            if prev and q["stamp"] < prev <= now:
                continue
            self.quotes[c] = q
            self.last_seen[c] = q["stamp"]
        for c, r in list(self.book["rules"].items()):
            if changed is not None and changed != c:
                continue
            if not self.running or r["phase"] not in ACTIVE:
                continue
            if r["phase"] == "待入场" and r.get("resume", 0) > now.timestamp():
                self.status[c] = f"冷却 {math.ceil(r['resume'] - now.timestamp())} 秒"
                self.samples.pop(c, None)
                continue
            q = self.quotes.get(c)
            if not fresh(q, now):
                self.status[c] = "等待新行情"
                self.samples.pop(c, None)
                continue
            buf = self.samples.setdefault(c, deque(maxlen=101))
            if buf and buf[-1][0] == q["stamp"]:
                continue
            if buf and not 0 < (q["stamp"] - buf[-1][0]).total_seconds() <= 15:
                buf.clear()
            price = q["last"]
            buf.append((q["stamp"], price))
            p = self.book["positions"].get(c)
            if r["phase"] == "管理持仓":
                if not p:
                    continue
                change = (price / p["avg"] - 1) * 100 * (1 if p["qty"] > 0 else -1)
                self.status[c] = f"持仓 {change:+.2f}%"
                if -r["stop"] + 1e-9 < change < r["take"] - 1e-9:
                    continue
                action = "平" + r["side"]
                qty = abs(p["qty"])
            else:
                mode = r["mode"]
                if mode >= 2 and len(buf) <= r["slow"]:
                    self.status[c] = f"采样 {len(buf)}/{r['slow'] + 1}"
                    continue
                hit = signal([v for _, v in buf], r)
                self.status[c] = "等待信号"
                if not hit:
                    continue
                action = "开" + r["side"]
                qty = r["qty"]
            try:
                self.order(
                    c, action, qty, r["size"], r["rate"], r["fee"], "策略", now=now
                )
            except ValueError as e:
                self.status[c] = str(e)

    def api(self, req):
        if not isinstance(req, dict):
            raise TypeError("需要 JSON 对象")
        op = req.get("op")
        if op == "catalog":
            return [
                {"mode": i, "category": k, "name": name}
                for i, (k, name, _) in enumerate(CATALOG)
            ]
        if op == "backtest":
            c = fm.symbol(req["code"])
            rows = self.bars.get((c, req.get("minutes", 0)), [])
            rule = self.configure(c, req["params"], preview=True)
            return report(c, rows, rule, req.get("optimize") is True)
        if op == "snapshot":
            _, eq, margin = fm.account(self.book, self.quotes)
            now = datetime.now(CN)
            return {
                "mode": "paper",
                "feed": self.feed,
                "today_net": self.net_today(now),
                "history": [list(k) for k in self.bars],
                "running": self.running,
                "agent_write": self.agent_write,
                "quotes": {
                    c: {**q, "fresh": fresh(q, now)} for c, q in self.quotes.items()
                },
                "equity": eq,
                "margin": margin,
                "status": self.status,
                **{
                    k: self.book[k]
                    for k in ("cash", "watch", "limits", "rules", "positions")
                },
                "trades": self.book["trades"][-50:],
                "events": self.book["events"][-20:],
            }
        if not self.agent_write:
            raise ValueError("Agent 仅可读")
        if op == "pause":
            self.arm(False)
            return "paused"
        c = fm.symbol(req["code"])
        if op in ("order", "target"):
            key = req.get("id")
            if not isinstance(key, str) or not key.isascii() or not 1 <= len(key) <= 96:
                raise ValueError("需要唯一请求 id")
            intent = {"op": op, "code": c}
            for k, lo, hi, is_int in [
                ("size", 1, 100000, True),
                ("rate", 0.01, 100, False),
                ("fee", 0, 100000, False),
            ]:
                if k in req:
                    intent[k] = number(req[k], lo, hi, is_int)
            if op == "target":
                target = number(req["target"], -999, 999, True)
                intent["target"] = target
            else:
                if req["action"] not in fm.ACTIONS:
                    raise ValueError("未知操作")
                intent.update(
                    action=req["action"], qty=number(req["qty"], 1, 999, True)
                )
            saved = self.book["requests"].get(key)
            if saved is not None:
                if isinstance(saved, int):  # v2 stored only a trade index
                    prior = self.book["trades"][saved]
                    if op == "order" and prior[1:4] == [c, req["action"], req["qty"]]:
                        return prior
                    raise ValueError("旧版请求 id 已使用")
                if intent != saved["intent"]:
                    raise ValueError("请求 id 与原操作不一致")
                if op == "target":
                    return {"target": target, "changed": False, "duplicate": True}
                return self.book["trades"][saved["index"]]
            if c not in self.book["watch"] or fm.continuous(c):
                raise ValueError("请先订阅具体合约")
            if op == "target":
                current = self.book["positions"].get(c, {}).get("qty", 0)
                if current * target < 0:
                    raise ValueError("反手前请先将目标设为零")
                if current == target:
                    book = deepcopy(self.book)
                    book["requests"][key] = {"intent": intent, "index": None}
                    self.commit(book, f"Agent · {c} 已达目标仓位 {target} 手")
                    return {"target": target, "changed": False}
                action = ("开" if abs(target) > abs(current) else "平") + (
                    "多" if (target or current) > 0 else "空"
                )
                req = {**req, "action": action, "qty": abs(target - current)}
            p = self.book["positions"].get(c, {})
            return self.order(
                c,
                req["action"],
                req["qty"],
                req.get("size", p.get("size", fm.multiplier(c))),
                req.get("rate", p.get("rate", 15)),
                req.get("fee", 3),
                "Agent",
                receipt=(key, intent),
            )
        if op == "configure":
            self.configure(c, req["params"])
            return self.book["rules"][c]
        if op == "remove":
            self.remove_rule(c)
            return "removed"
        if op == "watch":
            return self.watch(c)
        raise ValueError("未知操作")
