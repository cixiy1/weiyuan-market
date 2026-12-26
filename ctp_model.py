"""CTP symbol mapping and read-only quote validation. No vendor imports."""

import math
import re
from datetime import datetime
from zoneinfo import ZoneInfo

CN = ZoneInfo("Asia/Shanghai")
CFFEX = {"IF", "IH", "IC", "IM", "IO", "HO", "MO", "T", "TF", "TS", "TL"}
CZCE = {
    "AP",
    "CF",
    "CJ",
    "CY",
    "FG",
    "JR",
    "LR",
    "MA",
    "OI",
    "PF",
    "PK",
    "PM",
    "PR",
    "PX",
    "RI",
    "RM",
    "RS",
    "SA",
    "SF",
    "SH",
    "SM",
    "SR",
    "TA",
    "UR",
    "WH",
    "ZC",
    "PL",
}
DASH = {
    "A",
    "B",
    "C",
    "CS",
    "EB",
    "EG",
    "I",
    "J",
    "JM",
    "L",
    "LH",
    "M",
    "P",
    "PG",
    "PP",
    "V",
    "Y",
    "JD",
    "FB",
    "BB",
    "RR",
    "LG",
    "SI",
    "LC",
    "PS",
    "PT",
    "PD",
} | CFFEX


def instrument(code):
    """Map normalized YYMM codes to the case and punctuation used by CTP."""
    m = re.fullmatch(r"([A-Z]{1,3})([0-9]{4})(?:([CP])([0-9]+))?", code)
    if not m:
        return None
    product, month, kind, strike = m.groups()
    if product in CZCE:
        root = product + month[1:]
    else:
        root = (product if product in CFFEX else product.lower()) + month
    if not kind:
        return root
    return f"{root}-{kind}-{strike}" if product in DASH else root + kind + strike


def clean(value):
    return value if math.isfinite(value) and 0 <= value < 1e16 else 0


def quote(d, code):
    last = clean(d.LastPrice)
    if not last or not d.ActionDay or not d.UpdateTime:
        return None
    try:
        stamp = datetime.strptime(d.ActionDay + d.UpdateTime, "%Y%m%d%H:%M:%S").replace(
            tzinfo=CN, microsecond=d.UpdateMillisec * 1000
        )
    except (ValueError, TypeError, OverflowError):
        return None
    prev = clean(d.PreSettlementPrice)
    return {
        "name": code,
        "last": last,
        "bid": clean(d.BidPrice1),
        "ask": clean(d.AskPrice1),
        "pct": (last / prev - 1) * 100 if prev else None,
        "volume": clean(d.Volume),
        "oi": clean(d.OpenInterest),
        "stamp": stamp.isoformat(),
        "source": "CTP",
    }


def front(value):
    m = re.fullmatch(r"(?:tcp://)?([A-Za-z0-9.-]{1,150}):([0-9]{1,5})", value.strip())
    if not m or not 0 < int(m[2]) <= 65535:
        raise ValueError("请填写官方前置地址，格式为主机:端口")
    return "tcp://" + m[1] + ":" + m[2]


def validate(data):
    cfg = dict(data)
    for key, limit in (
        ("broker", 10),
        ("user", 15),
        ("password", 40),
        ("app", 32),
        ("auth", 16),
    ):
        value = cfg.get(key, "")
        if not value and (key in ("app", "auth") and not cfg.get("td")):
            continue
        if (
            not value
            or not value.isascii()
            or not value.isprintable()
            or len(value) > limit
        ):
            raise ValueError("请检查账号、密码及接口参数，使用有效的 ASCII 字符")
    cfg["md"] = front(cfg["md"])
    if cfg.get("td"):
        cfg["td"] = front(cfg["td"])
    if not cfg["production"] and cfg["broker"] != "9999":
        raise ValueError("SimNow 经纪商代码应为 9999")
    return cfg
