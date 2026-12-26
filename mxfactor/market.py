"""Pinned Yahoo snapshots, strict validation, gross cash and causal return indices."""

import json
import math
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

MX = ZoneInfo("America/Mexico_City")
INDEX = "^MXX"
BEGIN = date(2018, 1, 1)


@dataclass(frozen=True)
class Bar:
    open: float
    close: float
    volume: int


@dataclass
class Market:
    days: list
    bars: dict
    dividends: dict
    logs: dict
    issues: list
    sources: dict


def symbol(code):
    return code if code == INDEX else code + ".MX"


def url(code, through):
    ticker = symbol(code).replace("^", "%5E")
    end = int(
        datetime.combine(through + timedelta(days=1), datetime.min.time(), timezone.utc).timestamp()
    )
    return (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
        f"?period1=1451606400&period2={end}&interval=1d&events=div%2Csplits"
    )


def parse(code, raw, through):
    envelope = json.loads(raw)["chart"]
    if envelope["error"] or len(envelope["result"]) != 1:
        raise ValueError(f"invalid chart for {code}")
    r = envelope["result"][0]
    meta = r["meta"]
    if (
        meta["symbol"] != symbol(code)
        or meta["currency"] != "MXN"
        or meta["dataGranularity"] != "1d"
        or meta["exchangeTimezoneName"] != "America/Mexico_City"
    ):
        raise ValueError(f"unexpected identity for {code}")
    events = r.get("events", {})

    def day_of(stamp):
        return datetime.fromtimestamp(stamp, MX).date()

    for split in events.get("splits", {}).values():
        if BEGIN <= day_of(split["date"]) <= through:
            raise ValueError(f"{code} split requires reconciliation")
    dividends = {}
    for item in events.get("dividends", {}).values():
        day = day_of(item["date"])
        if BEGIN <= day <= through:
            amount = item["amount"]
            if not math.isfinite(amount) or amount <= 0:
                raise ValueError(f"invalid {code} dividend")
            dividends[day] = dividends.get(day, 0.0) + amount
    q = r["indicators"]["quote"][0]
    adj = r["indicators"]["adjclose"][0]["adjclose"]
    columns = [r["timestamp"], *(q[k] for k in ("open", "high", "low", "close", "volume")), adj]
    if len({len(v) for v in columns}) != 1:
        raise ValueError(f"{code} uneven price columns")
    rows, problems = {}, []
    previous, last_price, last_adj, cash = None, None, None, 0
    for ts, o, h, lo, c, v, a in zip(*columns):
        d = day_of(ts)
        if not BEGIN <= d <= through:
            continue
        if (previous and d <= previous) or d.weekday() >= 5:
            raise ValueError(f"duplicate or invalid {code} date {d}")
        previous = d
        cash += dividends.get(d, 0)
        if None in (o, h, lo, c, v, a):
            reason = "missing"
        elif (
            not all(map(math.isfinite, (o, h, lo, c, v, a)))
            or min(o, h, lo, c, a) <= 0
            or int(v) != v
            or v < 0
        ):
            raise ValueError(f"invalid {code} price or volume {d}")
        elif not (lo <= o <= h and lo <= c <= h):
            reason = "outside_range"
        elif code != INDEX and v == 0:
            reason = "zero_volume"
        else:
            # This ratio cancels future adjustments. The strategy uses no adjusted prices.
            if last_price:
                implied = last_price * (1 - (last_adj / last_price) / (a / c))
                if abs(cash - implied) > 0.002 * last_price:
                    raise ValueError(f"{code} {d} inconsistent cash or adjustment")
                if abs((c + cash) / last_price - 1) > 0.45:
                    raise ValueError(f"{code} {d} price break requires review")
            rows[d] = Bar(o, c, int(v))
            last_price, last_adj, cash = c, a, 0
            continue
        problems.append({"symbol": code, "date": d, "issue": reason})
    if not rows:
        raise ValueError(f"no prices for {code}")
    return rows, dividends, problems


def download(code, through):
    request = Request(
        url(code, through),
        headers={"User-Agent": "MexicanEquities/1.0 (personal market data study)"},
    )
    for attempt in range(3):
        try:
            with urlopen(request, timeout=25) as response:
                raw = response.read(8_000_001)
            if len(raw) > 8_000_000:
                raise ValueError("oversize download")
            return raw
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2**attempt)
