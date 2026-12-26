"""MXFactor • reproducible historical portfolio and non-routable paper review."""

import argparse
import csv
import itertools
import json
import os
from dataclasses import asdict
from datetime import date, datetime, timedelta
from hashlib import sha256
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile

from . import __version__
from .data import GROUP, MX, STOCKS, load, refresh
from .engine import WINDOWS, Costs, Rule, run, tag, tickets
from .model import Universe
from .research import evidence, study

DATA = Path("data/mxfactor/market.zip")
REPORT = Path("reports/mxfactor")
TABLES = (
    "summary",
    "daily",
    "holdings",
    "signals",
    "fills",
    "decisions",
    "scenarios",
    "annual",
    "contributions",
    "diagnostics",
    "repricing",
    "universe",
    "quality",
    "shadow",
)
OUTPUTS = {name + ".csv" for name in TABLES} | {
    "index.html",
    "settings.json",
    "sources.json",
    "paper.json",
    "readiness.json",
}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def dumps(obj):
    return json.dumps(obj, default=str, indent=2, allow_nan=False, ensure_ascii=False) + "\n"


def verify(out, data=None):
    manifest = out / "manifest.json"
    if manifest.is_symlink():
        raise ValueError("unexpected link in output")
    m = json.loads(manifest.read_text(encoding="utf-8"))
    if (
        not isinstance(m, dict)
        or m.get("app") != "mxfactor"
        or m.get("version") != __version__
        or not isinstance(m.get("hashes"), dict)
        or set(m["hashes"]) != OUTPUTS
        or (data and m.get("input") != digest(data))
    ):
        raise ValueError("manifest or data mismatch")
    for name, h in m["hashes"].items():
        path = out / name
        if path.is_symlink() or digest(path) != h:
            raise ValueError("report file changed " + name)


def paper(u, result, cost, rule, clock=None):
    day = result["daily"][-1]
    asof = day["date"]
    when = clock or datetime.now(MX)
    expires = asof + timedelta(days=1)
    while expires.weekday() >= 5 or (expires.month, expires.day) in ((1, 1), (5, 1), (12, 25)):
        expires += timedelta(days=1)
    expired = (
        asof != u.market.days[-1]
        or asof > when.date()
        or when.date() > expires
        or (when.date() == expires and when.hour >= 7)
    )
    plan = result["pending"]
    old = result["inventory"]
    items = []
    if plan:
        for s in sorted(old.keys() | plan["target"].keys()):
            q = old.get(s, 0)
            for n in tickets(q, plan["target"].get(s, 0)):
                price = plan["prices"][s]
                items.append(
                    {
                        "stock": s,
                        "side": tag(q, n),
                        "before": q,
                        "delta": n,
                        "after": q + n,
                        "estimated_cost": sum(cost.charge(n, price)),
                        "mark": price,
                        "locate_required": tag(q, n) == "short",
                    }
                )
                q += n
    state = (
        "HALT"
        if day["halted"]
        else "HISTORICAL_ONLY"
        if expired
        else "STALE"
        if day["stale"]
        else "LOCATE_REQUIRED"
        if any(t["locate_required"] for t in items)
        else "REVIEW"
        if items or old
        else "FLAT"
    )
    return {
        "as_of": asof,
        "state": state,
        "expired": expired,
        "guard": day["guard"],
        "nav": day["nav"],
        "positions": old,
        "marks": result["marks"],
        "reason": plan["reason"] if plan else None,
        "delay_sessions": plan["due"] - u.indices[asof] if plan else None,
        "tickets": items,
        "live_orders": False,
        "simulated": True,
        "short_blocks": rule.denied,
        "controls": [
            "Research only. No live orders.",
            "Replay assumes each fill and stock borrow.",
            "Require verified locates, current quotes, margin and corporate actions for any execution.",
        ],
    }


def build(u, data, out, cutoff, rule, cost):
    targets = OUTPUTS | {"manifest.json"}
    if out.is_symlink() or any((out / t).resolve() == data.resolve() for t in targets):
        raise ValueError("unsafe report path")
    if any((out / t).exists() or (out / t).is_symlink() for t in targets):
        verify(out)
    tables, last = study(u, cutoff, rule, cost)
    market = u.market
    collected = datetime.fromisoformat(market.sources["collected"]).replace(tzinfo=MX)
    packet = paper(u, last, cost, rule, collected)
    gate = evidence(tables)
    args = {
        "version": __version__,
        "cutoff": cutoff,
        "rule": asdict(rule),
        "cost": asdict(cost),
        "groups": GROUP,
        "snapshot": market.sources["collected"],
    }
    objects = {"settings": args, "sources": market.sources, "paper": packet, "readiness": gate}
    view = {k: tables[k] for k in ("summary", "annual", "contributions", "repricing", "scenarios")}
    # Signed ticket notional plus terminal close reserve for exact cost controls.
    view["notional"] = {s["phase"]: [] for s in tables["summary"]}
    view["borrow_base"] = {}
    for t in tables["fills"]:
        if t["change"]:
            view["notional"][t["phase"]].append(t["change"] * t["open"])
    for s in tables["summary"]:
        phase = s["phase"]
        rows = [d for d in tables["daily"] if d["phase"] == phase]
        elapsed = {a["date"]: (b["date"] - a["date"]).days for a, b in itertools.pairwise(rows)}
        base = 0.0
        for h in tables["holdings"]:
            if h["phase"] == phase:
                base += max(-h["value"], 0.0) * elapsed.get(h["date"], 0)
                if h["date"] == s["last"] and h["value"]:
                    view["notional"][phase].append(-h["value"])
        view["borrow_base"][phase] = base * 1.05 / 36000
    for section in ("daily", "shadow"):
        view[section] = [
            [
                r["phase"],
                r["date"],
                round(r["liquid"] - rule.capital, 4),
                r["positions"],
                round(r["gross"], 6),
                round(r["beta"], 6),
            ]
            for r in tables[section]
        ]
    view.update(settings=args, gate=gate)
    template = files("mxfactor").joinpath("report.html").read_text(encoding="utf-8")
    payload = json.dumps(view, default=str, allow_nan=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out) as temp:
        stage = Path(temp)
        for name in TABLES:
            rows = tables[name]
            headers = list(dict.fromkeys(k for row in rows for k in row)) or ["phase", "date"]
            with (stage / (name + ".csv")).open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, headers, lineterminator="\n")
                w.writeheader()
                w.writerows(rows)
        for k, v in objects.items():
            (stage / (k + ".json")).write_text(dumps(v), encoding="utf-8")
        (stage / "index.html").write_text(
            template.replace("__PAYLOAD__", payload), encoding="utf-8"
        )
        manifest = {
            "app": "mxfactor",
            "version": __version__,
            "input": digest(data),
            "hashes": {f: digest(stage / f) for f in sorted(OUTPUTS)},
        }
        (stage / "manifest.json").write_text(dumps(manifest), encoding="utf-8")
        for name in [*sorted(OUTPUTS), "manifest.json"]:
            os.replace(stage / name, out / name)
    verify(out, data)
    return tables["summary"], gate


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", nargs="?", choices=["run", "verify", "refresh", "scan"], default="run")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--data", type=Path, default=DATA)
    p.add_argument("--out", type=Path, default=REPORT)
    p.add_argument("--as-of", type=date.fromisoformat)
    p.add_argument(
        "--through",
        type=date.fromisoformat,
        help="refresh end date YYYY-MM-DD, default yesterday in Mexico City",
    )
    p.add_argument("--capital", type=float, default=1_000_000)
    p.add_argument("--horizon", type=int, default=5, help="residual lookback in IPC sessions")
    p.add_argument("--frequency", type=int, default=5, help="sessions between scheduled reviews")
    p.add_argument(
        "--gross", type=float, default=0.8, help="gross weight ceiling as a fraction of equity"
    )
    p.add_argument("--inertia", type=float, default=0.65, help="turnover penalty")
    p.add_argument("--max-dd", type=float, default=0.12, help="drawdown stop as a fraction")
    p.add_argument(
        "--gate",
        action="store_true",
        help="require modeled quarter reversion to clear estimated costs",
    )
    p.add_argument("--deny-short", action="append", choices=STOCKS, default=[])
    for field, value in asdict(Costs()).items():
        p.add_argument("--" + field.replace("_", "-"), type=float, default=value)
    a = p.parse_args(argv)
    if a.through and a.action != "refresh":
        p.error("--through is for refresh only")
    if a.as_of and a.action not in ("run", "scan"):
        p.error("--as-of requires run or scan")
    try:
        if a.action == "verify":
            verify(a.out, a.data)
            print(f"Verified {len(OUTPUTS)} MXFactor artifacts and market snapshot, v{__version__}")
            return
        if a.action == "refresh":
            m = refresh(a.data, through=a.through)
            print(f"Saved {len(STOCKS)} stocks and IPC through {m.days[-1]} at {a.data}")
            return
        rule = Rule(
            capital=a.capital,
            horizon=a.horizon,
            frequency=a.frequency,
            gross=a.gross,
            max_dd=a.max_dd,
            inertia=a.inertia,
            gate=a.gate,
            denied=tuple(a.deny_short),
        )
        cost = Costs(**{k: getattr(a, k) for k in asdict(Costs())})
        u = Universe(load(a.data))
        if a.as_of and a.as_of > date.fromisoformat(u.market.sources["through"]):
            raise ValueError("date beyond snapshot")
        cutoff = max((d for d in u.market.days if not a.as_of or d <= a.as_of), default=None)
        if not cutoff or cutoff.year < 2019:
            raise ValueError("select a session in 2019 or later")
        if a.action == "scan":
            fold = next(w for w in WINDOWS if w[1] <= cutoff and (not w[2] or cutoff <= w[2]))
            result = run(u, fold, cutoff, rule, cost, False)
            print(dumps(paper(u, result, cost, rule)), end="")
            return
        rows, gate = build(u, a.data, a.out, cutoff, rule, cost)
        for s in rows:
            print(
                f"{s['phase']:12} {s['first']} to {s['last']} | {s['tickets']:,} orders | "
                f"MXN {s['net_mxn']:+,.2f} ({s['return_pct']:+.2f}%) | halt {s['halt'] or 'none'}"
            )
        print(f"{gate['status']} · paper only · {a.out / 'index.html'}")
    except (
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        ArithmeticError,
        OSError,
        BadZipFile,
    ) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
