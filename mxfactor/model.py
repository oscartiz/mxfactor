"""Past-only exposures and constrained, turnover-aware portfolio construction."""

import itertools
from dataclasses import dataclass
from math import isfinite, log, sqrt
from statistics import fmean, median

from .data import GROUP, INDEX, STOCKS

STYLES = ("momentum", "volatility", "liquidity")


@dataclass(frozen=True)
class Stock:
    name: str
    sector: str
    price: float
    adv: float
    beta: float
    sigma: float
    momentum: float
    score: float
    n: int
    alpha: float


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def fit(x, y):
    """Intercept, IPC beta and residual standard error, in daily log returns."""
    mx, my = fmean(x), fmean(y)
    dx, dy = [v - mx for v in x], [v - my for v in y]
    xx = dot(dx, dx)
    if xx < 1e-10:
        raise ValueError("degenerate market")
    beta = dot(dx, dy) / xx
    sigma = sqrt(sum((v - beta * u) ** 2 for u, v in zip(dx, dy)) / (len(y) - 2))
    return my - beta * mx, beta, sigma


class Universe:
    def __init__(self, market):
        self.market = market
        self.cache = {}
        d = market.days
        self.index = [log(market.bars[INDEX][t].close) for t in d]
        self.indices = {t: i for i, t in enumerate(d)}
        self.x = [0.0] + [b - a for a, b in zip(self.index, self.index[1:])]
        self.logs = {s: [market.logs[s].get(t) for t in d] for s in STOCKS}
        self.r = {
            s: [None]
            + [None if a is None or b is None else b - a for a, b in itertools.pairwise(y)]
            for s, y in self.logs.items()
        }

    def at(self, i, horizon):
        if (i, horizon) not in self.cache:
            stocks, skipped = {}, {}
            for s in STOCKS:
                obj, reason = self.feature(s, i, horizon)
                if obj:
                    stocks[s] = obj
                else:
                    skipped[s] = reason
            self.cache[i, horizon] = stocks, skipped
        return self.cache[i, horizon]

    def feature(self, name, i, horizon):
        m, y, r = self.market, self.logs[name], self.r[name]
        end = i - horizon
        if end < 126 or y[i - 126] is None or y[i - 21] is None:
            return None, "history"
        shock = r[end + 1 : i + 1]
        if None in shock:
            return None, "missing_signal"
        if max(map(abs, shock)) > 0.12:
            return None, "jump"
        bars = m.bars[name]
        turnover = [bars[d].volume * bars[d].close for d in m.days[i - 19 : i + 1] if d in bars]
        if len(turnover) < 19 or median(turnover) < 10_000_000:
            return None, "liquidity"
        good = [j for j in range(end - 125, end + 1) if r[j] is not None]
        if len(good) < 110:
            return None, "coverage"
        alpha, beta, sigma = fit([self.x[j] for j in good], [r[j] for j in good])
        if sigma < 0.004 or sigma > 0.065 or not -0.5 <= beta <= 2.5:
            return None, "risk"
        excess = sum(shock) - horizon * alpha - beta * (self.index[i] - self.index[end])
        z = excess / (sigma * sqrt(horizon))
        return Stock(
            name,
            GROUP[name],
            bars[m.days[i]].close,
            median(turnover),
            beta,
            sigma,
            y[i - 21] - y[i - 126],
            -max(-3.0, min(3.0, z)),
            len(good),
            alpha,
        ), ""


def standardize(values):
    center = fmean(values)
    std = sqrt(fmean((v - center) ** 2 for v in values))
    return [(v - center) / std for v in values] if std > 1e-10 else [0.0] * len(values)


def factors(stocks, style=True):
    """Rows times weights measure dollar, sector, market and style exposures."""
    rows = {
        "sector_" + g: [float(s.sector == g) for s in stocks]
        for g in sorted({s.sector for s in stocks})
    }
    rows["beta"] = [s.beta for s in stocks]
    if style:
        rows["momentum"] = standardize([s.momentum for s in stocks])
        rows["volatility"] = standardize([log(s.sigma) for s in stocks])
        rows["liquidity"] = standardize([log(s.adv) for s in stocks])
    return rows


def project(target, rows, metric):
    """Minimize diagonal weighted squared error subject to row @ weights = 0.

    Work in square-root metric coordinates. Two Gram-Schmidt passes allow
    redundant constraints and avoid inverting a singular normal matrix.
    """
    root = [sqrt(v) for v in metric]
    p = [t * d for t, d in zip(target, root)]
    basis = []
    for row in rows:
        q = [v / d for v, d in zip(row, root)]
        for _ in range(2):
            for u in basis:
                c = dot(u, q)
                q = [a - c * b for a, b in zip(q, u)]
        norm = sqrt(dot(q, q))
        if norm > 1e-9:
            basis.append([v / norm for v in q])
    for q in basis:
        c = dot(p, q)
        p = [v - c * u for v, u in zip(p, q)]
    out = [v / d for v, d in zip(p, root)]
    if any(not isfinite(v) for v in out) or any(abs(dot(out, row)) > 1e-8 for row in rows):
        raise ArithmeticError("failed neutral projection")
    return out, len(basis)


def exposures(w, load):
    x = {f: sum(v * load.get(s, {}).get(f, 0.0) for s, v in w.items()) for f in ("beta", *STYLES)}
    groups = {}
    for s, v in w.items():
        groups[GROUP[s]] = groups.get(GROUP[s], 0.0) + v
    return dict(
        gross=sum(map(abs, w.values())),
        net=sum(w.values()),
        sector=max(map(abs, groups.values()), default=0.0),
        largest=max(map(abs, w.values()), default=0.0),
        **x,
    )


def allocate(stocks, held, equity, rule):
    """Construct a fresh signed basket. Denied shorts are iteratively set to zero."""
    names = list(stocks)
    excluded = set()
    while True:
        active = [stocks[s] for s in names if s not in excluded]
        if len(active) < 14 or len({s.sector for s in active}) < 4:
            return {}, {}, {}, "breadth"
        allrows = factors(active)
        rows = [v for k, v in allrows.items() if rule.styles or k not in STYLES]
        mid = median(s.sigma for s in active)
        risk = [max(0.5, min(3, (s.sigma / mid) ** 2)) for s in active]
        raw = [rule.direction * s.score / sqrt(r) for s, r in zip(active, risk)]
        denom = sum(map(abs, raw))
        if denom < 1e-9:
            return {}, {}, {}, "zero_signal"
        desired = [rule.gross * v / denom for v in raw]
        prior = [held.get(s.name, 0.0) for s in active]
        # Shrink toward existing weights. A higher weight on low turnover
        # stocks discourages replacing positions that are harder to execute.
        penalty = [rule.inertia * max(0.5, min(2.0, sqrt(50_000_000 / s.adv))) for s in active]
        d = [r + p for r, p in zip(risk, penalty)]
        anchor = [(r * v + p * h) / k for r, p, k, v, h in zip(risk, penalty, d, desired, prior)]
        w, rank = project(anchor, rows, d)
        if len(active) - rank < 4:
            return {}, {}, {}, "rank"
        denied = {s.name for s, v in zip(active, w) if s.name in rule.denied and v < -1e-10}
        if not denied:
            break
        excluded.update(denied)
    gross = sum(map(abs, w))
    scale = min(
        [1.0, rule.gross / max(gross, 1e-12)]
        + [min(0.07, 0.005 * s.adv / equity) / max(abs(v), 1e-12) for s, v in zip(active, w)]
    )
    # Truncate toward zero. No exposure can expand through rounding.
    continuous = {s.name: v * scale for s, v in zip(active, w)}
    target = {s.name: int(continuous[s.name] * equity / s.price) for s in active}
    target = {s: q for s, q in target.items() if q}
    load = {s.name: {f: allrows[f][j] for f in ("beta", *STYLES)} for j, s in enumerate(active)}
    return target, load, continuous, "rebalance"
