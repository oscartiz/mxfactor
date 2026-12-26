"""Local, independently versioned archive of public Mexican daily data."""

import itertools
import json
import math
import os
from datetime import date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

from .market import INDEX, MX, Market, download, parse, url

SECTORS = {
    "Industrials": "ASURB GAPB OMAB VOLARA GCARSOA1 AGUA",
    "Financials": "GFNORTEO BBAJIOO GFINBURO BOLSAA GENTERA Q",
    "Materials": "CEMEXCPO GCC CMOCTEZ",
    "Staples": "AC KOFUBL BIMBOA GRUMAB CUERVO FEMSAUBD KIMBERA LABB",
    "Food retail": "WALMEX CHDRAUIB SORIANAB FRAGUAB",
    "Discretionary": "ALSEA LIVEPOLC-1 AGUILASCPO",
    "Communication": "AMXB MEGACPO TLEVISACPO",
}
GROUP = {s: k for k, names in SECTORS.items() for s in names.split()}
STOCKS = tuple(GROUP)
CODES = (INDEX, *STOCKS)
# Restart the affected histories. No backfill across the old share class or spin-off.
STARTS = {"AMXB": date(2023, 3, 16), "TLEVISACPO": date(2024, 3, 1)}
# Optional counterfactual based on exact ticker matches in the Dec 2026 IBKR screen.
UNCONFIRMED = ("SORIANAB", "LIVEPOLC-1", "TLEVISACPO", "AGUILASCPO")


def decode(raw, info):
    through = date.fromisoformat(info["through"])
    if (
        info["format"] != "mxfactor-1"
        or set(raw) != set(CODES)
        or date.fromisoformat(info["collected"]) <= through
    ):
        raise ValueError("snapshot layout or date mismatch")
    bars, payouts, issues, logs = {}, {}, [], {}
    for s in CODES:
        if sha256(raw[s]).hexdigest() != info["sha256"][s] or info["urls"][s] != url(s, through):
            raise ValueError(f"snapshot mismatch for {s}")
        src, cash, errors = parse(s, raw[s], through)
        since = STARTS.get(s, date.min)
        bars[s] = {day: row for day, row in src.items() if day >= since}
        payouts[s] = {day: v for day, v in cash.items() if day >= since}
        issues.extend(r for r in errors if r["date"] >= since)
    days = list(bars[INDEX])
    sessions = set(days)
    if (
        len(days) < 500
        or days[0] > date(2018, 1, 5)
        or (through - days[-1]).days > 5
        or max((b - a).days for a, b in itertools.pairwise(days)) > 7
    ):
        raise ValueError("invalid or stale IPC history")
    if sum(days[-1] in bars[s] for s in STOCKS) < math.ceil(0.80 * len(STOCKS)):
        raise ValueError("insufficient final session coverage")
    for s in STOCKS:
        src, cash = bars[s], payouts[s]
        if len(src) < 150 or (src.keys() | cash.keys()) - sessions:
            raise ValueError(f"check coverage/calendar of {s}")
        flagged = {r["date"] for r in issues if r["symbol"] == s}
        series, last, pending, prev = {}, None, 0.0, None
        for d in days:
            pending += cash.get(d, 0.0)
            if d not in src:
                if last is not None and d not in flagged:
                    issues.append({"symbol": s, "date": d, "issue": "absent"})
                continue
            px = src[d].close
            last = math.log(px) if last is None else last + math.log((px + pending) / prev)
            series[d] = last
            prev, pending = px, 0.0
        logs[s] = series
    return Market(days, bars, payouts, logs, issues, info)


def load(path):
    with ZipFile(path) as z:
        expected = {"sources.json"} | {s + ".json" for s in CODES}
        if (
            len(z.namelist()) != len(expected)
            or set(z.namelist()) != expected
            or any(i.file_size > 8_000_000 for i in z.infolist())
        ):
            raise ValueError("unexpected archive")
        info = json.loads(z.read("sources.json"))
        raw = {s: z.read(s + ".json") for s in CODES}
    return decode(raw, info)


def refresh(path, reader=download, through=None):
    path = Path(path)
    if path.exists() or path.is_symlink():
        raise FileExistsError("select an unused snapshot path")
    today = datetime.now(MX).date()
    through = through or today - timedelta(days=1)
    if through >= today:
        raise ValueError("select a completed date before today in Mexico City")
    raw = {s: reader(s, through) for s in CODES}
    info = {
        "format": "mxfactor-1",
        "collected": str(today),
        "through": str(through),
        "urls": {s: url(s, through) for s in CODES},
        "sha256": {s: sha256(raw[s]).hexdigest() for s in CODES},
    }
    market = decode(raw, info)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent) as tmp:
        with ZipFile(tmp, "w", ZIP_DEFLATED) as z:
            for s in CODES:
                z.writestr(s + ".json", raw[s])
            z.writestr("sources.json", json.dumps(info, indent=2))
        tmp.flush()
        load(tmp.name)
        os.link(tmp.name, path)
    return market
