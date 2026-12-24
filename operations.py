"""Local reports, user-controlled login item, database backup and price alerts."""

import os, sqlite3, tempfile, plistlib
from datetime import datetime
from pathlib import Path
from locations import APP
from universe import HOME, CN, atomic, num
from research import DB, REPORTS, PAPER, value, holding

BACKUPS = HOME.parent / "backups"
LOGIN = Path.home() / "Library/LaunchAgents/local.weiyuan.veighna.plist"


def login(enable):
    if enable:
        LOGIN.parent.mkdir(parents=True, exist_ok=True)
        atomic(
            LOGIN,
            plistlib.dumps(
                dict(
                    Label="local.weiyuan.veighna",
                    RunAtLoad=True,
                    ProgramArguments=[
                        "/usr/bin/open",
                        str(APP),
                        "--args",
                        "--background",
                    ],
                )
            ).decode(),
        )
    elif LOGIN.exists():
        LOGIN.unlink()


def backup():
    BACKUPS.mkdir(mode=0o700, exist_ok=True)
    path = BACKUPS / datetime.now(CN).strftime("%Y-%m-%d.db")
    with tempfile.NamedTemporaryFile(dir=BACKUPS, delete=False) as f:
        tmp = Path(f.name)
    try:
        with (
            sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True) as src,
            sqlite3.connect(tmp) as dest,
        ):
            src.backup(dest, pages=512)
            if dest.execute("pragma quick_check").fetchone()[0] != "ok":
                raise ValueError("备份校验失败")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    if PAPER.exists():
        atomic(path.with_suffix(".paper.json"), PAPER.read_text())
    futures = HOME / "futures_paper.json"
    if futures.exists():
        atomic(path.with_suffix(".futures.json"), futures.read_text())
    for old in sorted(BACKUPS.glob("????-??-??.db"))[:-14]:
        old.unlink()
        old.with_suffix(".paper.json").unlink(missing_ok=True)
        old.with_suffix(".futures.json").unlink(missing_ok=True)
    return path


def recap(doc):
    rows = [r for r in doc["rows"] if num(r, "volume") > 0 and num(r, "trade") > 0]
    if not rows:
        raise ValueError("快照没有成交记录")
    up = sum(num(r, "changepercent") > 0 for r in rows)
    down = sum(num(r, "changepercent") < 0 for r in rows)
    lines = [
        "# A 股行情复盘",
        "",
        f"新浪财经 · 抓取时间 {doc['stamp']} · 沪深京 {len(doc['rows'])} 只",
        f"有成交 {len(rows)} 只，上涨 {up}，下跌 {down}，平盘 {len(rows) - up - down}。合计成交 {sum(num(r, 'amount') for r in rows) / 1e8:,.2f} 亿元。",
        "",
    ]
    for label, k, reverse in [
        ("涨幅", "changepercent", True),
        ("跌幅", "changepercent", False),
        ("成交额", "amount", True),
        ("换手率", "turnoverratio", True),
    ]:
        lines += ["## " + label + "前十", ""]
        for r in sorted(rows, key=lambda x: num(x, k), reverse=reverse)[:10]:
            lines.append(
                f"- {r['code']} {r['name']}　{num(r, 'changepercent'):+.2f}%　成交 {num(r, 'amount') / 1e8:.2f} 亿元　换手 {num(r, 'turnoverratio'):.2f}%"
            )
        lines.append("")
    lines += ["公开快照分批取得，可能有延迟。抓取日期不保证为实际交易日。"]
    path = REPORTS / (doc["stamp"][:10] + "-市场复盘.md")
    atomic(path, "\n".join(lines))
    return path


def alerts(state, quotes, now):
    result = []
    for rule in state["alerts"]:
        tick = quotes.get(rule["code"])
        if (
            rule.get("done")
            or not tick
            or tick.last_price <= 0
            or tick.datetime.date() != now.date()
        ):
            continue
        p = tick.last_price
        pct = (p / tick.pre_close - 1) * 100 if tick.pre_close else 0
        if (
            (rule["op"] == "≥" and p >= rule["price"])
            or (rule["op"] == "≤" and p <= rule["price"])
            or (rule["op"] == "涨幅≥%" and pct >= rule["price"])
            or (rule["op"] == "跌幅≥%" and -pct >= rule["price"])
        ):
            rule["done"] = tick.datetime.isoformat()
            result.append(
                f"{tick.name} {p}，触发{rule['tag']} {rule['op']} {rule['price']}"
            )
    for code in {l["code"] for l in state["lots"]}:
        t = quotes.get(code)
        if not t or t.last_price <= 0 or t.datetime.date() != now.date():
            continue
        avg = sum(
            l["cost"] * l["qty"] for l in state["lots"] if l["code"] == code
        ) / holding(state, code)
        pct = t.last_price / avg - 1
        name = (
            "止损" if pct <= -state["stop"] else "止盈" if pct >= state["take"] else ""
        )
        if holding(state, code) * t.last_price > state["cap"] * value(state, quotes):
            name += " 超仓"
        if name and state.setdefault("warned", {}).get(code) != str(now.date()) + name:
            result.append(f"{code} {name}，模拟浮盈亏 {pct:.2%}")
            state["warned"][code] = str(now.date()) + name
    return result
