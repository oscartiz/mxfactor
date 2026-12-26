"""Offline end-to-end checks. All prices, volumes and dividends are synthetic."""

import csv
import json
import unittest
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta
from io import StringIO
from math import exp
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from mxfactor.__main__ import main, verify
from mxfactor.data import CODES, INDEX, MX, load, refresh


def synthetic_reader(through):
    """Produce local chart responses for the full universe with correlated returns."""
    start = date(2018, 1, 2)
    dates = (start + timedelta(days=i) for i in range((through - start).days + 1))
    days = [d for d in dates if d.weekday() < 5 and (d.month, d.day) != (1, 1)]
    stamps = [int(datetime(d.year, d.month, d.day, 12, tzinfo=MX).timestamp()) for d in days]
    rng = Random(391)
    market = [rng.gauss(0, 0.008) for _ in days]
    ex = days.index(date(2019, 1, 4))

    def reader(symbol, cutoff):
        if cutoff != through:
            raise ValueError("unexpected snapshot cutoff")
        j = CODES.index(symbol)
        rng = Random(173 + j)
        quote = {k: [] for k in ("open", "high", "low", "close", "volume")}
        prev = 50000 if symbol == INDEX else 70 + 2 * j
        dividend = 0.5 if symbol != INDEX else 0
        for i, move in enumerate(market):
            if i == ex:
                prev -= dividend
            op = round(prev * exp(rng.gauss(0, 0.002)), 2)
            shock = move if symbol == INDEX else (0.7 + j / 60) * move + rng.gauss(0, 0.012)
            close = round(prev * exp(shock), 2)
            values = (
                op,
                max(op, close) + 0.1,
                min(op, close) - 0.1,
                close,
                rng.randint(500_000, 900_000),
            )
            for column, value in zip(quote.values(), values):
                column.append(value)
            prev = close
        prices = quote["close"]
        factor = 1 - dividend / prices[ex - 1]
        adjusted = [p * factor for p in prices[:ex]] + prices[ex:]
        result = {
            "meta": {
                "symbol": symbol if symbol == INDEX else symbol + ".MX",
                "currency": "MXN",
                "exchangeTimezoneName": "America/Mexico_City",
                "dataGranularity": "1d",
            },
            "timestamp": stamps,
            "indicators": {"quote": [quote], "adjclose": [{"adjclose": adjusted}]},
        }
        if dividend:
            result["events"] = {
                "dividends": {str(stamps[ex]): {"date": stamps[ex], "amount": dividend}}
            }
        return json.dumps({"chart": {"error": None, "result": [result]}}).encode()

    return reader


class OfflinePortfolio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.snapshot = cls.root / "market.zip"
        today = datetime(2024, 11, 2, tzinfo=MX)
        with patch("mxfactor.data.datetime") as clock:
            clock.now.return_value = today
            refresh(cls.snapshot, reader=synthetic_reader(today.date() - timedelta(days=1)))

    def test_signal_to_fills_and_cash(self):
        out = self.root / "study"
        args = ["--data", str(self.snapshot)]
        stream = StringIO()
        with redirect_stdout(stream):
            main(["scan", *args, "--as-of", "2019-01-02"])
        paper = json.loads(stream.getvalue())
        self.assertFalse(paper["live_orders"])
        self.assertEqual(paper["state"], "HISTORICAL_ONLY")
        orders = {t["stock"]: t["delta"] for t in paper["tickets"]}
        self.assertTrue(any(q > 0 for q in orders.values()))
        self.assertTrue(any(q < 0 for q in orders.values()))
        with redirect_stdout(StringIO()):
            main(["run", *args, "--out", str(out), "--as-of", "2019-01-07"])
            main(["verify", *args, "--out", str(out)])

        def read_table(name):
            with (out / name).open(encoding="utf-8", newline="") as src:
                return list(csv.DictReader(src))

        fills = read_table("fills.csv")
        self.assertEqual({r["stock"]: int(r["change"]) for r in fills}, orders)
        self.assertEqual({r["date"] for r in fills}, {"2019-01-03"})
        for r in fills:
            q, price = int(r["change"]), float(r["open"])
            executed = price * (1.0008 if q > 0 else 0.9992)
            self.assertAlmostEqual(float(r["fee"]), max(60.0, 0.001 * abs(q) * executed))
            self.assertAlmostEqual(float(r["impact"]), 0.0008 * price * abs(q))
        signal, opening, friday, monday = read_table("daily.csv")
        self.assertEqual(float(signal["nav"]), 1_000_000.0)
        self.assertEqual(float(opening["borrow"]), 0.0)
        self.assertEqual(float(friday["dividend"]), 0.5 * sum(orders.values()))
        shorts = sum(
            max(0.0, -float(t["value"]))
            for t in read_table("holdings.csv")
            if t["date"] == friday["date"]
        )
        self.assertGreater(shorts, 0.0)
        self.assertAlmostEqual(float(monday["borrow"]), shorts * 1.05 * 0.08 * 3 / 360)
        self.assertAlmostEqual(
            float(read_table("summary.csv")[0]["net_mxn"]), float(monday["liquid"]) - 1_000_000.0
        )
        (out / "summary.csv").write_text("changed", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "summary.csv"):
            verify(out, self.snapshot)

    def test_snapshot_rejects_tampering_and_overwrite(self):
        with self.assertRaises(FileExistsError):
            refresh(
                self.snapshot, reader=lambda *_: self.fail("existing archive must be preserved")
            )
        changed = self.root / "changed.zip"
        with ZipFile(self.snapshot) as src, ZipFile(changed, "w") as dst:
            for filename in src.namelist():
                data = src.read(filename)
                if filename == "AC.json":
                    data += b" "
                dst.writestr(filename, data)
        with self.assertRaisesRegex(ValueError, "snapshot mismatch for AC"):
            load(changed)


if __name__ == "__main__":
    unittest.main()
