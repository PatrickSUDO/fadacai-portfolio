"""2026-12-17 自動下單 16 項修正的測試。全部用假券商與暫存檔，不連網、不碰真實資料、不會下單。"""
import json
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import auto_exec as ax  # noqa: E402
import crossday_check as cc  # noqa: E402
import earnings_history as eh  # noqa: E402
import exec_gates as eg  # noqa: E402
import fetch_fundamentals as ff  # noqa: E402
import reentry_gate as rg  # noqa: E402
import trade_ledger as tl  # noqa: E402

D = date(2026, 12, 17)          # 週四
CLOSE = datetime(2026, 12, 17, 16, 20, tzinfo=eg.ET)
NOW = lambda: datetime.now(timezone.utc).isoformat()  # noqa: E731


class Broker:
    """假券商：持股、委託簿、可設定撤單結果。"""
    def __init__(self):
        self.held, self.book, self.cancel_ok, self.calls, self.n = {}, {}, True, [], 0

    def order(self, sym, side, qty, price, dur="gt90"):
        self.n += 1
        oid = f"N{self.n}"
        self.calls.append((side, sym, qty, dur))
        self.book[oid] = {"id": oid, "symbol": sym, "transaction": "S" if side == "sell" else "B", "shares": qty, "filled": 0,
                          "limit_price": price, "state": "ORDER-SUBMITTED", "sec_type": 1, "updated": D.isoformat()}
        return {"result": {"order_id": oid, "state": "ORDER-REQUESTED"}}

    def cancel(self, oid):
        self.calls.append(("cancel", oid))
        if self.cancel_ok and oid in self.book:
            self.book[oid]["state"] = "ORDER-CANCELLED"
            return {"statusCode": 200}
        return {"statusCode": 400, "error": "cannot cancel"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    (tmp_path / "research").mkdir(); (tmp_path / "briefing-out" / "cache").mkdir(parents=True)
    R, C = tmp_path / "research", tmp_path / "briefing-out" / "cache"
    monkeypatch.setattr(ax, "ROOT", tmp_path)
    for n, p in dict(STATE=R / "position-state.json", ALERTS=R / "price-alerts.json", FLAGS=R / "position-flags.json", REGISTRY=R / "order-registry.json",
                     EARN=C / "earnings-dates.json", EARN_HIST=C / "earnings-history.json", XDAY=C / "crossday-flags.json", LEDGER=R / "trade-ledger.jsonl",
                     OUT=C / "auto-exec-plan.json").items():
        monkeypatch.setattr(ax, n, p)
    monkeypatch.setattr(eg, "CACHE", C)
    monkeypatch.setattr(eg, "now_et", lambda: CLOSE)
    monkeypatch.setenv("AUTO_EXEC_LIVE", "1"); monkeypatch.delenv("EVENING_PASS_FORCE", raising=False); monkeypatch.delenv("AUTO_EXEC_LAST_CALL", raising=False)

    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return CLOSE.astimezone(tz) if tz else CLOSE.replace(tzinfo=None)
    monkeypatch.setattr(ax, "datetime", FakeDT)
    b = Broker()
    monkeypatch.setattr(ax, "_ft_stock_order", lambda s, side, q, p, dur="gt90": b.order(s, side, q, p, dur))
    monkeypatch.setattr(ax, "_ft_cancel", b.cancel)
    monkeypatch.setattr(tl, "fetch_orders", lambda: {"items": list(b.book.values())})
    monkeypatch.setattr(tl, "fetch_positions", lambda: {"equities": {s: {"qty": q} for s, q in b.held.items()}})
    monkeypatch.setattr(ax, "_shadow_record", lambda *a, **k: None)
    monkeypatch.setattr(ax, "ten_day_levels", lambda s: {})
    monkeypatch.setattr(ax, "bench_day_moves", lambda *a, **k: {"SPY": 0.0, "SMH": 0.0})
    monkeypatch.setattr("time.sleep", lambda s: None)
    sub = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: sub.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))

    class E:
        broker, calls, subs, dir = b, b.calls, sub, tmp_path
        state = {"source": "firstrade-live", "live_at": NOW(), "cash": 12000, "total_account_value": 100000, "parked_cash_equiv": 0,
                 "embedded_leverage": {"ratio": .9, "cap": 1.0, "breach": False}, "positions": [], "add_candidates": []}
        reg = {"orders": {}, "snapshot_at": NOW()}
        alerts, closes, xday, earn = [], {"SPY": 600.0, "SMH": 400.0, "VOO": 600.0}, {}, {}

        def hold(self, sym, qty, last=100.0, **k):
            b.held[sym] = qty
            self.state["positions"] = self.state["positions"] + [{"symbol": sym, "qty": qty, "last": last, "bucket": "認列", **k}]
            self.closes = {**self.closes, sym: last}

        def line(self, sym, level, qty, **k):
            self.alerts = self.alerts + [{"id": f"{sym}-exit-close", "symbol": sym, "type": "price_below", "mode": "close_confirm", "level": level,
                                          "created": "2026-12-16", "status": None, "note": f"收盤跌破 {level} 賣 {sym} {qty} 股", **k}]

        def rest(self, oid, sym, side, qty, px=100.0, **k):
            o = {"symbol": sym, "transaction": side, "shares": float(qty), "filled": 0.0, "limit_price": px, "state": "ORDER-SUBMITTED",
                 "sec_type": 1, "first_seen": "2026-12-16", "last_seen": D.isoformat(), **k}
            self.reg["orders"] = {**self.reg["orders"], oid: o}
            b.book[oid] = {"id": oid, "updated": "2026-12-16", **{x: o[x] for x in ("symbol", "transaction", "shares", "filled", "limit_price", "state", "sec_type")}}

        def run(self, *argv):
            for p, d in ((ax.STATE, self.state), (ax.REGISTRY, self.reg), (ax.ALERTS, {"alerts": self.alerts}), (ax.XDAY, self.xday), (ax.EARN, self.earn)):
                p.write_text(json.dumps(d))
            monkeypatch.setattr(ax, "dated_close", lambda syms, day: {"asof": day.isoformat(), **{s: self.closes[s] for s in syms if s in self.closes}})
            monkeypatch.setattr(ax, "prev_close", lambda syms: {"asof": "x", **{s: self.closes[s] for s in syms if s in self.closes}})
            rc = ax.main(list(argv) or ["--execute"])
            self.out = json.loads(ax.OUT.read_text())
            return rc

        def why(self, sym):
            return " ".join(s["why"] for s in self.out["skipped"] if s["symbol"] == sym)
    return E()


def cand(sym="AAA", last=100.0, **k):
    return {"symbol": sym, "room_usd": 3000, "last": last, "high20": 120, "sma20": 95, "sma50": 90, "unrealized_pct": 10, "rev_up_30d": 5,
            "rev_down_30d": 1, "weight_pct": 3, "sector_etf": "SPY", **k}


# ── 1. 持倉／委託簿不是這一輪抓的 → 不下單 ──
@pytest.mark.parametrize("field", ["live_at", "snapshot_at"])
@pytest.mark.parametrize("val", [None, "2026-12-16T21:00:00+00:00"])
def test_stale_inputs_refuse_to_trade(env, field, val):
    env.hold("AAA", 30, 90); env.line("AAA", 95, 20)
    (env.state if field == "live_at" else env.reg)[field] = val
    assert env.run() == 5 and env.calls == [] and env.out["mode"] == "aborted"


# ── 2. 收盤線等成交才撤 ──
def test_line_survives_until_filled(env):
    env.hold("AAA", 30, 90); env.line("AAA", 95, 20)
    assert env.run() == 0 and env.calls == [("sell", "AAA", 20, "gt90")]
    assert not any("remove" in c for c in env.subs)                        # 送單當下不撤線
    reg = json.loads(ax.REGISTRY.read_text()); o = reg["orders"]["N1"]
    assert o["defensive"] and o["alert_id"] == "AAA-exit-close" and o["alert_target"] == 20
    noted = []
    ax._note_defensive_trim, keep = (lambda *a, **k: noted.append(a[:2])), ax._note_defensive_trim
    try:
        assert ax.reconcile(reg, env.alerts, D) == ([], [])                # 還在掛
        o.update(state="ORDER-CANCELLED", filled=5.0)                       # 只成交 5 股就過期
        msgs, rm = ax.reconcile(reg, env.alerts, D)
        assert rm == [] and "5 股" in msgs[0] and "還差 15 股" in msgs[1] and noted == [("AAA", "N1")]
        assert ax.reconcile(reg, env.alerts, D) == ([], [])                # 不重複記
        env.reg, env.state["positions"], env.broker.held["AAA"] = reg, [{"symbol": "AAA", "qty": 25, "last": 90, "bucket": "認列"}], 25
        env.broker.book.clear(); env.calls.clear()
        assert env.run() == 0 and env.calls == [("sell", "AAA", 15, "gt90")]   # 只補剩下的
        reg = json.loads(ax.REGISTRY.read_text()); reg["orders"]["N2"].update(state="ORDER-FULL-FILLED", filled=15.0)
        msgs, rm = ax.reconcile(reg, env.alerts, D)
        assert rm == ["AAA-exit-close"]
    finally:
        ax._note_defensive_trim = keep


def test_gone_order_uses_ledger_not_guess(env, monkeypatch):
    monkeypatch.setattr(ax, "_note_defensive_trim", lambda *a, **k: None)
    mk = lambda: {"orders": {"A1": {"symbol": "AAA", "shares": 10.0, "filled": 0.0, "state": "GONE-FILLED-OR-CANCELLED", "defensive": True,  # noqa: E731
                                    "rule_registered_at": "2026-12-16", "alert_id": "AAA-exit-close", "alert_target": 10}}}
    env.line("AAA", 95, 10)
    sold = [{"symbol": "AAA", "side": "SOLD", "qty": 10, "date": "2026-12-17"}]
    r = mk(); r["orders"]["A1"]["held_before"] = 30
    assert ax.reconcile(json.loads(json.dumps(r)), env.alerts, D, [], {"AAA": 30})[1] == []                       # 持股沒變 = 沒成交
    assert ax.reconcile(json.loads(json.dumps(r)), env.alerts, D, [], {"AAA": 20})[1] == ["AAA-exit-close"]       # 成交帳漏了，持股少 10
    assert ax.reconcile(json.loads(json.dumps(r)), env.alerts, D, sold, {"AAA": 20})[1] == ["AAA-exit-close"]
    r2 = json.loads(json.dumps(r)); r2["orders"]["R8"] = {"symbol": "AAA", "transaction": "S", "sec_type": 1, "shares": 10.0, "filled": 10.0,
                                                          "state": "ORDER-FULL-FILLED", "filled_on": "2026-12-17"}
    assert ax.reconcile(r2, env.alerts, D, sold, {"AAA": 20})[1] == []                                             # 少的那 10 股是另一張 R8 賣的
    for held, reg in ((None, r), ({"AAA": 20}, mk())):                                                              # 對照不了 → 不結案、也不重賣
        reg = json.loads(json.dumps(reg))
        assert ax.reconcile(reg, env.alerts, D, sold, held) == ([], []) and not reg["orders"]["A1"].get("settled")
    env.hold("AAA", 20, 90); env.reg = {**reg, "snapshot_at": NOW()}
    env.run()
    assert env.calls == [] and any(s.get("unsure") for s in env.out["skipped"])


@pytest.mark.parametrize("late,ok,sells", [(20, False, []), (12, True, [8]), (0, True, [20])])
def test_fill_between_plan_and_cancel_is_deducted(env, monkeypatch, late, ok, sells):
    """同一條線的舊單（目標 20）在撤單前一刻成交 → 只補差額，不會把 30 股全賣掉。"""
    env.hold("AAA", 30, 90); env.line("AAA", 95, 20, created="2026-12-10")
    env.rest("L1", "AAA", "S", 20, 89, rule_ref="user-close-line", rule_registered_at="2026-12-14", first_seen="2026-12-14", alert_id="AAA-exit-close", alert_target=20)

    def cancel(oid):
        env.calls.append(("cancel", oid)); o = env.broker.book[oid]
        o.update(filled=late, state="ORDER-CANCELLED" if ok else "ORDER-FULL-FILLED"); env.broker.held["AAA"] -= late
        return {"statusCode": 200 if ok else 400}
    monkeypatch.setattr(ax, "_ft_cancel", cancel)
    env.run()
    assert env.calls[0] == ("cancel", "L1") and [c[2] for c in env.calls[1:]] == sells
    if sells:
        o = json.loads(ax.REGISTRY.read_text())["orders"]["N1"]
        assert o["alert_target"] == 20 and o["held_before"] == 30 - late


def test_same_day_earlier_fill_is_not_subtracted_twice(env, monkeypatch):
    monkeypatch.setattr(ax, "_note_defensive_trim", lambda *a, **k: None)
    env.line("AAA", 95, 20, created=D.isoformat())
    o = dict(symbol="AAA", transaction="S", sec_type=1, shares=10.0, rule_registered_at=D.isoformat(), alert_id="AAA-exit-close", alert_target=20, defensive=True)
    mk = lambda: {"orders": {"A": {**o, "filled": 10.0, "state": "ORDER-FULL-FILLED", "filled_on": D.isoformat(), "settled": True, "trim_noted": 10.0},  # noqa: E731
                             "B": {**o, "filled": 0.0, "state": ax.GONE, "held_before": 20.0, "sells_before": {"A": 10.0}}}}
    led = [{"symbol": "AAA", "side": "SOLD", "qty": 10, "date": D.isoformat()}]        # 成交帳只有 A
    r = mk(); assert ax.reconcile(r, env.alerts, D, led, {"AAA": 10.0})[1] == ["AAA-exit-close"] and r["orders"]["B"]["filled"] == 10
    r = mk(); assert ax.reconcile(r, env.alerts, D, led, {"AAA": 20.0})[1] == [] and r["orders"]["B"]["filled"] == 0


def test_phone_order_caps_the_sell_but_not_the_target(env):
    env.hold("AAA", 30, 90); env.line("AAA", 95, 20)
    env.broker.book["PH"] = {"id": "PH", "symbol": "AAA", "transaction": "S", "shares": 25, "filled": 0, "limit_price": 171, "state": "ORDER-SUBMITTED", "sec_type": 1}
    env.run()
    o = json.loads(ax.REGISTRY.read_text())["orders"]["N1"]
    assert env.calls == [("sell", "AAA", 5, "gt90")] and o["alert_target"] == 20


def test_unknown_broker_states_count_as_open():
    for s in ("ORDER-PARTIALLY-FILLED", "ORDER-PENDING-CANCEL", "ORDER-REQUESTED-AFTER-MARKET", "ORDER-SOMETHING-NEW"):
        assert eg.is_open({"state": s})
    for s in ("ORDER-FULL-FILLED", "ORDER-CANCELLED", "ORDER-REJECTED", "GONE-FILLED-OR-CANCELLED", "REGISTERED-PRE-SNAPSHOT", "", None):
        assert not eg.is_open({"state": s})


def test_cancel_still_pending_at_broker_blocks_the_new_sell(env, monkeypatch):
    env.hold("AAA", 30, 90); env.line("AAA", 95, 30); env.rest("S1", "AAA", "S", 15, 110)
    monkeypatch.setattr(ax, "_ft_cancel", lambda oid: env.broker.book[oid].update(state="ORDER-PENDING-CANCEL") or {"statusCode": 200})
    assert env.run() == 4 and env.calls == []


def test_old_cycle_orders_do_not_cancel_a_new_line(env):
    env.hold("AAA", 30, 90); env.line("AAA", 95, 20)
    env.rest("OLD", "AAA", "S", 20, state="ORDER-FULL-FILLED", filled=20.0, first_seen="2026-11-01", last_seen="2026-11-01",
             rule_registered_at="2026-11-01", alert_id="AAA-exit-close", alert_target=20)
    env.run()
    assert env.calls == [("sell", "AAA", 20, "gt90")]


# ── 3. 財報後 48 小時 ──
def test_earnings_window_covers_after_report(env):
    e = {"tickers": {"AAA": {"next_date": "2027-03-20", "last_date": "2026-12-16"}, "BBB": {"next_date": "2027-03-20", "last_date": "2026-12-14"}}}
    assert ax.in_earnings_window("AAA", e, D) and not ax.in_earnings_window("BBB", e, D)
    assert ax.in_earnings_window("CCC", {}, D, {"tickers": {"CCC": {"last_8q": [{"date": "2026-12-15"}]}}})
    env.hold("AAA", 30, 90); env.line("AAA", 95, 20); env.earn = e
    env.run()
    assert env.calls == [] and "財報" in env.why("AAA")


def test_dates_cache_keeps_last_report_when_vendor_rolls():
    new, old = {"next_date": "2027-03-20", "last_date": "2026-09-20"}, {"next_date": "2026-12-16"}
    assert eh.carry_dates("A", new, old, D)["last_date"] == "2026-12-16"
    assert eh.carry_dates("A", None, old, D) == old and eh.carry_dates("A", new, None, D) == new
    assert eh.carry_dates("A", {"next_date": "2026-12-20"}, {"next_date": "2026-12-19"}, D) == {"next_date": "2026-12-20"}
    assert eh.carry_dates("A", {"next_date": "2026-12-22"}, {"next_date": "2026-12-16"}, D) == {"next_date": "2026-12-22"}     # 改期，不是公布過


# ── 4、5. 撤單以單號去重；撤不掉就不賣 ──
def test_both_old_sells_cancelled_before_new_sell(env):
    env.hold("AAA", 60, 90); env.line("AAA", 95, 30)
    env.rest("S1", "AAA", "S", 15, 110); env.rest("S2", "AAA", "S", 15, 120)
    assert env.run() == 0
    assert sorted(env.calls[:2]) == [("cancel", "S1"), ("cancel", "S2")] and env.calls[2:] == [("sell", "AAA", 30, "gt90")]


def test_failed_cancel_blocks_sell_and_is_reported(env):
    env.hold("AAA", 30, 90); env.line("AAA", 95, 30); env.rest("S1", "AAA", "S", 15, 110)
    env.broker.cancel_ok = False
    assert env.run() == 4
    assert env.calls == [("cancel", "S1")] and {e["status"] for e in env.out["executed"]} == {"cancel_failed", "error"}


def test_cancel_that_was_already_filled_shrinks_the_sell(env):
    env.hold("AAA", 30, 90); env.line("AAA", 95, 30); env.rest("S1", "AAA", "S", 15, 110)
    env.broker.cancel_ok = False; env.broker.book["S1"].update(state="ORDER-FULL-FILLED", filled=15); env.broker.held["AAA"] = 15
    assert env.run() == 0 and env.calls == [("cancel", "S1"), ("sell", "AAA", 15, "gt90")]


def test_sell_never_exceeds_live_shares_minus_resting(env):
    env.hold("AAA", 30, 90); env.line("AAA", 95, 30, note="收盤跌破 95 賣 AAA 30 股，保留 5 股")
    env.broker.held["AAA"] = 12          # 幾分鐘前在手機上賣過
    env.run()
    assert env.calls == [("sell", "AAA", 7, "gt90")]


# ── 6. 基本面新鮮度 ──
def test_partial_merge_does_not_refresh_full_ttl(tmp_path, monkeypatch):
    p = tmp_path / "snap.json"; monkeypatch.setattr(ff, "SNAP_FILE", p)
    old = (datetime.now(timezone.utc) - timedelta(hours=30)).isoformat()
    p.write_text(json.dumps({"generated_at": old, "full_refresh_at": old, "tickers": {"AAA": {"snapshot": {}}}}))
    monkeypatch.setattr(ff, "load_env", lambda: None); monkeypatch.setenv("EODHD_API_TOKEN", "x"); monkeypatch.delenv("DRY_RUN", raising=False)
    monkeypatch.setattr(ff, "fetch_snapshot", lambda s, t: {"highlights": {}, "financials": {}})
    monkeypatch.setattr(ff, "fetch_base_rate", lambda *a: {"beats": 0, "quarters_counted": 0})
    monkeypatch.setattr(ff, "compute_self_valuation", lambda *a: {"confidence": "unavailable", "notes": ""})
    monkeypatch.setattr(ff, "compute_priced_in", lambda *a: {})
    monkeypatch.setattr(sys, "argv", ["x", "--ticker", "BBB"])
    assert ff.main() == 0
    d = json.loads(p.read_text())
    assert not ff.is_cache_fresh(p, ff.CACHE_TTL_HOURS) and eg.fund_fetched_at(d, "AAA") == old and eg.fresh(eg.fund_fetched_at(d, "BBB"), 5)

    def boom(*a):
        raise RuntimeError("x")
    monkeypatch.setattr(ff, "fetch_snapshot", boom)
    assert ff.main() == 1                                                     # 指定的票沒抓到要回報失敗
    d = json.loads(p.read_text()); d["full_refresh_at"] = NOW(); p.write_text(json.dumps(d))
    assert ff.is_cache_fresh(p, ff.CACHE_TTL_HOURS)


def test_reentry_ignores_old_revisions(tmp_path, monkeypatch):
    p = tmp_path / "f.json"; monkeypatch.setattr(rg, "FUND", p)
    x = {"snapshot": {"forward_estimates": {"curr_fy": {"revisions_up_30d": 5, "revisions_down_30d": 0, "eps_num_analysts": 20}}}}
    p.write_text(json.dumps({"tickers": {"AAA": {**x, "fetched_at": "2026-12-01T00:00:00+00:00"}}}))
    assert rg.revisions("AAA", {}, D, False)["have"] is False
    p.write_text(json.dumps({"tickers": {"AAA": {**x, "fetched_at": NOW()}}}))
    assert rg.revisions("AAA", {}, D, False)["up"] == 5


# ── 7. 半天交易日 ──
def test_half_day_windows():
    f = lambda p, d: [t.strftime("%H%M") for t in eg.pass_window(p, d)]  # noqa: E731
    assert f("preclose", date(2026, 12, 24)) == ["1240", "1258", "1250"] and f("close", date(2026, 12, 24))[0] == "1315"
    assert f("preclose", D) == ["1540", "1558", "1550"] and f("close", D) == ["1615", "1900", "1840"]
    assert eg.pass_window("close", date(2026, 12, 25)) is None
    assert eg.last_closed_session(datetime(2026, 12, 24, 13, 20, tzinfo=eg.ET)) == date(2026, 12, 24)
    assert eg.last_closed_session(datetime(2026, 12, 17, 13, 20, tzinfo=eg.ET)) == date(2026, 12, 16)


def test_calendar_fallback_matches(monkeypatch):
    real = {d: eg.session_close(d) for d in (date(2026, 11, 27), date(2026, 12, 24), date(2026, 12, 17), date(2026, 12, 19))}
    monkeypatch.setitem(sys.modules, "exchange_calendars", None)
    assert {d: eg.session_close(d) for d in real} == real


def test_preclose_that_runs_past_the_close_sends_nothing(env, monkeypatch):
    env.hold("AAA", 30, 90); env.line("AAA", 95, 20)
    monkeypatch.setattr(ax, "intraday_last", lambda syms, strict=False: {"asof": "intraday", **{s: env.closes[s] for s in syms if s in env.closes}})
    assert env.run("--execute", "--preclose") == 0 and env.calls == []         # 現在是 16:20
    monkeypatch.setattr(eg, "now_et", lambda: CLOSE.replace(hour=15, minute=45))
    env.run("--execute", "--preclose")
    assert env.calls == [("sell", "AAA", 20, "day")]


# ── 8. 現金 ──
def test_unfilled_parking_sale_is_not_cash(env):
    env.state["cash"] = 4000; env.hold("AAA", 10, 100); env.hold("VOO", 20, 600, bucket="parking(ETF)")
    env.rest("R1", "BBB", "B", 30, 100, state="ORDER-REQUESTED")               # 已送出 $3,000 買單
    env.rest("V1", "VOO", "S", 7, 600)                                          # 還沒成交的 $4,200 賣單
    env.state["add_candidates"] = [cand()]
    env.run()
    assert not any(c[0] == "buy" for c in env.calls)
    assert env.out["leverage_gate"]["headroom_before"] == 1000 and env.out["cash_gate"]["cash_available"] == 1000


def test_partial_fill_counts_only_the_rest(env):
    env.rest("R1", "BBB", "B", 30, 100, filled=10.0, state="ORDER-PARTIAL-FILLED")
    env.run()
    assert env.out["leverage_gate"]["resting_buys"] == 2000


# ── 9、11. 撿回：名額整批算、財報日缺值 ──
def test_reentry_batch_respects_slots(tmp_path, monkeypatch, capsys):
    for n in ("STATE", "POS_STATE", "DECISIONS", "REGISTRY"):
        monkeypatch.setattr(rg, n, tmp_path / f"{n}.json")
    monkeypatch.setattr(rg, "ROOT", tmp_path)
    monkeypatch.setattr(rg, "today_et", lambda: D); monkeypatch.setattr(rg, "calibration", lambda: None)
    monkeypatch.setattr(rg, "candidates", lambda t: {k: {"exit": 100.0, "source": "thesis"} for k in ("AAA", "BBB", "CCC")})
    monkeypatch.setattr(rg, "classify", lambda tk, c, px, **k: {"ticker": tk, "kind": "reentry", "state": "ready", "close": px, "exit": 100.0, "vs_exit_pct": -15.0,
                        "branch": "low", "ev_pct": 40.0, "required_ev_pct": 25.0, "rev_up": 5, "rev_down": 0, "rev_n": 20, "ev_price": 119, "ev_forecast_date": "x"})
    pos = {"n_positions": 17, "max_positions": 18, "total_account_value": 200000, "cash": 50000, "positions": [], "embedded_leverage": {"breach": False}}

    def go(p, reg=None):
        rg.POS_STATE.write_text(json.dumps(p)); rg.REGISTRY.write_text(json.dumps(reg or {}))
        rg.cmd_live(type("A", (), {"asof": None, "prices": "AAA=85,BBB=85"})())
        return [o["symbol"] for o in json.loads(capsys.readouterr().out)["orders"]]
    assert len(go(pos)) == 1
    assert len(go({**pos, "n_positions": 16})) == 2
    assert go(pos, {"orders": {"X": {"symbol": "ZZZ", "transaction": "B", "sec_type": 1, "state": "ORDER-SUBMITTED"}}}) == []
    assert go({**pos, "embedded_leverage": {"breach": True}}) == []


# ── 10. 過期／停用的線 ──
@pytest.mark.parametrize("kw,told", [({"expires": "2026-12-12"}, True), ({"status": "disabled"}, False), ({"status": "triggered"}, False)])
def test_dead_lines_do_not_sell(env, kw, told):
    env.hold("AAA", 30, 90); env.line("AAA", 95, 20, **kw)
    env.run()
    assert env.calls == [] and any(s.get("expired") for s in env.out["skipped"]) is told


def test_line_expiring_today_still_works(env):
    env.hold("AAA", 30, 90); env.line("AAA", 95, 20, expires=D.isoformat())
    env.run()
    assert len(env.calls) == 1


# ── C4. 跑到一半按暫停 ──
def test_skip_pressed_midway_stops_before_next_order(env, monkeypatch):
    env.hold("AAA", 30, 90); env.line("AAA", 95, 20); env.hold("BBB", 30, 90); env.line("BBB", 95, 20)
    real = ax._ft_stock_order

    def first_then_skip(*a):
        r = real(*a); eg.skip_file(D.isoformat()).write_text("x"); return r
    monkeypatch.setattr(ax, "_ft_stock_order", first_then_skip)
    assert env.run() == 6 and len(env.calls) == 1
    env.calls.clear()
    assert env.run() == 6 and env.calls == []


# ── C7. 價格日期 ──
def test_missing_close_retries_then_skips(env, monkeypatch):
    env.hold("AAA", 30, 90); env.line("AAA", 95, 20); env.closes.pop("AAA")
    assert env.run() == 5 and "AAA" in env.out["reason"]
    monkeypatch.setenv("AUTO_EXEC_LAST_CALL", "1")
    env.run()
    assert env.calls == [] and any(s.get("no_price") for s in env.out["skipped"])


def test_dated_close_rejects_yesterday(monkeypatch):
    import pandas as pd
    import yfinance as yf
    px = pd.DataFrame({("Close", "AAA"): [98.0, float("nan")], ("Close", "SPY"): [600.0, 601.0]}, index=pd.to_datetime(["2026-12-16", "2026-12-17"]))
    monkeypatch.setattr(yf, "download", lambda *a, **k: px)
    got = ax.dated_close(["AAA", "SPY"], D)
    assert "AAA" not in got and got["SPY"] == 601.0 and "error" in ax.dated_close(["AAA"], date(2026, 12, 18))


def test_strict_intraday_rejects_old_quotes(monkeypatch):
    import pandas as pd
    import yfinance as yf
    now = pd.Timestamp.now(tz="UTC").floor("min")
    px = pd.DataFrame({("Close", "AAA"): [98.0, float("nan")], ("Close", "SPY"): [600.0, 601.0]}, index=[now - pd.Timedelta(minutes=45), now])
    monkeypatch.setattr(yf, "download", lambda *a, **k: px)
    got = ax.intraday_last(["AAA", "SPY"], strict=True)
    assert "AAA" not in got and got["SPY"] == 601.0 and ax.intraday_last(["AAA", "SPY"])["AAA"] == 98.0


# ── C8. 內嵌槓桿 ──
def test_leverage_breach_blocks_buys_but_not_sells(env):
    env.state["embedded_leverage"] = {"ratio": 1.08, "cap": 1.0, "breach": True}; env.state["cash"] = 30000
    env.hold("AAA", 10, 100); env.state["add_candidates"] = [cand()]; env.hold("BBB", 30, 90); env.line("BBB", 95, 20)
    env.run()
    assert env.calls == [("sell", "BBB", 20, "gt90")] and "槓桿" in env.why("AAA") and "槓桿" in env.why("VOO")


# ── C13. 跨日反轉 ──
def test_crossday_flags_written_and_direction_aware(env, tmp_path, monkeypatch):
    monkeypatch.setattr(cc, "OUT_DIR", tmp_path); monkeypatch.setattr(cc, "FLAGS_JSON", tmp_path / "cache" / "x.json")
    (tmp_path / "2026-12-16-telegram.txt").write_text("AAA 加碼\nBBB 減碼\n"); t = tmp_path / "2026-12-17-telegram.txt"; t.write_text("AAA 減碼\nBBB 加碼\n")
    cc.save(t, cc.check(t))
    d = json.loads((tmp_path / "cache" / "x.json").read_text())
    assert (d["date"], d["to_sell"], d["to_buy"]) == ("2026-12-17", ["AAA"], ["BBB"])
    env.hold("AAA", 30, 90); env.line("AAA", 95, 20); env.hold("BBB", 30, 90); env.line("BBB", 95, 20); env.xday = d
    env.run()
    assert env.calls == [("sell", "BBB", 20, "gt90")]
    env.xday = {**d, "date": "2026-12-16"}; env.calls.clear(); env.reg = {"orders": {}, "snapshot_at": NOW()}; env.broker.book.clear()
    env.run()
    assert len(env.calls) == 2                                                   # 昨天的結果不算


# ── C14. 解泊股數 ──
def test_unpark_is_capped_per_etf(env):
    (env.dir / "research" / "roster.json").write_text(json.dumps({"benchmark_parking": ["VOO"], "benchmark_slots": ["SMH"]}))
    env.state["cash"] = 0; env.hold("VOO", 1, 600, bucket="parking(ETF)"); env.hold("SMH", 8, 400, bucket="bench-slot(ETF)")
    env.run()
    assert env.calls == [("sell", "VOO", 1, "day"), ("sell", "SMH", 6, "day")]


# ── C15. R30 冷卻看成交日 ──
@pytest.mark.parametrize("order,ledger,buys", [
    (dict(state="ORDER-FULL-FILLED", filled=5.0, first_seen="2026-11-20", filled_on="2026-12-16"), None, 0),   # 很早掛、昨天才成交
    (dict(state="ORDER-CANCELLED", first_seen="2026-12-16"), None, 1),                                         # 撤掉的不算買過
    (dict(state="GONE-FILLED-OR-CANCELLED", first_seen="2026-12-16"), None, 1),
    (None, {"symbol": "AAA", "side": "BOUGHT", "date": "2026-12-10", "qty": 1}, 0),
    (None, {"symbol": "AAA", "side": "BOUGHT", "date": "2026-11-10", "qty": 1}, 1)])
def test_r30_cooldown_uses_fill_date(env, order, ledger, buys):
    env.hold("AAA", 10, 100); env.state["add_candidates"] = [cand()]
    if order:
        env.rest("O1", "AAA", "B", 5, 100, **order)
    if ledger:
        ax.LEDGER.write_text(json.dumps(ledger))
    env.run()
    assert sum(c[0] == "buy" and c[1] == "AAA" for c in env.calls) == buys


def test_stale_candidates_are_not_bought_nor_cancelled(env):
    env.hold("AAA", 10, 100); env.state["add_blocked"] = [{"symbol": "AAA", "why": "過舊"}]; env.rest("B1", "AAA", "B", 5, 95, rule_ref="R30")
    env.run()
    assert env.calls == []


# ── 快照 ──
def test_snapshot_marks_fill_date_and_gone_orders(tmp_path, monkeypatch):
    p = tmp_path / "reg.json"
    o = {"symbol": "AAA", "transaction": "B", "shares": 5, "filled": 0, "state": "ORDER-SUBMITTED", "first_seen": "2026-12-01", "last_seen": "2026-12-16", "sec_type": 1}
    p.write_text(json.dumps({"orders": {"A": dict(o), "B": {**o, "state": "ORDER-REQUESTED"}}, "snapshots": []}))
    monkeypatch.setattr(tl, "fetch_orders", lambda: {"items": [{"id": "A", "symbol": "AAA", "transaction": "B", "shares": 5, "filled": 5, "state": "ORDER-FULL-FILLED", "updated": "2026-12-01"}]})
    args = type("A", (), {"registry": p, "asof": None})()
    tl.cmd_snapshot_orders(args)
    r = json.loads(p.read_text())
    assert r["orders"]["A"]["filled_on"] == tl._today().isoformat() and r["orders"]["B"]["state"].startswith("GONE") and eg.fresh(r["snapshot_at"], 5)
    monkeypatch.setattr(tl, "fetch_orders", lambda: {"error": "session"})
    with pytest.raises(SystemExit):
        tl.cmd_snapshot_orders(args)


def test_user_ruling_orders_are_never_auto_cancelled(env):
    env.hold("AAA", 30, 100); env.rest("U1", "AAA", "S", 30, 171, rule_ref="user-ruling", rule_registered_at="2026-12-01")
    env.rest("L1", "AAA", "S", 5, 99, rule_ref="user-close-line", rule_registered_at="2026-12-01")
    env.run()
    assert env.calls == [("cancel", "L1")]
