"""Public A share snapshot, sector membership, financials and chart transforms."""

import json, math, re, time, os
from datetime import datetime
from pathlib import Path
from dataclasses import replace
from itertools import groupby
from functools import lru_cache
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo
import requests
from pypinyin import lazy_pinyin

CN = ZoneInfo("Asia/Shanghai")
from locations import ROOT

HOME = ROOT / "runtime" / ".vntrader"
CACHE = HOME / "research"
CACHE.mkdir(parents=True, exist_ok=True)
BASE = "https://vip.stock.finance.sina.com.cn/"


def atomic(path, text):
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf8", delete=False) as f:
        f.write(text)
    os.replace(f.name, path)


def save(path, data):
    atomic(path, json.dumps(data, ensure_ascii=False, allow_nan=False))


def get(url, params=None):
    r = requests.get(
        url,
        params=params,
        headers={
            "Referer": "https://finance.sina.com.cn/"
            if "sina." in url
            else "https://emweb.securities.eastmoney.com/"
        },
        timeout=(4, 12),
    )
    r.raise_for_status()
    return r


def node(code="hs_a"):
    url = BASE + "quotes_service/api/json_v2.php/Market_Center.getHQNode"
    total = int(get(url + "StockCount", dict(node=code)).json())
    data = {}
    for page in range(1, math.ceil(total / 100) + 1):
        for retry in range(3):
            try:
                rows = get(
                    url + "Data",
                    dict(page=page, num=100, sort="symbol", asc=1, node=code),
                ).json()
                if not isinstance(rows, list) or not rows:
                    raise ValueError("空行情")
                for r in rows:
                    data[r["code"]] = r
                break
            except Exception:
                if retry == 2:
                    raise
                time.sleep(1 + retry)
        time.sleep(0.09)
    if not data or (code == "hs_a" and len(data) != total):
        raise ValueError(f"数据不完整 {len(data)}/{total}，保留上次结果")
    return list(data.values())


def snapshot():
    data = node()
    doc = dict(stamp=datetime.now(CN).strftime("%Y-%m-%d %H:%M"), rows=data)
    save(CACHE / "market.json", doc)
    return doc


def sectors(kind):
    r = get(BASE + "q/view/newFLJK.php", {"param": kind})
    s = r.content.decode("gb18030")
    result = json.JSONDecoder().raw_decode(s[s.index("{") :])[0]
    return [x.split(",") for x in result.values()]


def fundamentals(symbol):
    if not re.fullmatch("(sh|sz|bj)[0-9]{6}", symbol):
        raise ValueError("代码错误")
    obj = get(
        "https://emweb.securities.eastmoney.com/PC_HSF10/NewFinanceAnalysis/ZYZBAjaxNew",
        dict(code=symbol.upper(), type=0),
    ).json()
    return [r for r in obj["data"] if r["SECURITY_CODE"] == symbol[2:]]


@lru_cache(9000)
def spelling(name):
    parts = lazy_pinyin(name.lower())
    return name.lower() + " " + "".join(parts) + " " + "".join(x[0] for x in parts if x)


def num(row, key):
    try:
        x = float(row.get(key))
        return x if math.isfinite(x) else 0.0
    except (ValueError, TypeError):
        return 0.0


def rank(rows):
    # Equal percentile weights for active stocks, excluding nonpositive valuations.
    active = [
        r for r in rows if all(num(r, k) > 0 for k in ("trade", "volume", "per", "pb"))
    ]
    for r in rows:
        r["score"] = None
    for key, sign in [("per", -1), ("pb", -1), ("amount", 1), ("changepercent", 1)]:
        ordered = sorted(active, key=lambda r: sign * num(r, key))
        i = 0
        for _, group in groupby(ordered, key=lambda r: num(r, key)):
            chunk = list(group)
            points = 25 * (i + (len(chunk) - 1) / 2) / max(1, len(ordered) - 1)
            for r in chunk:
                r["score"] = (r["score"] or 0) + points
            i += len(chunk)
    return rows


def factors(symbol, kind):
    if kind not in ("qfq", "hfq") or not re.fullmatch("(sh|sz|bj)[0-9]{6}", symbol):
        raise ValueError("复权参数错误")
    path = CACHE / (symbol + kind + ".json")
    if path.exists() and time.time() - path.stat().st_mtime < 14400:
        return json.loads(path.read_text())
    s = get(f"https://finance.sina.com.cn/realstock/company/{symbol}/{kind}.js").text
    obj = json.JSONDecoder().raw_decode(s[s.index("{") :])[0]
    pairs = sorted([(x["d"], float(x["f"])) for x in obj["data"]], reverse=True)
    if not pairs or any(not math.isfinite(v) or v <= 0 for _, v in pairs):
        raise ValueError("复权因子无效")
    save(path, pairs)
    return pairs


def transform(bars, mode, kind="", pairs=None):
    if kind:
        out = []
        for b in bars:
            v = next((v for d, v in pairs if d <= b.datetime.date().isoformat()), None)
            if not v:
                raise ValueError("复权因子未覆盖该日期")
            scale = 1 / v if kind == "qfq" else v
            out.append(
                replace(
                    b,
                    **{
                        k: getattr(b, k) * scale
                        for k in (
                            "open_price",
                            "close_price",
                            "high_price",
                            "low_price",
                        )
                    },
                )
            )
        bars = out
    if mode < 3:
        return bars

    def key(b):
        t = b.datetime
        if mode == 3:
            return t.isocalendar()[:2]
        if mode == 4:
            return t.year, t.month
        mins = (t.hour * 60 + t.minute) - (570 if t.hour < 12 else 780)
        return t.date(), t.hour < 12, mins // [5, 15, 30, 60][mode - 5]

    out = []
    for _, group in groupby(bars, key):
        g = list(group)
        out.append(
            replace(
                g[0],
                high_price=max(b.high_price for b in g),
                low_price=min(b.low_price for b in g),
                close_price=g[-1].close_price,
                volume=sum(b.volume for b in g),
                turnover=sum(b.turnover for b in g),
            )
        )
    return out


if __name__ == "__main__":
    for kind in ["industry", "class"]:
        s = sectors(kind)
        print(kind, len(s), s[0])
        print(len(node(s[0][0])))
    print(len(fundamentals("sh600519")))
    print(len(snapshot()["rows"]))

STATEMENTS = {
    "利润表": (
        "INCOME",
        {
            "TOTAL_OPERATE_INCOME": "营业总收入",
            "TOTAL_OPERATE_COST": "营业总成本",
            "SALE_EXPENSE": "销售费用",
            "MANAGE_EXPENSE": "管理费用",
            "FINANCE_EXPENSE": "财务费用",
            "OPERATE_PROFIT": "营业利润",
            "TOTAL_PROFIT": "利润总额",
            "INCOME_TAX": "所得税",
            "PARENT_NETPROFIT": "归母净利",
        },
    ),
    "资产负债表": (
        "BALANCE",
        {
            "TOTAL_ASSETS": "总资产",
            "MONETARYFUNDS": "货币资金",
            "ACCOUNTS_RECE": "应收账款",
            "INVENTORY": "存货",
            "FIXED_ASSET": "固定资产",
            "TOTAL_LIABILITIES": "负债合计",
            "ACCOUNTS_PAYABLE": "应付账款",
            "TOTAL_EQUITY": "权益合计",
        },
    ),
    "现金流量表": (
        "CASHFLOW",
        {
            "NETCASH_OPERATE": "经营净额",
            "SALES_SERVICES": "销售收现",
            "PAY_STAFF_CASH": "职工付现",
            "NETCASH_INVEST": "投资净额",
            "CONSTRUCT_LONG_ASSET": "长期资产购建",
            "NETCASH_FINANCE": "筹资净额",
            "CCE_ADD": "现金净增额",
        },
    ),
}


def statement(code, kind):
    if not re.fullmatch("[0-9]{6}", code):
        raise ValueError("代码错误")
    name, fields = STATEMENTS[kind]
    obj = get(
        "https://datacenter-web.eastmoney.com/api/data/v1/get",
        dict(
            reportName="RPT_DMSK_FN_" + name,
            columns="ALL",
            pageSize=16,
            pageNumber=1,
            filter=f'(SECURITY_CODE="{code}")',
            sortColumns="REPORT_DATE",
            sortTypes=-1,
        ),
    ).json()
    return [
        r
        for r in (obj.get("result") or {}).get("data", [])
        if r["SECURITY_CODE"] == code
    ]
