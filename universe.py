"""Local simulated ledger storage and quote transport."""

import json
import os
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

import requests

from locations import ROOT

CN = ZoneInfo("Asia/Shanghai")
HOME = ROOT / "runtime" / ".vntrader"
HOME.mkdir(mode=0o700, parents=True, exist_ok=True)


def save(path, data):
    text = json.dumps(data, ensure_ascii=False, allow_nan=False)
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf8", delete=False) as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def get(url, params=None):
    r = requests.get(
        url,
        params=params,
        headers={
            "Referer": "https://finance.sina.com.cn/",
            "User-Agent": "Mozilla/5.0 WeiyuanMarket/2.0",
        },
        timeout=(4, 6),
    )
    r.raise_for_status()
    return r
