"""Integration tests for MXFactor, using its archived snapshot."""

import json
import unittest
from contextlib import redirect_stdout
from datetime import date, datetime
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from mxfactor.__main__ import build, main, paper, verify
from mxfactor.data import CODES, MX, decode, load, refresh
from mxfactor.engine import WINDOWS, Costs, Rule, run, tag, tickets
from mxfactor.model import Universe
from mxfactor.research import fixed, study, summarize

HOME = Path(__file__).resolve().parents[1]
SNAP = HOME / "data/mxfactor/market.zip"
REPORT = HOME / "reports/mxfactor"


@unittest.skipUnless(
    SNAP.is_file() and (REPORT / "manifest.json").is_file(),
    "Run the reference refresh and build first",
)
class PortfolioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load(SNAP)
        cls.u = Universe(cls.m)

    def test_clock_and_units(self):
        fees = Costs()
        self.assertEqual(fees.charge(1, 120.0), (60.0, 0.096))
        self.assertAlmostEqual(fees.charge(-1000, 100.0)[0], 99.92)
        self.assertAlmostEqual(fees.borrow(1e5, 3), 70)
        self.assertEqual(tickets(8, -4), (-8, -4))
        self.assertEqual(tickets(-9, 1), (9, 1))
        self.assertEqual(tag(-5, 5), "cover")
        self.assertEqual(tag(0, -3), "short")
        for v in [-0.1, float("inf"), float("nan")]:
            with self.assertRaises(ValueError):
                Costs(minimum=v)
            with self.assertRaises(ValueError):
                Rule(gross=v)

    def test_historical_scan_matches_following_open(self):
        text = StringIO()
        with redirect_stdout(text):
            main(["scan", "--data", str(SNAP), "--as-of", "2024-01-02"])
        decision = json.loads(text.getvalue())
        self.assertEqual(decision["state"], "HISTORICAL_ONLY")
        self.assertFalse(decision["live_orders"])
        self.assertGreater(len(decision["tickets"]), 15)
        later = run(self.u, WINDOWS[-1], date(2024, 1, 3))
        self.assertEqual(
            [(t["stock"], t["delta"]) for t in decision["tickets"]],
            [(t["stock"], t["change"]) for t in later["fills"]],
        )

    def test_same_prefix_and_exit_cost(self):
        day = date(2024, 5, 10)
        pre = run(self.u, WINDOWS[-1], day)
        full = run(self.u, WINDOWS[-1], self.m.days[-1])
        for k in ["daily", "fills", "decisions", "signals", "holdings"]:
            self.assertEqual(pre[k], [r for r in full[k] if r["date"] <= day])
        s = summarize(pre, Rule())
        self.assertGreater(s["open_positions"], 0)
        self.assertAlmostEqual(fixed(pre, "Base", Costs())["net"], s["net_mxn"])
        self.assertLess(pre["daily"][-1]["liquid"], pre["daily"][-1]["nav"])
        self.assertEqual(full["daily"][-1]["guard"], "drawdown")
        self.assertFalse(full["inventory"])
        self.assertEqual(paper(self.u, full, Costs(), Rule())["state"], "HALT")

    def test_snapshot_staleness_and_cutoff(self):
        d = date(2024, 1, 2)
        m = load(SNAP)
        m.days = [k for k in m.days if k <= d]
        u = Universe(m)
        book = run(u, WINDOWS[-1], d)
        for hour, state in ((6, "LOCATE_REQUIRED"), (7, "HISTORICAL_ONLY")):
            clock = datetime(2024, 1, 3, hour, tzinfo=MX)
            self.assertEqual(paper(u, book, Costs(), Rule(), clock)["state"], state)

    def test_stale_ex_dividend_and_deferred_close(self):
        m = load(SNAP)
        u = Universe(m)
        r = run(u, WINDOWS[-1], date(2024, 1, 3))
        self.assertIn("AC", r["inventory"])
        date4 = date(2024, 1, 4)
        del m.bars["AC"][date4]
        m.dividends["AC"][date4] = 2.0
        out = run(u, WINDOWS[-1], date(2024, 1, 5))
        (row,) = [x for x in out["holdings"] if x["date"] == date4 and x["stock"] == "AC"]
        self.assertTrue(row["stale"])
        self.assertAlmostEqual(row["price"] + row["dividend"], 0.0)
        self.assertEqual(out["decisions"][-1]["reason"], "missing")
        self.assertFalse(out["inventory"])
        self.assertFalse(any(t["date"] == date4 for t in out["fills"]))

    def test_calendar_cancel_and_causal_wind_down(self):
        x = run(self.u, WINDOWS[1], date(2023, 12, 20), Rule(frequency=3), Costs(0, 0, 0, 0))
        self.assertTrue(any(r["calendar_cancel"] for r in x["daily"]))
        self.assertFalse(any(r["date"] == date(2023, 12, 15) for r in x["fills"]))
        self.assertEqual(x["fills"][-1]["reason"], "wind_down")
        self.assertFalse(x["inventory"])

    def test_short_blocks_and_fee_gate(self):
        base = run(self.u, WINDOWS[-1], date(2024, 1, 3))
        short = next(k for k, v in base["inventory"].items() if v < 0)
        test = run(self.u, WINDOWS[-1], date(2024, 1, 3), Rule(denied=(short,)))
        self.assertGreaterEqual(test["inventory"].get(short, 0), 0)
        high = run(self.u, WINDOWS[-1], date(2024, 1, 3), Rule(gate=True), Costs(minimum=5000))
        self.assertFalse(high["inventory"])
        self.assertEqual(high["decisions"][0]["reason"], "cost_gate")

    def test_stress_exhaustion_does_not_erase_baseline(self):
        with patch(
            "mxfactor.research.scenarios",
            return_value=[("Uncapped", Rule(max_dd=1), Costs(minimum=1000))],
        ):
            tables, _ = study(self.u, date(2023, 12, 29), Rule(), Costs(minimum=1000))
        self.assertEqual(len(tables["summary"]), 2)
        self.assertTrue(any("capital exhausted" in r["status"] for r in tables["scenarios"]))

    def test_identity_and_snapshot_digest(self):
        with ZipFile(SNAP) as z:
            raw = {s: z.read(s + ".json") for s in CODES}
            inf = json.loads(z.read("sources.json"))
        inf["sha256"]["AC"] = "altered"
        with self.assertRaises(ValueError):
            decode(raw, inf)
        with self.assertRaises(FileExistsError):
            refresh(SNAP)

    def test_report_write_guard_and_early_cutoff(self):
        verify(REPORT, SNAP)
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            day = date(2019, 1, 2)
            stats, gate = build(self.u, SNAP, out, day, Rule(), Costs())
            self.assertEqual(len(stats), 1)
            self.assertEqual(gate["status"], "NO_GO")
            self.assertEqual(stats[0]["tickets"], 0)
            verify(out, SNAP)
            (out / "index.html").write_text("manual change")
            with self.assertRaises(ValueError):
                build(self.u, SNAP, out, day, Rule(), Costs())
            self.assertEqual((out / "index.html").read_text(), "manual change")


if __name__ == "__main__":
    unittest.main()
