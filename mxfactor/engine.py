"""Daily self-financing book. Only a previously queued ticket can trade at an open."""

from dataclasses import asdict, dataclass
from datetime import date
from math import isclose, isfinite

from .data import GROUP, INDEX, STOCKS
from .model import STYLES, allocate, exposures

WINDOWS = (
    ("development", date(2019, 1, 1), date(2021, 12, 31)),
    ("validation", date(2022, 1, 1), date(2023, 12, 31)),
    ("evaluation", date(2024, 1, 1), None),
)


class Insolvent(ArithmeticError):
    """Portfolio ran out of equity. No further allocation is meaningful."""


@dataclass(frozen=True)
class Rule:
    capital: float = 1_000_000
    horizon: int = 5
    frequency: int = 5
    delay: int = 1
    inertia: float = 0.65
    gross: float = 0.8
    max_dd: float = 0.12
    styles: bool = True
    gate: bool = False
    direction: int = 1
    denied: tuple = ()

    def __post_init__(self):
        if (
            not 50_000 <= self.capital <= 100_000_000
            or not 2 <= self.horizon <= 21
            or not 3 <= self.frequency <= 42
            or self.delay not in (1, 2)
            or not 0 <= self.inertia <= 10
            or not 0.05 <= self.gross <= 1.0
            or not 0.01 <= self.max_dd <= 1
            or self.direction not in (1, -1)
            or set(self.denied) - set(STOCKS)
        ):
            raise ValueError("invalid portfolio rule")


@dataclass(frozen=True)
class Costs:
    commission_bp: float = 10.0
    minimum: float = 60.0
    impact_bp: float = 8.0
    borrow_pct: float = 8.0
    vat_pct: float = 0.0
    long_tax_pct: float = 0.0

    def __post_init__(self):
        for k, v in asdict(self).items():
            limit = 10_000 if k == "minimum" else 100 if k.endswith("_pct") else 500
            if not 0 <= v <= limit:
                raise ValueError("invalid cost parameter " + k)

    def charge(self, delta, px):
        if not delta:
            return 0.0, 0.0
        gross = abs(delta) * px
        slip = gross * self.impact_bp / 10000
        fee = max(
            self.minimum, (gross + (slip if delta > 0 else -slip)) * self.commission_bp / 10000
        )
        return fee * (1 + self.vat_pct / 100), slip

    def borrow(self, short, days):
        return short * days * 1.05 * self.borrow_pct / 36000


def tickets(q, target):
    """Separate an inventory close from a new position that crosses zero."""
    if q * target < 0:
        return (-q, target)
    return (target - q,) if q != target else ()


def tag(q, d):
    return ("cover" if q < 0 else "buy") if d > 0 else ("sell" if q > 0 else "short")


def weights(q, marks, nav):
    return {s: v * marks[s] / nav for s, v in q.items() if v}


def reserve(q, marks, costs):
    a, b = 0.0, 0.0
    for s, n in q.items():
        fee, slip = costs.charge(-n, marks[s])
        a += fee
        b += slip
    return a, b


def costs_plan(q, target, marks, cost):
    est = 0.0
    for s in sorted(q.keys() | target.keys()):
        for n in tickets(q.get(s, 0), target.get(s, 0)):
            est += sum(cost.charge(n, marks[s]))
    return est


def run(universe, window, cutoff, rule=Rule(), cost=Costs(), detail=True):
    phase, first, last = window
    m = universe.market
    i0 = (
        universe.indices[first]
        if first in universe.indices
        else next(i for i, d in enumerate(m.days) if d >= first)
    )
    nav = peak = rule.capital
    q, marks, load = {}, {}, {}
    pending = None
    halted, halt_reason = False, ""
    daily, fills, holdings, decisions, signals = [], [], [], [], []
    last_date = None
    for i in range(i0, len(m.days)):
        d = m.days[i]
        if d > cutoff or last and d > last:
            break
        wind = bool(last and d >= date(last.year, 12, 15))
        gap = (d - last_date).days if last_date else 0
        before = nav
        plan = pending if pending and pending["due"] <= i else None
        if plan:
            pending = None
        cancelled = bool(wind and plan and plan["target"])
        if cancelled:
            # Cancel scheduled entries at the calendar boundary. Wind-down
            # instructions are issued at today's close for the following open.
            plan = None
        goal = plan["target"] if plan else q
        # No forward fill at the open. Simulate each leg separately, including partial baskets.
        movement = distributions = fee = impact = carry = turnover = long_cash = short_cash = 0.0
        missed = stale = count = 0
        nextq, nextmarks = {}, {}
        touched = sorted(set(q) | set(goal))
        for s in touched:
            prev, wanted = q.get(s, 0), goal.get(s, 0)
            old = marks.get(s, 0.0)
            bar = m.bars[s].get(d)
            pay = m.dividends[s].get(d, 0.0)
            cash = prev * pay
            long_cash += max(cash, 0.0)
            short_cash += min(cash, 0.0)
            income = cash * (1 - cost.long_tax_pct / 100) if cash > 0 else cash
            borrow = cost.borrow(max(0, -prev * old), gap)
            close = bar.close if bar else max(0.0, old - pay)
            if prev and not bar:
                stale += 1
            new = prev
            commission = slippage = 0.0
            if prev != wanted:
                if not bar:
                    missed += 1
                    if detail:
                        fills.append(
                            {
                                "phase": phase,
                                "signal": plan["date"],
                                "date": d,
                                "stock": s,
                                "side": "unfilled",
                                "old": prev,
                                "change": 0,
                                "shares": prev,
                                "requested": wanted,
                                "reason": plan["reason"],
                                "open": None,
                                "executed": None,
                                "notional": 0.0,
                                "fee": 0.0,
                                "impact": 0.0,
                            }
                        )
                else:
                    for n in tickets(prev, wanted):
                        a, b = cost.charge(n, bar.open)
                        if detail:
                            fills.append(
                                {
                                    "phase": phase,
                                    "signal": plan["date"],
                                    "date": d,
                                    "stock": s,
                                    "side": tag(new, n),
                                    "old": new,
                                    "change": n,
                                    "shares": new + n,
                                    "requested": wanted,
                                    "reason": plan["reason"],
                                    "open": bar.open,
                                    "executed": bar.open + b / n,
                                    "notional": abs(n) * bar.open,
                                    "fee": a,
                                    "impact": b,
                                }
                            )
                        new += n
                        turnover += abs(n) * bar.open
                        commission += a
                        slippage += b
                        count += 1
            # Previous holdings earn the overnight move. Only actual fills earn intraday changes.
            pnl = prev * (close - old) + ((new - prev) * (close - bar.open) if bar else 0.0)
            movement += pnl
            fee += commission
            impact += slippage
            carry += borrow
            distributions += income
            if new:
                nextq[s] = new
                nextmarks[s] = close
            if detail:
                holdings.append(
                    {
                        "phase": phase,
                        "date": d,
                        "stock": s,
                        "sector": GROUP[s],
                        "old": prev,
                        "shares": new,
                        "close": close if bar or prev else None,
                        "stale": not bool(bar),
                        "value": new * close,
                        "price": pnl,
                        "dividend": income,
                        "borrow": borrow,
                        "fee": commission,
                        "impact": slippage,
                        "net": pnl + income - commission - slippage - borrow,
                    }
                )
        q, marks = nextq, nextmarks
        if plan:
            load = {s: plan["load"].get(s, load.get(s, {})) for s in q}
        nav += movement + distributions - fee - impact - carry
        if not isfinite(nav):
            raise ArithmeticError("nonfinite portfolio")
        if nav <= 0:
            raise Insolvent(f"capital exhausted on {d}")
        peak = max(peak, nav)
        held = weights(q, marks, nav)
        ex = exposures(held, load)
        if (1 - nav / peak) >= rule.max_dd and not halted:
            halted, halt_reason = True, "drawdown"
        if stale and daily and daily[-1]["stale"] and not halted:
            halted, halt_reason = True, "repeated_missing"
        hard = (
            ex["gross"] > 1.05
            or abs(ex["net"]) > 0.10
            or ex["sector"] > 0.08
            or ex["largest"] > 0.115
            or abs(ex["beta"]) > 0.12
        )
        reason = (
            halt_reason
            if halted
            else "wind_down"
            if wind
            else "missing"
            if missed or stale
            else "risk"
            if hard
            else ""
        )
        if reason:
            pending = None
        scheduled = (i - i0) % rule.frequency == 0
        if (reason and q) or (not reason and scheduled):
            stocks, skipped = universe.at(i, rule.horizon) if not reason else ({}, {})
            if reason:
                target, loading, continuous = {}, {}, {}
            else:
                target, loading, continuous, reason = allocate(stocks, held, nav, rule)
            px = {**marks, **{s: t.price for s, t in stocks.items()}}
            tw = weights(target, px, nav)
            exante = exposures(tw, loading)
            ce = exposures(continuous, loading)
            # Exploratory gate. Compare one-quarter of the clipped shock with
            # the incremental cost of changing baskets versus going flat now.
            value = sum(tw[s] * stocks[s].score * stocks[s].sigma for s in tw)
            value *= 0.25 * nav * rule.direction * rule.horizon**0.5
            hurdle = (
                costs_plan(q, target, px, cost)
                + sum(reserve(target, px, cost))
                - sum(reserve(q, px, cost))
                + cost.borrow(sum(-v * nav for v in tw.values() if v < 0), rule.frequency * 1.5)
            )
            if rule.gate and reason == "rebalance" and value <= hurdle:
                target, tw, loading, reason = {}, {}, {}, "cost_gate"
                exante = exposures({}, {})
            # Fail closed on unusual lot-size distortion or excessive assumed entry risk.
            if (
                abs(exante["net"]) > 0.01
                or abs(exante["beta"]) > 0.015
                or exante["sector"] > 0.01
                or (rule.styles and max(abs(exante[f]) for f in STYLES) > 0.02)
            ):
                target, tw, loading, reason = {}, {}, {}, "rounding"
                exante = exposures({}, {})
            delay = rule.delay if reason == "rebalance" else 1
            predicted = costs_plan(q, target, px, cost)
            record = dict(
                phase=phase,
                date=d,
                reason=reason,
                eligible=len(stocks),
                slots=len(target),
                changes=sum(q.get(s, 0) != target.get(s, 0) for s in set(q) | set(target)),
                estimated_trade_cost=predicted,
                reversion_proxy=value,
                hurdle=hurdle,
                signal_end=d,
                lag=delay,
                fit_end=m.days[i - rule.horizon] if stocks else None,
                max_constraint_error=max(
                    abs(ce[k]) for k in ("net", "beta", "sector", *(STYLES if rule.styles else ()))
                ),
                **exante,
            )
            decisions.append(record)
            if detail and stocks:
                for s in STOCKS:
                    rec = {
                        "phase": phase,
                        "date": d,
                        "stock": s,
                        "sector": GROUP[s],
                        "status": skipped.get(s, "eligible" if s in loading else "excluded"),
                        "old": q.get(s, 0),
                        "target": target.get(s, 0),
                        "weight": tw.get(s, 0.0),
                        "continuous": continuous.get(s, 0.0),
                    }
                    if s in stocks:
                        obj = stocks[s]
                        rec.update(
                            close=obj.price,
                            score=obj.score,
                            adv=obj.adv,
                            n=obj.n,
                            alpha=obj.alpha,
                            risk=obj.sigma,
                            market_beta=obj.beta,
                            **loading.get(s, {}),
                        )
                    signals.append(rec)
            pending = {
                "date": d,
                "due": i + delay,
                "reason": reason,
                "target": target,
                "load": loading,
                "prices": px,
                "estimated_trade_cost": predicted,
            }
        elif reason and not q:
            pending = None
        rf, ri = reserve(q, marks, cost)
        liquid = nav - rf - ri
        ipc = m.bars[INDEX][d].close / m.bars[INDEX][m.days[i - 1]].close - 1
        daily.append(
            dict(
                phase=phase,
                date=d,
                nav=nav,
                liquid=liquid,
                ret=nav / before - 1,
                ipc=ipc,
                price=movement,
                long_cash=long_cash,
                short_cash=short_cash,
                dividend=distributions,
                fee=fee,
                impact=impact,
                borrow=carry,
                exit_fee=rf,
                exit_impact=ri,
                turnover=turnover,
                pnl=nav - before,
                tickets=count,
                positions=len(q),
                missed=missed,
                stale=stale,
                calendar_cancel=cancelled,
                halted=halted,
                guard=halt_reason,
                **ex,
            )
        )
        last_date = d
    if not daily:
        raise ValueError("empty portfolio window")
    if not isclose(sum(r["pnl"] for r in daily), nav - rule.capital, abs_tol=1e-5):
        raise ArithmeticError("ledger reconciliation failed")
    return {
        "phase": phase,
        "daily": daily,
        "fills": fills,
        "holdings": holdings,
        "decisions": decisions,
        "signals": signals,
        "inventory": q,
        "marks": marks,
        "pending": pending,
    }
