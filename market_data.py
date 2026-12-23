"""Sina public, unadjusted OHLCV and vn.py snapshot recorder."""

from copy import copy
from datetime import datetime, timedelta
from threading import Event, Thread
from queue import SimpleQueue
import math
import requests
from ashare import CN, PREFIX, in_session, market
from vnpy.trader.constant import Interval
from vnpy.trader.database import get_database, convert_tz
from vnpy.trader.datafeed import BaseDatafeed
from vnpy.trader.object import BarData
from vnpy.trader.event import EVENT_TICK

DAY, MIN = Interval.DAILY, Interval.MINUTE


def fetch(code, interval, count=1023):
    exchange = market(code)
    scale = {DAY: 240, MIN: 1}[interval]
    response = requests.get(
        "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData",
        params=dict(
            symbol=PREFIX[exchange] + code, scale=scale, ma="no", datalen=count
        ),
        timeout=(4, 9),
    )
    response.raise_for_status()
    rows = response.json()
    if not rows or not isinstance(rows, list):
        raise ValueError("未返回行情")
    bars = {}
    for item in rows:
        dt = datetime.fromisoformat(item["day"]).replace(tzinfo=CN)
        if interval == MIN:
            dt -= timedelta(minutes=1)  # Sina labels by end, vn.py by start.
        o, h, l, c, v, a = [
            float(item.get(k) or 0)
            for k in ("open", "high", "low", "close", "volume", "amount")
        ]
        if not all(math.isfinite(n) for n in (o, h, l, c, v, a)) or not (
            0 < l <= min(o, c) <= max(o, c) <= h and v >= 0
        ):
            continue
        bars[dt] = BarData(
            gateway_name="SINA",
            symbol=code,
            exchange=exchange,
            datetime=dt,
            interval=interval,
            open_price=o,
            high_price=h,
            low_price=l,
            close_price=c,
            volume=v,
            turnover=a,
        )
    if not bars:
        raise ValueError("没有有效 K 线")
    return [bars[t] for t in sorted(bars)]


def closed(bar, now):
    if bar.interval == MIN:
        return bar.datetime + timedelta(minutes=1) <= now
    return bar.datetime.replace(hour=15) <= now


class Datafeed(BaseDatafeed):
    def init(self, output=print):
        return True

    def query_bar_history(self, req, output=print):
        try:
            if req.interval not in (MIN, DAY) or market(req.symbol) != req.exchange:
                raise ValueError("请选择沪深京 A 股及 1m 或 d 周期")
            data = fetch(req.symbol, req.interval)
            start = req.start.astimezone(CN)
            end = (req.end or datetime.now(CN)).astimezone(CN)
            if start < data[0].datetime:
                output(
                    f"新浪近期窗口起点 {data[0].datetime:%Y-%m-%d %H:%M}，更早数据未返回"
                )
            now = datetime.now(CN)
            return [b for b in data if start <= b.datetime <= end and closed(b, now)]
        except Exception as exc:
            output(f"新浪历史行情失败 {exc}")
            return []


class Recorder:
    def __init__(self, gateway):
        self.gateway = gateway
        self.db = get_database()
        self.count = 0
        self.error = ""
        self.status = "准备同步"
        self.changed = 0
        self.faults = set()
        self.audit = {}
        self.stop = Event()
        self.refresh = Event()
        self.pending = SimpleQueue()
        self.writer = Thread(target=self.write_loop, name="SinaRecorder", daemon=True)
        self.writer.start()
        gateway.event_engine.register(EVENT_TICK, self.record)
        self.worker = Thread(target=self.sync, daemon=True)
        self.worker.start()

    def record(self, event):
        tick = event.data
        if tick.gateway_name != self.gateway.gateway_name:
            return
        self.pending.put(copy(tick))

    def write_loop(self):
        while (tick := self.pending.get()) is not None:
            self.persist(tick)

    def persist(self, tick):
        try:
            self.db.save_tick_data([tick])
            self.count += 1
            self.error = ""
        except Exception as exc:
            if not self.error:
                self.gateway.write_log(f"快照保存失败 {exc}")
            self.error = "快照保存失败"

    def sync(self):
        done = {}
        retry = {}
        while not self.stop.is_set():
            if self.refresh.is_set():
                done.clear()
                retry.clear()
                self.refresh.clear()
            codes = self.gateway.codes
            self.faults = {k for k in self.faults if k[0] in codes}
            for code in codes:
                for interval in (DAY, MIN):
                    if self.stop.is_set():
                        return
                    key = (code, interval)
                    now = datetime.now(CN)
                    if key in retry and now < retry[key]:
                        continue
                    last = done.get(key)
                    active = in_session(now)
                    gap = 60 if active and interval == MIN else 900 if active else 3600
                    if (
                        last
                        and (now - last).total_seconds() < gap
                        and not (last.hour < 15 <= now.hour)
                    ):
                        continue
                    try:
                        self.status = f"同步 {code} {interval.value}"
                        bars = fetch(
                            code,
                            interval,
                            1023
                            if not last or (now - last).total_seconds() > 600
                            else 10,
                        )
                        end = datetime.now(CN)
                        if self.stop.is_set():
                            return
                        complete = [b for b in bars if closed(b, end)]
                        if complete:
                            if len(bars) > 10:
                                expected = {b.datetime for b in complete}

                                def existing():
                                    return {
                                        b.datetime
                                        for b in self.db.load_bar_data(
                                            code,
                                            market(code),
                                            interval,
                                            convert_tz(min(expected)),
                                            convert_tz(max(expected)),
                                        )
                                    }

                                missed = expected - existing()
                            self.db.save_bar_data(complete)
                            if len(bars) > 10:
                                remaining = expected - existing()
                                self.audit[key] = (
                                    f"{code}   {interval.value}   来源 {len(expected)} 条   新增或补齐 {len(missed - remaining)} 条   仍缺 {len(remaining)} 条"
                                )
                                if remaining:
                                    raise ValueError("时间戳核对未通过")
                            self.changed += 1
                        self.faults.discard(key)
                        retry.pop(key, None)
                        done[key] = now
                        self.status = f"上次同步 {end:%H:%M:%S}"
                    except Exception as exc:
                        self.audit[key] = f"{code} {interval.value} 核对失败，等待重试"
                        self.faults.add(key)
                        self.status = f"{code} 同步失败"
                        self.gateway.write_log(f"{self.status} {interval.value} {exc}")
                        retry[key] = now + timedelta(seconds=90)
            self.stop.wait(2)

    def close(self):
        self.stop.set()
        self.gateway.event_engine.unregister(EVENT_TICK, self.record)
        self.pending.put(None)
        self.writer.join(timeout=4)
        self.worker.join(timeout=0.5)
