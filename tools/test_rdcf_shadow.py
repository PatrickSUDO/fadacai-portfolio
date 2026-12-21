#!/usr/bin/env python3
"""test_rdcf_shadow.py — tools/rdcf_shadow.py 的單元測試（不連網）。

Usage: cd tools && python3 -m unittest test_rdcf_shadow -v
"""
import argparse
import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import rdcf_shadow as rs
import reverse_dcf as rd


def row(t, group, ex_bench, ex_spy=0.0, gap=0.0, pin=None, source="live", d="2026-09-01"):
    return {"date": d, "week": rs.week_of(date.fromisoformat(d)), "ticker": t, "source": source, "gap_pp": gap, "group": group,
            "priced_in_pct": pin, "bench": "SMH", "status": "scored", "ret63": 0.0, "ex_bench63": ex_bench, "ex_spy63": ex_spy}


class TestGrouping(unittest.TestCase):
    def test_group_needs_robust(self):
        self.assertEqual(rs.group_of(rd.LABEL_HIGH, True), "high")
        self.assertEqual(rs.group_of(rd.LABEL_HIGH, False), "mid")
        self.assertEqual(rs.group_of(rd.LABEL_LOW, True), "low")
        self.assertEqual(rs.group_of(rd.LABEL_NEAR, None), "mid")

    def test_week_key(self):
        self.assertEqual(rs.week_of(date(2026, 12, 21)), rs.week_of(date(2026, 12, 24)))
        self.assertNotEqual(rs.week_of(date(2026, 12, 21)), rs.week_of(date(2026, 12, 28)))


class TestStats(unittest.TestCase):
    def test_spearman(self):
        self.assertAlmostEqual(rs.spearman([1, 2, 3, 4, 5], [10, 20, 30, 40, 50]), 1.0)
        self.assertAlmostEqual(rs.spearman([1, 2, 3, 4, 5], [5, 4, 3, 2, 1]), -1.0)
        self.assertIsNone(rs.spearman([1, 2, 3], [1, 2, 3]))
        self.assertIsNone(rs.spearman([1, 1, 1, 1, 1], [1, 2, 3, 4, 5]))

    def test_many_rows_of_one_ticker_count_once(self):
        rows = [row("AAA", "high", -10.0, d=f"2026-09-{d:02d}") for d in (1, 8, 15, 22)] + [row("BBB", "high", +2.0)]
        s = rs.summarize(rows)
        self.assertEqual(s["tickers"]["high"]["n"], 2)
        self.assertAlmostEqual(s["tickers"]["high"]["ex_bench"], -4.0)      # (−10 + 2) ÷ 2，不是五列平均 −7.6
        self.assertAlmostEqual(s["rows"]["high"]["ex_bench"], -7.6)

    def test_ticker_takes_most_common_group(self):
        rows = [row("AAA", "high", 1.0), row("AAA", "high", 1.0, d="2026-09-08"), row("AAA", "mid", 1.0, d="2026-09-15")]
        self.assertEqual(rs.summarize(rows)["tickers"]["high"]["names"], ["AAA"])

    def _two_sided(self, hi_ex, lo_ex, pins=None):
        rows = []
        for i in range(5):
            rows.append(row(f"H{i}", "high", hi_ex, gap=10 + i, pin=(pins[i] if pins else None)))
            rows.append(row(f"L{i}", "low", lo_ex, gap=-10 - i, pin=(pins[5 + i] if pins else None)))
        return rows

    def test_meets_threshold(self):
        s = rs.summarize(self._two_sided(-6.0, 0.0))
        self.assertTrue(s["enough"])
        self.assertAlmostEqual(s["diff_pp"], -6.0)
        self.assertTrue(s["meets"])

    def test_small_difference_fails(self):
        self.assertFalse(rs.summarize(self._two_sided(-4.0, 0.0))["meets"])

    def test_same_signal_as_priced_in_fails(self):
        pins = [100, 110, 120, 130, 140, -10, -20, -30, -40, -50]          # 與差距完全同向
        s = rs.summarize(self._two_sided(-6.0, 0.0, pins))
        self.assertGreaterEqual(s["rho_priced_in"], rs.SAME_SIGNAL_RHO)
        self.assertFalse(s["meets"])

    def test_too_few_tickers_is_not_enough(self):
        rows = self._two_sided(-20.0, 0.0)[:8]                              # 每邊 4 檔
        s = rs.summarize(rows)
        self.assertFalse(s["enough"])
        self.assertFalse(s["meets"])


class TestLog(unittest.TestCase):
    def test_logs_once_per_week_and_skips_stale_or_missing(self):
        now = datetime.now(tz=timezone.utc).isoformat()
        sv = {"rdcf_gap_pp": 12.0, "rdcf_price": 100.0, "rdcf_implied_g": 0.2, "rdcf_expected_g": 0.08,
              "rdcf_label": rd.LABEL_HIGH, "rdcf_robust": True, "priced_in_pct": 55.0}
        snap = {"tickers": {"AAA": {"self_valuation": sv, "fetched_at": now},
                            "OLD": {"self_valuation": sv, "fetched_at": "2026-01-01T00:00:00+00:00"},
                            "NAN": {"self_valuation": {"rdcf_gap_pp": None}, "fetched_at": now}}}
        with tempfile.TemporaryDirectory() as td:
            sp, lp = Path(td) / "snap.json", Path(td) / "ledger.jsonl"
            sp.write_text(json.dumps(snap), encoding="utf-8")
            with mock.patch.object(rs, "SNAP", sp), mock.patch.object(rs, "LEDGER", lp), mock.patch.object(rs, "bench_of", return_value="SMH"):
                rs.cmd_log(argparse.Namespace(dry_run=False))
                rs.cmd_log(argparse.Namespace(dry_run=False))            # 同一週再叫一次不重複
                rows = rs.load()
        self.assertEqual([r["ticker"] for r in rows], ["AAA"])
        self.assertEqual(rows[0]["group"], "high")
        self.assertEqual(rows[0]["source"], "live")
        self.assertEqual(rows[0]["status"], "open")


if __name__ == "__main__":
    unittest.main()
