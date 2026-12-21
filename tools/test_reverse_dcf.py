#!/usr/bin/env python3
"""test_reverse_dcf.py — tools/reverse_dcf.py 與 fetch_fundamentals.compute_reverse_dcf 的單元測試。

Usage: cd tools && python3 -m unittest test_reverse_dcf -v
"""
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fetch_fundamentals as ff
import reverse_dcf as rd

TODAY = date(2026, 12, 21)


def entry(e0, e1, fy_end="2026-12-21", dy=None, analysts=20, g0=0.2):
    return {"snapshot": {
        "highlights": {"dividend_yield": dy},
        "forward_estimates": {"curr_fy": {"date": fy_end, "eps_avg": e0, "eps_growth": g0},
                              "next_fy": {"eps_avg": e1, "eps_num_analysts": analysts}},
        "financials": {"net_income_yearly": [{"date": f"{2025 - i}-12-31", "value": 100 / 1.1 ** i} for i in range(7)],
                       "revenue_yearly": [{"date": f"{2025 - i}-12-31", "value": 1000 / 1.2 ** i} for i in range(7)]},
    }}


class TestMath(unittest.TestCase):
    def test_same_multiple_requires_the_return_itself(self):
        # 財年今天結束（left=0）、現價正好是 20 倍下一財年 EPS、無股息 → 倍數不變，EPS 得每年長 r
        r = rd.implied(entry(4.0, 5.0), 100.0, TODAY)
        self.assertEqual(r["status"], "ok")
        self.assertAlmostEqual(r["implied_g_after"], 0.10, places=4)
        self.assertAlmostEqual(r["implied_g_all"], 0.10, places=4)
        self.assertAlmostEqual(r["fwd_pe"], 20.0, places=1)

    def test_dividend_yield_lowers_requirement(self):
        r = rd.implied(entry(4.0, 5.0, dy=0.02), 100.0, TODAY)
        self.assertAlmostEqual(r["implied_g_after"], 0.08, places=4)

    def test_round_trip_reprices_to_spot(self):
        # 照 g_after 長到第 N 年、乘 exit_pe、用 r 折回來 = 現價
        e = entry(3.0, 4.0, fy_end="2027-06-30")
        r = rd.implied(e, 180.0, TODAY, r=0.12, exit_pe=25, years=8)
        left = (date(2027, 6, 30) - TODAY).days / 365
        eps_n = 4.0 * (1 + r["implied_g_after"]) ** (8 - left)
        self.assertAlmostEqual(25 * eps_n / 1.12 ** 8, 180.0, delta=0.2)    # 成長率輸出四捨五入到小數四位，折回價格差在一毛內
        self.assertAlmostEqual(r["eps_needed"], eps_n, delta=0.02)

    def test_higher_price_requires_more_growth(self):
        lo = rd.implied(entry(4.0, 5.0), 100.0, TODAY)["implied_g_after"]
        hi = rd.implied(entry(4.0, 5.0), 200.0, TODAY)["implied_g_after"]
        self.assertGreater(hi, lo)

    def test_grid_brackets_base(self):
        r = rd.implied(entry(4.0, 5.0), 150.0, TODAY)
        self.assertLessEqual(r["grid_g_min"], r["implied_g_after"])
        self.assertGreaterEqual(r["grid_g_max"], r["implied_g_after"])


class TestFade(unittest.TestCase):
    def test_constants_match_self_valuation(self):
        self.assertEqual((rd.FADE_TERMINAL, rd.FADE_DECEL, rd.FADE_CAP), (ff.TERMINAL_GROWTH, ff.DECEL_FACTOR, ff.GROWTH_CAP))

    def test_terminal_stays_terminal(self):
        self.assertAlmostEqual(rd.fade_cagr(rd.FADE_TERMINAL, 9.3), rd.FADE_TERMINAL, places=9)

    def test_first_year_already_faded_once(self):
        self.assertAlmostEqual(rd.fade_cagr(0.40, 1), 0.08 + 0.32 * 0.7, places=9)

    def test_cap_and_floor(self):
        self.assertAlmostEqual(rd.fade_cagr(3.0, 9), rd.fade_cagr(rd.FADE_CAP, 9), places=9)
        self.assertAlmostEqual(rd.fade_cagr(-0.95, 9), rd.fade_cagr(rd.FADE_FLOOR, 9), places=9)

    def test_start_growth_override(self):
        base = rd.implied(entry(4.0, 5.0), 100.0, TODAY)
        over = rd.implied(entry(4.0, 5.0), 100.0, TODAY, start_growth=0.40)
        self.assertEqual(over["expected_src"], "given")
        self.assertGreater(over["expected_g"], base["expected_g"])
        self.assertEqual(over["implied_g_after"], base["implied_g_after"])


class TestLabelsAndFlags(unittest.TestCase):
    def test_expensive_is_high_and_robust(self):
        r = rd.implied(entry(1.0, 1.3), 260.0, TODAY)          # 200 倍
        self.assertEqual(r["label"], rd.LABEL_HIGH)
        self.assertTrue(r["robust"])
        self.assertTrue(any("獲利率" in f for f in r["flags"]))

    def test_negative_requirement_is_flagged_not_called_cheap(self):
        r = rd.implied(entry(150.0, 200.0), 800.0, TODAY)      # 4 倍，週期頂峰型
        self.assertLess(r["implied_g_after"], 0)
        self.assertEqual(r["label"], rd.LABEL_LOW)
        self.assertTrue(any("不等於便宜" in f for f in r["flags"]))

    def test_near_has_no_robust_verdict(self):
        e = entry(4.0, 5.0)
        exp = rd.implied(e, 100.0, TODAY)["expected_g"]
        left = 0.0
        spot = 20 * 5.0 * (1 + exp) ** (10 - left) / 1.10 ** 10   # 讓要求剛好等於共識延伸
        r = rd.implied(e, spot, TODAY)
        self.assertEqual(r["label"], rd.LABEL_NEAR)
        self.assertIsNone(r["robust"])
        self.assertEqual(rd.reading(r), rd.LABEL_NEAR)

    def test_sensitive_label_says_no_conclusion(self):
        e = entry(4.0, 5.0)
        exp = rd.implied(e, 100.0, TODAY)["expected_g"]
        spot = 20 * 5.0 * (1 + exp + 0.04) ** 10 / 1.10 ** 10     # 差距約 +4pp：換假設會翻
        r = rd.implied(e, spot, TODAY)
        self.assertEqual(r["label"], rd.LABEL_HIGH)
        self.assertFalse(r["robust"])
        self.assertIn("沒有結論", rd.reading(r))

    def test_low_base_and_negative_and_loss_year_flags(self):
        self.assertTrue(any("低基期" in f for f in rd.implied(entry(1.0, 3.0), 60.0, TODAY)["flags"]))
        self.assertTrue(any("一次性" in f for f in rd.implied(entry(5.0, 4.0), 80.0, TODAY)["flags"]))
        r = rd.implied(entry(-1.0, 2.0), 60.0, TODAY)
        self.assertEqual(r["expected_src"], "cap")
        self.assertIsNone(r["consensus_g_fy1"])

    def test_thin_coverage_flag(self):
        self.assertTrue(any("共識薄" in f for f in rd.implied(entry(4.0, 5.0, analysts=5), 100.0, TODAY)["flags"]))

    def test_hist_cagr(self):
        h = rd.implied(entry(4.0, 5.0), 100.0, TODAY)["hist"]
        self.assertAlmostEqual(h["ni_cagr_5y"], 0.10, places=4)
        self.assertAlmostEqual(h["rev_cagr_3y"], 0.20, places=4)


class TestNotApplicable(unittest.TestCase):
    def test_cases(self):
        for e, px in [(entry(4.0, -1.0), 100), (entry(None, 5.0), 100), (entry(4.0, 5.0), 0), (entry(4.0, 5.0), None),
                      (entry(4.0, 5.0, fy_end="2026-06-30"), 100), (entry(4.0, 5.0, fy_end="bad"), 100)]:
            self.assertEqual(rd.implied(e, px, TODAY)["status"], "n/a")
        self.assertEqual(rd.implied(entry(4.0, 5.0), 100, TODAY, r=1.5)["status"], "n/a")


class TestCacheField(unittest.TestCase):
    def test_fields_from_last_close(self):
        with mock.patch.object(ff, "_eodhd_get", return_value=100.0) as g:
            out = ff.compute_reverse_dcf("TEST.US", entry(4.0, 5.0, fy_end=date.today().isoformat())["snapshot"], "tok")
        self.assertEqual(g.call_args.args[0], "eod/TEST.US")
        self.assertEqual(out["rdcf_price"], 100.0)
        self.assertAlmostEqual(out["rdcf_implied_g"], 0.10, places=3)
        self.assertIn("rdcf_gap_pp", out)
        self.assertIn("共識延伸", out["rdcf_note"])

    def test_failure_is_silent_none(self):
        with mock.patch.object(ff, "_eodhd_get", side_effect=RuntimeError("boom api_token=secret")):
            out = ff.compute_reverse_dcf("TEST.US", entry(4.0, 5.0)["snapshot"], "tok")
        self.assertIsNone(out["rdcf_gap_pp"])
        self.assertNotIn("secret", out["rdcf_note"])

    def test_not_applicable_is_none(self):
        with mock.patch.object(ff, "_eodhd_get", return_value=100.0):
            out = ff.compute_reverse_dcf("TEST.US", entry(4.0, -1.0)["snapshot"], "tok")
        self.assertIsNone(out["rdcf_gap_pp"])


if __name__ == "__main__":
    unittest.main()
