"""Diagnostics are computed after portfolio simulation and never fed back."""

import itertools
from collections import defaultdict
from dataclasses import asdict, replace
from math import isclose, sqrt
from random import Random
from statistics import fmean, stdev

from .data import GROUP, STOCKS, UNCONFIRMED
from .engine import WINDOWS, Costs, Insolvent, run
from .model import STYLES

FIELDS = ("price", "dividend", "fee", "impact", "borrow")


def bootstrap(pnl, n=4000, block=21):
    if len(pnl) < 3 * block:
        return None, None
    series = pnl + pnl[:block]
    m, r = divmod(len(pnl), block)
    values = [sum(series[i : i + block]) for i in range(len(pnl))]
    tails = [sum(series[i : i + r]) for i in range(len(pnl))]
    rng = Random(1743)
    totals = sorted(sum(rng.choices(values, k=m)) + rng.choice(tails) for _ in range(n))
    return totals[int(n * 0.025)], totals[int(n * 0.975)]


def hac_t(values, lag=5):
    """Newey-West t statistic for the mean, Bartlett weights, descriptive only."""
    n = len(values)
    if n <= 2 * lag:
        return None
    avg = fmean(values)
    v = [a - avg for a in values]
    lr = sum(a * a for a in v)
    for j in range(1, lag + 1):
        lr += 2 * (1 - j / (lag + 1)) * sum(a * b for a, b in zip(v, v[j:]))
    return avg * n / sqrt(lr) if lr > 1e-15 else None


def slope(x, y):
    avg = fmean(x)
    den = sum((v - avg) ** 2 for v in x)
    return sum((v - avg) * w for v, w in zip(x, y)) / den if den > 1e-12 else None


def ranks(values):
    order = sorted(range(len(values)), key=values.__getitem__)
    out, i = [0.0] * len(order), 0
    while i < len(order):
        j = i + 1
        while j < len(order) and values[order[i]] == values[order[j]]:
            j += 1
        for k in order[i:j]:
            out[k] = (i + j - 1) / 2
        i = j
    return out


def information(u, result, rule):
    """Ex-post signal diagnostics only. No forward observations enter the simulator."""
    m = u.market
    end = u.indices[result["daily"][-1]["date"]]
    rows = []
    for event in result["decisions"]:
        if event["reason"] != "rebalance":
            continue
        i = u.indices[event["date"]]
        left, right = i + rule.delay, i + rule.delay + rule.frequency
        if right > end:
            continue
        start, stop = m.days[left], m.days[right]
        a, b = [], []
        for s, obj in u.at(i, rule.horizon)[0].items():
            px = m.bars[s]
            if start not in px or stop not in px:
                continue
            div = sum(m.dividends[s].get(d, 0.0) for d in m.days[left + 1 : right + 1])
            a.append(obj.score * rule.direction)
            b.append((px[stop].open + div) / px[start].open - 1)
        if len(a) < 10:
            continue
        x, y = ranks(a), ranks(b)
        if stdev(x) * stdev(y) > 0:
            rows.append(
                {
                    "phase": result["phase"],
                    "signal": event["date"],
                    "start": start,
                    "stop": stop,
                    "names": len(a),
                    "spearman": slope(x, y) * stdev(x) / stdev(y),
                }
            )
    return rows


def summarize(result, rule):
    d = result["daily"]
    last = d[-1]
    total = {k: sum(v[k] for v in d) for k in FIELDS}
    total["fee"] += last["exit_fee"]
    total["impact"] += last["exit_impact"]
    gross = total["price"] + total["dividend"]
    charges = total["fee"] + total["impact"] + total["borrow"]
    net = gross - charges
    if not isclose(net, last["liquid"] - rule.capital, abs_tol=0.00001):
        raise ArithmeticError("unbalanced portfolio")
    peak, dd = rule.capital, 0.0
    ret = []
    for v in d:
        peak = max(peak, v["liquid"])
        dd = max(dd, 1 - v["liquid"] / peak)
        ret.append(v["ret"])
    ret[-1] -= (last["nav"] - last["liquid"]) / (d[-2]["nav"] if len(d) > 1 else rule.capital)
    active = [r for r in d if r["positions"]]
    std = stdev(ret) if len(ret) > 1 else 0.0
    halt = next((r["date"] for r in d if r["halted"]), None)
    targets = [r for r in result["decisions"] if r["reason"] == "rebalance"]
    active_ret = [(r["ipc"], v) for r, v in zip(d, ret) if r["positions"] or r["tickets"]]
    s = dict(
        phase=result["phase"],
        first=d[0]["date"],
        last=last["date"],
        capital=rule.capital,
        sessions=len(d),
        rebalance=len(targets),
        tickets=sum(v["tickets"] for v in d),
        traded=sum(v["turnover"] for v in d),
        days_invested=len(active),
        gross_mxn=gross,
        **total,
        cost_mxn=charges,
        net_mxn=net,
        return_pct=net / rule.capital * 100,
        dd_pct=dd * 100,
        annual_vol_pct=std * 100 * sqrt(252),
        sharpe=fmean(ret) * sqrt(252) / std if std else None,
        hac_t=hac_t(ret),
        halt=halt,
        guard=last["guard"],
        open_positions=last["positions"],
        stale_days=sum(r["stale"] > 0 for r in d),
        unfilled=sum(r["missed"] for r in d),
        mean_names=fmean(r["positions"] for r in active) if active else 0.0,
        mean_active_gross=fmean(r["gross"] for r in active) if active else 0.0,
        realized_beta=slope([r["ipc"] for r in d], ret),
        invested_beta=slope(*zip(*active_ret)) if active_ret else None,
        max_projection_error=max((r["max_constraint_error"] for r in targets), default=0.0),
        risk_exits=sum(r["reason"] == "risk" for r in result["decisions"]),
    )
    for k in ("beta", "net", "sector", *STYLES):
        s["target_" + k] = max((abs(r[k]) for r in targets), default=0.0)
        s["max_" + k] = max(abs(v[k]) for v in d)
        s["mean_" + k] = fmean(abs(v[k]) for v in active) if active else 0.0
    return s


def scenarios(rule, cost):
    """Each scenario replays inventory, costs, risk checks and subsequent sizing."""
    yield "No frictions", rule, Costs(0, 0, 0, 0)
    yield "Commission only", rule, Costs(cost.commission_bp, cost.minimum, 0, 0, cost.vat_pct)
    yield "No commission minimum", rule, replace(cost, minimum=0)
    yield "Free borrow", rule, replace(cost, borrow_pct=0)
    yield "Hypothetical 3 bp each + 3% borrow", rule, Costs(3, 0, 3, 3)
    yield "Same terms, 4 bp execution", rule, Costs(3, 0, 4, 3)
    yield "Wide execution and tax", rule, Costs(10, 60, 20, 20, 16, 10)
    yield "Without drawdown stop", replace(rule, max_dd=1.0), cost
    yield "One extra session delay", replace(rule, delay=2), cost
    yield "20-session rebalance", replace(rule, frequency=20), cost
    yield "10-session signal", replace(rule, horizon=10), cost
    yield "No turnover penalty", replace(rule, inertia=0.0), cost
    yield "Drop style constraints", replace(rule, styles=False), cost
    yield "Reverse direction", replace(rule, direction=-1), cost
    yield "Quarter-reversion cost gate", replace(rule, gate=True), cost
    yield "MXN 10 million", replace(rule, capital=10_000_000.0), cost
    yield (
        "Exact ticker shorts only",
        replace(rule, denied=tuple(sorted(set(rule.denied) | set(UNCONFIRMED)))),
        cost,
    )


def fixed(result, case, fees):
    """Charge the exact ticket path, even if other fees would have changed the stop."""
    d = result["daily"]
    trades = [(r["change"], r["open"]) for r in result["fills"] if r["change"]]
    trades.extend((-q, result["marks"][s]) for s, q in result["inventory"].items())
    executions = [fees.charge(q, p) for q, p in trades]
    turn = sum(abs(q) * p for q, p in trades)
    gross = sum(
        t["price"] + t["long_cash"] * (1 - fees.long_tax_pct / 100) + t["short_cash"] for t in d
    )
    fee = sum(x[0] for x in executions)
    impact = sum(x[1] for x in executions)
    short = defaultdict(float)
    for row in result["holdings"]:
        short[row["date"]] += max(0.0, -row["value"])
    carry = sum(
        fees.borrow(short[a["date"]], (b["date"] - a["date"]).days)
        for a, b in itertools.pairwise(d)
    )
    return dict(
        phase=result["phase"],
        case=case,
        turn=turn,
        gross=gross,
        **asdict(fees),
        fee=fee,
        impact=impact,
        borrow=carry,
        net=gross - fee - impact - carry,
        break_even_all_in_bp=10000 * gross / turn if turn else None,
        minimum_tickets=sum(
            f[0] == fees.minimum * (1 + fees.vat_pct / 100) and f[0] > 0 for f in executions
        ),
    )


def aggregate(result, rule, cost, tables):
    daily = result["daily"]
    stats = summarize(result, rule)
    terminal = daily[-1]
    pnl = [v["pnl"] for v in daily]
    pnl[-1] -= terminal["exit_fee"] + terminal["exit_impact"]
    stats["lo"], stats["hi"] = bootstrap(pnl)
    phase = result["phase"]
    annual = defaultdict(float)
    for t, v in zip(daily, pnl):
        annual[t["date"].year] += v
    tables["annual"].extend({"phase": phase, "year": y, "net": amt} for y, amt in annual.items())
    values = {s: defaultdict(float) for s in STOCKS}
    for r in result["holdings"]:
        for k in FIELDS:
            values[r["stock"]][k] += r[k]
    for r in result["fills"]:
        values[r["stock"]]["turnover"] += r["notional"]
        values[r["stock"]]["tickets"] += int(bool(r["change"]))
    for s, q in result["inventory"].items():
        a, b = cost.charge(-q, result["marks"][s])
        values[s]["fee"] += a
        values[s]["impact"] += b
    contributions = []
    for s, v in values.items():
        gross = v["price"] + v["dividend"]
        contributions.append(
            dict(
                phase=phase,
                stock=s,
                sector=GROUP[s],
                tickets=int(v["tickets"]),
                turnover=v["turnover"],
                **{k: v[k] for k in FIELDS},
                gross=gross,
                net=gross - v["fee"] - v["impact"] - v["borrow"],
            )
        )
    if not isclose(sum(r["net"] for r in contributions), stats["net_mxn"], abs_tol=0.00001):
        raise ArithmeticError("attribution mismatch")
    tables["contributions"].extend(contributions)
    stats["names_traded"] = sum(r["tickets"] > 0 for r in contributions)
    stats["without_best"] = stats["net_mxn"] - max(0, max(r["net"] for r in contributions))
    stats["profitable_years"] = sum(v > 0 for v in annual.values())
    stats["years"] = len(annual)
    for case, c in [
        ("Base", cost),
        ("Without costs", Costs(0, 0, 0, 0)),
        ("Commission only", Costs(cost.commission_bp, cost.minimum, 0, 0, cost.vat_pct)),
        ("No minimum", replace(cost, minimum=0)),
        ("No borrow", replace(cost, borrow_pct=0)),
        ("Wide execution and tax", Costs(10, 60, 20, 20, 16, 10)),
    ]:
        value = fixed(result, case, c)
        if case == "Base":
            if not isclose(value["net"], stats["net_mxn"], abs_tol=1e-5):
                raise ArithmeticError("independent fee reprice mismatch")
            stats["minimum_tickets"] = value["minimum_tickets"]
            stats["break_even_bp"] = value["break_even_all_in_bp"]
            stats["actual_bp"] = (
                stats["cost_mxn"] / value["turn"] * 10000 if value["turn"] else None
            )
        tables["repricing"].append(value)
    return stats


def evidence(tables):
    s = tables["summary"][-1]
    stress = next(
        v
        for v in tables["scenarios"]
        if v["phase"] == s["phase"] and v["case"] == "Wide execution and tax"
    )
    tests = {
        "Evaluation available": s["phase"] == "evaluation",
        "At least 52 rebalances": s["rebalance"] >= 52,
        "Net profit": s["net_mxn"] > 0,
        "Positive excluding top stock": s["without_best"] > 0,
        "Positive lower resampled bound": (s["lo"] or 0) > 0,
        "Profit under execution stress": (stress["net_mxn"] or 0) > 0,
        "No halt or missing fills": not s["halt"] and not s["unfilled"] and not s["stale_days"],
        "Realized beta below 0.10 in magnitude": s["invested_beta"] is not None
        and abs(s["invested_beta"]) < 0.10,
    }
    return {
        "status": "PAPER_REVIEW" if all(tests.values()) else "NO_GO",
        "checks": tests,
        "live_routing": False,
        "locates_confirmed": False,
    }


def study(u, cutoff, rule, cost):
    tables = {
        k: []
        for k in (
            "summary",
            "daily",
            "fills",
            "decisions",
            "signals",
            "holdings",
            "contributions",
            "annual",
            "scenarios",
            "repricing",
            "diagnostics",
            "quality",
            "universe",
            "shadow",
        )
    }
    m = u.market
    tables["quality"] = [r for r in m.issues if r["date"] <= cutoff]
    for s in STOCKS:
        valid = [d for d in m.bars[s] if d <= cutoff]
        tables["universe"].append(
            {
                "stock": s,
                "sector": GROUP[s],
                "first": min(valid, default=None),
                "last": max(valid, default=None),
                "valid": len(valid),
                "payout_dates": sum(d <= cutoff for d in m.dividends[s]),
            }
        )
    latest = None
    for w in WINDOWS:
        if w[1] > cutoff:
            break
        latest = run(u, w, cutoff, rule, cost)
        for k in ("daily", "fills", "decisions", "signals", "holdings"):
            tables[k].extend(latest[k])
        stats = aggregate(latest, rule, cost, tables)
        ic = information(u, latest, rule)
        tables["diagnostics"].extend(ic)
        stats["mean_rank_ic"] = fmean(r["spearman"] for r in ic) if ic else None
        stats["ic_observations"] = len(ic)
        tables["summary"].append(stats)
        for case, r, c in [("Base", rule, cost), *scenarios(rule, cost)]:
            try:
                result = latest if case == "Base" else run(u, w, cutoff, r, c, False)
                alt = dict(status="ok", **summarize(result, r))
                if case == "Without drawdown stop":
                    tables["shadow"].extend(result["daily"])
            except Insolvent as exc:
                alt = {"status": str(exc), "phase": w[0], "net_mxn": None, "return_pct": None}
            tables["scenarios"].append(
                dict(
                    case=case,
                    **alt,
                    **asdict(c),
                    **{k: v for k, v in asdict(r).items() if k != "capital"},
                )
            )
    return tables, latest
