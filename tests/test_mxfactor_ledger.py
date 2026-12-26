"""Audit the baseline from signed cash flows and raw vendor JSON, without simulator imports."""

import csv
import json
import unittest
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from zipfile import ZipFile
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]


def table(name):
    with (ROOT / "reports/mxfactor" / (name + ".csv")).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def day(stamp):
    return datetime.fromtimestamp(stamp, ZoneInfo("America/Mexico_City")).date().isoformat()


@unittest.skipUnless(
    (ROOT / "data/mxfactor/market.zip").is_file()
    and (ROOT / "reports/mxfactor/manifest.json").is_file(),
    "Run the reference refresh and build first",
)
class Audit(unittest.TestCase):
    def test_raw_market_to_every_cash_balance(self):
        quotes, dividends = defaultdict(dict), defaultdict(float)
        with ZipFile(ROOT / "data/mxfactor/market.zip") as z:
            for f in z.namelist():
                if f in ("sources.json", "^MXX.json"):
                    continue
                s = f[:-5]
                r = json.loads(z.read(f))["chart"]["result"][0]
                q = r["indicators"]["quote"][0]
                for j, t in enumerate(r["timestamp"]):
                    op, cl, h, l, v = (q[k][j] for k in ("open", "close", "high", "low", "volume"))
                    if v and None not in (op, cl, h, l) and l <= op <= h and l <= cl <= h:
                        quotes[s][day(t)] = op, cl
                for event in r.get("events", {}).get("dividends", {}).values():
                    dividends[s, day(event["date"])] += event["amount"]
        orders = defaultdict(list)
        for order in table("fills"):
            orders[order["date"]].append(order)
        ledger = table("daily")
        seen = 0
        for period in table("summary"):
            phase = period["phase"]
            cash = 1_000_000.0
            qty, marks = defaultdict(int), {}
            prev = None
            for row in ledger:
                if row["phase"] != phase:
                    continue
                d = row["date"]
                dist = sum(n * dividends[s, d] for s, n in qty.items())
                elapsed = (date.fromisoformat(d) - date.fromisoformat(prev)).days if prev else 0
                carry = (
                    sum(abs(n) * marks[s] for s, n in qty.items() if n < 0) * elapsed * 0.084 / 360
                )
                self.assertAlmostEqual(dist, float(row["dividend"]), places=6)
                self.assertAlmostEqual(carry, float(row["borrow"]), places=6)
                cash += dist - carry
                for order in orders[d]:
                    s = order["stock"]
                    self.assertEqual(order["signal"], prev)
                    self.assertEqual(int(order["old"]), qty[s])
                    if not int(order["change"]):
                        self.assertNotIn(d, quotes[s])
                        continue
                    units = int(order["change"])
                    op = quotes[s][d][0]
                    self.assertEqual(float(order["open"]), op)
                    executed = op * (1.0008 if units > 0 else 0.9992)
                    fee = max(60, 0.001 * abs(units) * executed)
                    self.assertAlmostEqual(executed, float(order["executed"]), places=6)
                    self.assertAlmostEqual(fee, float(order["fee"]), places=6)
                    cash -= units * executed + fee
                    qty[s] += units
                    seen += 1
                    self.assertEqual(qty[s], int(order["shares"]))
                for s, n in qty.items():
                    if n:
                        marks[s] = quotes[s][d][1] if d in quotes[s] else marks[s] - dividends[s, d]
                equity = cash + sum(n * marks[s] for s, n in qty.items() if n)
                self.assertAlmostEqual(equity, float(row["nav"]), places=5, msg=d)
                prev = d
            self.assertFalse(any(qty.values()))
            self.assertAlmostEqual(cash - 1e6, float(period["net_mxn"]), places=5)
            for name in ("contributions", "annual"):
                total = sum(float(r["net"]) for r in table(name) if r["phase"] == phase)
                self.assertAlmostEqual(total, cash - 1e6, places=5)
        self.assertEqual(seen, 5159)

    def test_public_report_and_exposures(self):
        latest = table("summary")[-1]
        self.assertEqual(latest["halt"], "2025-01-24")
        self.assertAlmostEqual(float(latest["net_mxn"]), -122283.33, places=2)
        self.assertEqual(int(latest["minimum_tickets"]), 2105)
        self.assertEqual(len(table("scenarios")), 54)
        for r in table("decisions"):
            self.assertLess(float(r["max_constraint_error"]), 1e-8)
            self.assertLess(abs(float(r["beta"])), 0.015)
            self.assertLess(abs(float(r["net"])), 0.01)
        self.assertEqual(len(table("daily")), 2008)


if __name__ == "__main__":
    unittest.main()
