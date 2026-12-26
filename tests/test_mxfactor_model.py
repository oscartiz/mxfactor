"""Independent mathematical checks on synthetic Mexican equity portfolios."""

import unittest
from datetime import date, timedelta
from math import exp, log, sqrt
from random import Random
from types import SimpleNamespace

from mxfactor.data import GROUP, INDEX, STOCKS
from mxfactor.market import Bar, Market
from mxfactor.model import Stock, Universe, allocate, exposures, fit, project


def history():
    dates = (date(2024, 1, 2) + timedelta(days=i) for i in range(220))
    days = [d for d in dates if d.weekday() < 5]
    ix, px = {}, {}
    x, y = log(50000.0), log(100.0)
    for i, d in enumerate(days):
        if i:
            # The noise is orthogonal to the constant and market over each
            # triplet. Five positive residuals then form the reversal signal.
            ret = (0.01, -0.01, 0.0)[(i - 1) % 3]
            noise = (0.006, 0.006, -0.012)[(i - 1) % 3] if i <= 126 else 0.004
            x += ret
            y += 0.0003 + 1.25 * ret + noise
        ix[d] = Bar(exp(x), exp(x), 1)
        px[d] = y
    logs = {s: px.copy() for s in STOCKS}
    bars = {s: {d: Bar(exp(v), exp(v), 500_000) for d, v in px.items()} for s in STOCKS}
    bars[INDEX] = ix
    return Market(days, bars, {}, logs, [], {})


class PointInTimeTests(unittest.TestCase):
    def test_signal_excludes_shock_from_fit_and_future_from_all_features(self):
        m = history()
        u = Universe(m)
        self.assertEqual(u.feature("AC", 130, 5), (None, "history"))
        original, skipped = u.at(131, 5)
        self.assertFalse(skipped)
        s = original["AC"]
        sigma = sqrt(42 * (2 * 0.006**2 + 0.012**2) / 124)
        self.assertEqual(s.n, 126)
        self.assertAlmostEqual(s.alpha, 0.0003)
        self.assertAlmostEqual(s.beta, 1.25)
        self.assertAlmostEqual(s.sigma, sigma)
        self.assertAlmostEqual(s.score, -0.020 / (sqrt(5) * sigma))
        self.assertAlmostEqual(s.momentum, 0.0003 * 105)
        for d in m.days[132:]:
            m.logs["AC"][d] += 0.9
            m.bars["AC"][d] = Bar(1, 1, 1)
            m.bars[INDEX][d] = Bar(999, 999, 1)
        # Rebuild so the comparison cannot pass because of a cached feature.
        self.assertEqual(Universe(m).at(131, 5), (original, skipped))

    def test_missing_quotes_do_not_form_returns_across_gaps(self):
        m = history()
        for i in range(10, 26, 2):
            del m.logs["AC"][m.days[i]]
            del m.bars["AC"][m.days[i]]
        stock, _ = Universe(m).feature("AC", 131, 5)
        self.assertEqual(stock.n, 110)
        del m.logs["AC"][m.days[29]]
        del m.bars["AC"][m.days[29]]
        self.assertEqual(Universe(m).feature("AC", 131, 5), (None, "coverage"))
        del m.logs["GCC"][m.days[129]]
        del m.bars["GCC"][m.days[129]]
        self.assertEqual(Universe(m).feature("GCC", 131, 5), (None, "missing_signal"))

    def test_degenerate_index_cannot_define_beta(self):
        with self.assertRaises(ValueError):
            fit([0.001] * 126, [0.002, -0.002] * 63)


def basket():
    rng = Random(795)
    return {
        s: Stock(
            s,
            GROUP[s],
            rng.uniform(8, 300),
            rng.uniform(11e6, 95e6),
            rng.uniform(0.3, 1.7),
            rng.uniform(0.008, 0.023),
            rng.uniform(-0.3, 0.3),
            rng.uniform(-2.0, 2.0),
            126,
            0.0002,
        )
        for s in STOCKS
    }


def rule(denied=()):
    return SimpleNamespace(gross=0.8, styles=True, inertia=0.65, direction=1, denied=denied)


class PortfolioTests(unittest.TestCase):
    def test_weighted_projection_with_dependent_rows(self):
        # Feasible portfolios are c * (1, -2, 1). Minimizing the scalar
        # quadratic error gives c=(1+8+16)/(1+8+4) independently of the solver.
        rows = [[1, 1, 1], [0, 1, 2], [1, 3, 5], [0, 0, 0]]
        w, rank = project([1, -2, 4], rows, [1, 2, 4])
        self.assertEqual(rank, 2)
        for actual, expected in zip(w, (25 / 13, -50 / 13, 25 / 13)):
            self.assertAlmostEqual(actual, expected, places=12)

    def test_exposures_caps_and_whole_share_error(self):
        stocks = basket()
        for equity in (1_000_000, 30_000_000):
            with self.subTest(equity=equity):
                shares, load, w, status = allocate(stocks, {"AC": 0.03}, equity, rule())
                self.assertEqual(status, "rebalance")
                self.assertGreater(sum(map(abs, w.values())), 0.01)
                self.assertLessEqual(sum(map(abs, w.values())), 0.8 + 1e-12)
                for group in set(GROUP.values()):
                    self.assertAlmostEqual(sum(x for s, x in w.items() if GROUP[s] == group), 0.0)
                # Raw style characteristics have the same neutral subspace as
                # standardized ones once total dollars sum to zero.
                for factor in (
                    lambda t: t.beta,
                    lambda t: t.momentum,
                    lambda t: log(t.sigma),
                    lambda t: log(t.adv),
                ):
                    self.assertAlmostEqual(sum(x * factor(stocks[s]) for s, x in w.items()), 0.0)
                for s, v in w.items():
                    self.assertLessEqual(abs(v), min(0.07, 0.005 * stocks[s].adv / equity) + 1e-12)
                    self.assertEqual(shares.get(s, 0), int(v * equity / stocks[s].price))
                rounded = {s: q * stocks[s].price / equity for s, q in shares.items()}
                actual = exposures(rounded, load)
                for f in ("beta", "momentum", "volatility", "liquidity"):
                    bound = sum(abs(load[s][f]) * stocks[s].price / equity for s in w)
                    self.assertLessEqual(abs(actual[f]), bound + 1e-12)
                if equity == 30_000_000:
                    self.assertAlmostEqual(
                        max(abs(v) * equity / stocks[s].adv for s, v in w.items()), 0.005
                    )

    def test_denied_short_reoptimizes_remaining_basket(self):
        stocks = basket()
        shares, _, _, _ = allocate(stocks, {}, 1_000_000, rule())
        denied = min(shares, key=shares.get)
        self.assertLess(shares[denied], 0)
        target, load, w, status = allocate(stocks, {}, 1_000_000, rule((denied,)))
        self.assertEqual(status, "rebalance")
        self.assertTrue(target)
        self.assertGreaterEqual(target.get(denied, 0), 0)
        new = exposures(w, load)
        for key in ("net", "sector", "beta", "momentum", "volatility", "liquidity"):
            self.assertAlmostEqual(new[key], 0.0, places=10)
        self.assertFalse(allocate(stocks, {}, 1_000_000, rule(STOCKS))[0])


if __name__ == "__main__":
    unittest.main()
