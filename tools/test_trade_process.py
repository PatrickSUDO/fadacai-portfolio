"""2026-12-17 三項改動的測試：一年後基準價、財報卡、急漲追買限價（不連網、不碰真實資料檔）。"""
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chase_limit as cl  # noqa: E402
import earnings_card as ec  # noqa: E402
import fair_value as fv  # noqa: E402
import fill_shadow as fs  # noqa: E402

D = date(2026, 12, 17)


def entry(e0=10.0, e1=12.0, end="2027-06-18", **kw):
    return {"snapshot": {"forward_estimates": {"curr_fy": {"eps_avg": e0, "date": end}, "next_fy": {"eps_avg": e1, "date": "2028-06-18"}},
                         "valuation": {"ForwardPE": kw.get("fpe")}, "highlights": {"pe_ratio": 900, "wall_street_target": 999}},
            "base_rate": {"beat_pct": 80, "avg_surprise_pct": kw.get("sp", 10)}}


# ── fair_value ──
def test_base_is_same_multiple_on_next_years_eps():
    r = fv.fwd_cross(entry(), 220, D)          # 半年後結束 → NTM = 11；一年後 = (12 + 13.2)/2 = 12.6
    assert r["ntm_eps"] == pytest.approx(11, abs=.02) and r["fwd_pe"] == pytest.approx(20, abs=.1)
    assert r["fv_base"] == pytest.approx(20 * 12.6, rel=.005)
    assert r["fv_bull"] / r["fv_base"] == pytest.approx(1.25 * 1.10, rel=.001)
    assert r["fv_bear"] / r["fv_base"] == pytest.approx(.70 * .95, rel=.001)


def test_gaap_pe_and_target_do_not_move_base():
    a, b = entry(), entry()
    b["snapshot"]["highlights"] = {}
    assert fv.fwd_cross(a, 220, D)["fv_base"] == fv.fwd_cross(b, 220, D)["fv_base"]


@pytest.mark.parametrize("e", [entry(e1=-1), entry(e0=None), entry(end=None), entry(end="2026-06-30"), entry(e0=-30, e1=1), {}])
def test_unusable_inputs_return_na(e):
    assert fv.fwd_cross(e, 220, D)["status"] == "n/a"


def test_bad_spot_is_na_and_mismatch_is_flagged():
    assert fv.fwd_cross(entry(), None, D)["status"] == "n/a"
    assert fv.fwd_cross(entry(), "nan", D)["status"] == "n/a"
    assert fv.fwd_cross(entry(fpe=60), 220, D)["confidence"] == "low"


def test_shrinking_eps_gives_base_below_spot_and_fy2_not_negative_growth():
    r = fv.fwd_cross(entry(e1=8), 220, D)
    assert r["fv_base"] < 220 and r["fy2_eps"] == 8


# ── chase_limit ──
def closes_from(vals, start=date(2026, 12, 7)):
    out, d = [], start
    for v in vals:
        while d.weekday() > 4:
            d += timedelta(days=1)
        out.append((d, v)); d += timedelta(days=1)
    return out


def test_cap_uses_close_five_sessions_before_trade_day():
    rows = closes_from([100, 101, 102, 103, 104, 130])      # 12/7–12/14
    cap, d = cl.cap_from_closes(rows, date(2026, 12, 14))   # 當天的 130 不能進來
    assert d == date(2026, 12, 7) and cap == pytest.approx(110)
    assert cl.cap_from_closes(rows, date(2026, 12, 15))[1] == date(2026, 12, 8)
    assert cl.cap_from_closes(rows[:4], date(2026, 12, 14)) is None


def test_session_rolls_after_close():
    assert cl.session_date(datetime(2026, 12, 17, 15, 59)) == date(2026, 12, 17)
    assert cl.session_date(datetime(2026, 12, 17, 16, 0)) == date(2026, 12, 18)


def test_chase_shadow_only_when_over_cap_and_dedups(monkeypatch):
    import pandas as pd
    px = pd.DataFrame({"AAA": [100, 101, 102, 103, 104, 112.0]}, index=pd.bdate_range("2026-12-07", periods=6))
    monkeypatch.setattr(fs, "closes", lambda *a, **k: px)
    buy = {"date": "2026-12-14", "symbol": "AAA", "price": 111.0, "notional": 1000.0, "origin": "user"}
    rows = fs.chase_rows([buy], [])
    assert [r["signal"] for r in rows] == ["cf-chase"] and rows[0]["cap"] == 110 and rows[0]["correct_if"] == "under"
    assert fs.chase_rows([buy], rows) == []
    assert fs.chase_rows([{**buy, "price": 110.0}], []) == []
    assert fs.chase_rows([{**buy, "price": 1110.0, "split_adj_price": 109.0}], []) == []     # 分割後口徑
    assert fs.chase_rows([{**buy, "price": 1110.0}], []) == []                                # 帳本沒還原分割 → 不登


def _score(monkeypatch, tmp_path, capsys, low_day2):
    import pandas as pd
    n, ix = 80, pd.bdate_range("2026-01-05", periods=80)
    c = pd.Series(100.0, index=ix); c.iloc[10] = 120; c.iloc[11] = 118; c.iloc[12:] = 108
    lo = c.copy(); lo.iloc[11] = low_day2; lo.iloc[12] = 115; c2 = c.copy(); c2.iloc[12] = 116
    f = {"Close": c2, "Open": c2, "Low": lo}
    monkeypatch.setattr(fs, "closes", lambda syms, s, e, adjust=True, field="Close": pd.DataFrame({"SMH": 1.0, "SPY": 1.0, "AAA": f[field]}, index=ix))
    monkeypatch.setattr(fs, "benchmark_for", lambda s: "SPY.US")
    monkeypatch.setattr(fs, "SUMMARY", tmp_path / "o" / "s.json")
    monkeypatch.setattr(fs, "load_signals", lambda: [{"date": ix[10].date().isoformat(), "ticker": "AAA", "signal": "cf-chase", "ref_price": 120.0, "size_usd": 100, "origin": "user"}])
    fs.main(["score", "--asof", ix[-1].date().isoformat()])
    return json.loads(capsys.readouterr().out)["chase"]["all"]["mean_excess_pct"]


def test_chase_score_fills_intraday_at_cap(monkeypatch, tmp_path, capsys):
    # 實際 120 買、終點 108 → −10%；次日盤中碰到上限 110 → 108/110−1 = −1.82%；照做多 8.18 個百分點
    assert _score(monkeypatch, tmp_path, capsys, 109) == pytest.approx(8.18, abs=.01)


def test_chase_score_cancels_after_three_sessions(monkeypatch, tmp_path, capsys):
    assert _score(monkeypatch, tmp_path, capsys, 112) == pytest.approx(10.0, abs=.01)        # 沒碰到 → 放基準（0%）


# ── earnings_card ──
@pytest.fixture
def card(tmp_path, monkeypatch):
    for n in ("CARDS", "EARN", "SNAP", "ROSTER"):
        monkeypatch.setattr(ec, n, tmp_path / f"{n}.json")
    ec.ROSTER.write_text(json.dumps({"buckets": {"信念": ["AAA"], "認列": ["BBB"], "sleeve": ["GLD"]}}))
    ec.EARN.write_text(json.dumps({"tickers": {t: {"next_date": "2026-12-17", "timing": "AMC"} for t in ("AAA", "GLD", "ZZZ")}}))
    ec.SNAP.write_text(json.dumps({"tickers": {"AAA": entry()}}))
    now = {"d": date(2026, 12, 16)}
    monkeypatch.setattr(ec, "today_et", lambda: now["d"])
    return now


ADD = "add --ticker aaa --date 2026-12-17 --timing AMC --why w --kill k --price 100 --act-broken B --act-priced P --act-good G".split()


def test_card_lifecycle(card):
    assert [x["ticker"] for x in ec.due(card["d"])["write"]] == ["AAA"]      # 只催持倉、不含 sleeve
    ec.main(ADD)
    assert ec.due(card["d"]) == {"write": [], "judge": [], "day7": []}
    card["d"] = date(2026, 12, 18)
    assert len(ec.due(card["d"])["judge"]) == 1
    ec.main("result --ticker AAA --date 2026-12-17 --verdict broken --actual a --guide g".split())
    c = ec.load()["cards"]["AAA:2026-12-17"]
    assert c["action"] == "B" and c["worst"] == "未知"
    with pytest.raises(SystemExit):
        ec.main("result --ticker AAA --date 2026-12-17 --verdict good --actual a --guide g".split())
    with pytest.raises(SystemExit):
        ec.main("day7 --ticker AAA --date 2026-12-17 --price 110".split())
    card["d"] = date(2026, 12, 24)
    assert len(ec.due(card["d"])["day7"]) == 1
    ec.main("day7 --ticker AAA --date 2026-12-17 --price 110".split())
    assert ec.load()["cards"]["AAA:2026-12-17"]["day7"]["reading"] == "股價動得比獲利預估好，利多已反映"


def test_no_backfilled_pre_cards_and_no_early_result(card):
    ec.main(ADD)
    with pytest.raises(SystemExit):
        ec.main("result --ticker AAA --date 2026-12-17 --verdict good --actual a --guide g".split())
    card["d"] = date(2026, 12, 18)
    with pytest.raises(SystemExit):
        ec.main([*ADD, "--force"])


def test_amc_result_waits_for_close_and_day7_survives_fy_roll(card, monkeypatch):
    ec.main(ADD)
    card["d"] = date(2026, 12, 17)
    res = "result --ticker AAA --date 2026-12-17 --verdict good --actual a --guide g".split()
    monkeypatch.setattr(ec, "now_et", lambda: datetime(2026, 12, 17, 11))
    with pytest.raises(SystemExit):
        ec.main(res)
    monkeypatch.setattr(ec, "now_et", lambda: datetime(2026, 12, 17, 17))
    ec.main(res)
    rolled = {"snapshot": {"forward_estimates": {"curr_fy": {"eps_avg": 15, "date": "2028-06-18"}, "next_fy": {"eps_avg": 20, "date": "2029-06-18"}}}}
    ec.SNAP.write_text(json.dumps({"tickers": {"AAA": rolled}}))
    card["d"] = date(2026, 12, 24)
    ec.main("day7 --ticker AAA --date 2026-12-17 --price 110".split())
    d7 = ec.load()["cards"]["AAA:2026-12-17"]["day7"]
    assert d7["fy_end"] == "2028-06-18" and d7["fy_eps_chg_pct"] == 25.0


def test_moved_earnings_date_does_not_ask_twice(card):
    ec.main(ADD)
    ec.EARN.write_text(json.dumps({"tickers": {"AAA": {"next_date": "2026-12-18", "timing": "AMC"}}}))
    assert ec.due(card["d"])["write"] == []
