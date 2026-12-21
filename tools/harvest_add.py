#!/usr/bin/env python3
"""R41 認列桶確認加碼（2026-12-21 用戶「修認列桶加碼機制」）。

缺口：起手倉只有 1–1.3%，買強加碼（R30）自 2026-11-06 起只限信念桶，左側名單有第三批（R38），
其餘認列桶部位買了之後沒有任何加碼的路——秋季修正後進場的六檔合計只占帳戶 8%（FN 0.5%、CLS 1.5%）。

做法（比照 R38 第三批，只送決定卡、不下單）：認列桶、非左側建倉期的部位，同時滿足
  持有 ≥ 14 天且 ≤ 183 天、還沒減碼過、未實現 ≥ +3%、站上 50 日線、30 日修正上修 > 下修、
  沒有買方鎖／財報窗／未結旗標／虧損預算、不在最弱兩檔、板塊 ETF 沒有延伸（R31）、加完 ≤ 3%
→ 送一張「加 1%（上限 $3,000）」的決定卡，每個部位只問一次。
限價 = 即時價與 R40 急漲上限（五個交易日前收盤 ×1.10）取低者：漲太快就變成掛在下面等回檔的單，7 天沒成交撤。
每張卡同時登影子 cf-harvest-add，30 天後機械計分；按不按都算樣本。
已經被梯級停利（R8）賣過的部位不問——系統在賣的東西不同時買。

  python3 tools/harvest_add.py run [--dry-run]     # reentry_ev_runner.sh 收盤後每天跑
  python3 tools/harvest_add.py status
  python3 tools/harvest_add.py selftest
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
POS = ROOT / "research" / "position-state.json"
ROSTER = ROOT / "research" / "roster.json"
STATE = ROOT / "research" / "harvest-add.json"

ADD_PCT, ADD_CAP_USD = 0.01, 3000.0      # 一次加帳戶 1%；$3,000 = T6.5 無人值守新增曝險上限
POS_CAP_PCT = 3.0                        # 加完單檔不超過 3%（同 R38）
MIN_DAYS, PHASE_DAYS = 14, 183
MIN_UNREAL_PCT = 3.0                     # 同 R30
CASH_BUFFER = 8000.0
BUCKET = "認列"


def jload(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def check(p: dict, ps: dict, asked: dict) -> tuple[bool, str]:
    """這個部位現在該不該送加碼卡。回 (要不要, 原因)。"""
    sym = p.get("symbol")
    if p.get("bucket") != BUCKET:
        return False, "不是認列桶"
    if p.get("leftside_building"):
        return False, "左側建倉期，走 R38 第三批"
    rec = asked.get(sym)
    if rec and rec.get("open_since") == p.get("open_since"):
        return False, f"這個部位已問過（{rec.get('date')}）"
    if (p.get("cum_sold_pct") or 0) > 0:
        return False, f"已減碼 {p['cum_sold_pct']:g}%，系統在賣的不同時買"
    days = p.get("days_held") or 0
    if days < MIN_DAYS:
        return False, f"持有 {days} 天，未滿 {MIN_DAYS} 天"
    if days > PHASE_DAYS:
        return False, f"持有 {days} 天，超過 {PHASE_DAYS} 天"
    unreal = p.get("unrealized_pct")
    if unreal is None or unreal < MIN_UNREAL_PCT:
        return False, f"未實現 {unreal}%，未達 +{MIN_UNREAL_PCT:g}%"
    if not p.get("above_sma50"):
        return False, "還在 50 日線下"
    up, dn = p.get("rev_up_30d"), p.get("rev_down_30d")
    if up is None or dn is None or not up > dn:
        return False, f"30 日修正 {up}↑:{dn}↓，不是上修多於下修"
    if p.get("buy_locked"):
        return False, f"買方鎖：{p['buy_locked']}"
    if p.get("in_earnings_window"):
        return False, "財報前後 48 小時"
    if p.get("open_flags"):
        return False, "有未結旗標"
    if p.get("loss_budget_hit"):
        return False, "單名虧損預算已用完（R28c）"
    if sym in {w.get("symbol") for w in ps.get("weakest_two") or []}:
        return False, "在最弱兩檔裡"
    gate = (ps.get("sector_gate") or {}).get(p.get("sector_etf") or "", {})
    if gate.get("extended"):
        return False, f"{p.get('sector_etf')} 高於 50 日線 {gate.get('ext_sma50_pct')}%（R31），不追"
    w = p.get("weight_pct") or 0
    if w + ADD_PCT * 100 > POS_CAP_PCT + 0.05:
        return False, f"權重 {w:g}%，加 1% 會超過 {POS_CAP_PCT:g}%"
    if (ps.get("embedded_leverage") or {}).get("breach"):
        return False, "內嵌槓桿超過 1.00（C7）"
    return True, "條件全過"


def chase_cap(sym: str) -> float | None:
    """R40 上限（五個交易日前收盤 ×1.10）。抓不到就回 None，卡片只寫即時價。"""
    try:
        r = subprocess.run(["uv", "run", "--directory", str(TOOLS), "python3", str(TOOLS / "chase_limit.py"), sym],
                           capture_output=True, text=True, timeout=120, cwd=ROOT)
        for line in r.stdout.splitlines():
            if line.startswith("{"):
                return float(json.loads(line)["max_limit"])
    except Exception:  # noqa: BLE001
        pass
    return None


def parking(ps: dict, shortfall: float) -> dict | None:
    names = jload(ROSTER, {}).get("benchmark_parking") or []
    held = [p for p in ps.get("positions", []) if p.get("symbol") in names and (p.get("last") or 0) > 0 and (p.get("qty") or 0) > 0]
    if not held:
        return None
    p = max(held, key=lambda x: x["last"] * x["qty"])
    sh = int(-(-shortfall // p["last"]))
    return {"symbol": p["symbol"], "shares": sh, "est_usd": round(sh * p["last"], 2)} if 1 <= sh <= p["qty"] else None


def card(p: dict, ps: dict, cap: float | None, today: date) -> dict | None:
    total, last, sym = ps.get("total_account_value") or 0, p["last"], p["symbol"]
    px = min(last, cap) if cap else last
    sh = int(min(total * ADD_PCT, ADD_CAP_USD) // px) if px else 0
    if sh < 1:
        return None
    cost = sh * px
    head = (ps.get("cash") or 0) - (ps.get("pending_buy_notional") or 0) - CASH_BUFFER
    fund_txt = ""
    if cost > head:
        src = parking(ps, cost - max(head, 0))
        if not src:
            return None
        fund_txt = f"；可動用現金只有 ${max(head, 0):,.0f}，不足的部分先賣約 {src['shares']} 股 {src['symbol']}（約 ${src['est_usd']:,.0f}），成交後才買"
    lim_txt = (f"限價取即時價與 ${cap:,.2f}（五個交易日前收盤 ×1.10）較低者" if cap else "限價用即時價")
    chase = f"現價比急漲上限 ${cap:,.2f} 高 {last / cap - 1:+.0%}，按買會變成掛在下面等回檔的單。" if cap and last > cap else ""
    w = p.get("weight_pct") or 0
    return {"id": f"{today:%Y%m%d}-{sym.lower()}-add", "ticker": sym, "shares": sh, "price": last, "size_usd": round(cost),
            "question": f"{sym} 進場後走強（{p['unrealized_pct']:+.0f}%），要不要加碼約 {sh} 股、${cost:,.0f}（加完約 {w + cost / total * 100:.1f}%）？",
            "detail": f"認列桶，{p.get('open_since')} 進場，成本 {p.get('unit_cost')}，現價 {last}，權重 {w:g}%；30 日獲利修正 {p['rev_up_30d']:g} 上修、{p['rev_down_30d']:g} 下修；已站上 50 日線。{chase}"
                      f"同一個部位只問這一次，單檔加碼上限 {POS_CAP_PCT:g}%（R41）",
            "options": [f"buy=加碼 {sh} 股=下一次早上簡報掛 {sh} 股長效限價買單，{lim_txt}；7 天沒成交撤單{fund_txt}",
                        "skip=這次不加=不下單，維持現有部位，這個部位之後不再問"],
            "expires": (today + timedelta(days=5)).isoformat()}


def sh_run(args: list[str], dry: bool) -> bool:
    print(("[dry-run] " if dry else "") + " ".join(args[1:7]) + " …")
    if dry:
        return False
    r = subprocess.run(args, cwd=ROOT, check=False, capture_output=True, text=True)
    if r.returncode != 0:
        print(f"  rc={r.returncode} {(r.stderr or r.stdout)[-200:]}")
    return r.returncode == 0


def cmd_run(a) -> int:
    ps, state = jload(POS, {}), jload(STATE, {"asked": {}})
    asked, today, sent = state.setdefault("asked", {}), date.today(), 0
    held = {p.get("symbol"): p.get("open_since") for p in ps.get("positions", [])}
    for sym in [s for s, r in asked.items() if held.get(s) != r.get("open_since")]:   # 出場或重新進場 → 清掉舊紀錄
        asked.pop(sym)
    for p in ps.get("positions", []):
        if p.get("bucket") != BUCKET:
            continue
        ok, why = check(p, ps, asked)
        if not ok:
            print(f"{p['symbol']}: 不送卡——{why}")
            continue
        c = card(p, ps, chase_cap(p["symbol"]), today)
        if not c:
            print(f"{p['symbol']}: 條件全過，但金額不足一股或沒有夠賣的停泊 ETF")
            continue
        cmd = ["python3", "tools/decision_ledger.py", "add", "--id", c["id"], "--ticker", c["ticker"], "--question", c["question"],
               "--detail", c["detail"], "--expires", c["expires"]]
        for o in c["options"]:
            cmd += ["--option", o]
        if a.dry_run:
            print(json.dumps(c, ensure_ascii=False, indent=1))
        if sh_run(cmd, a.dry_run):
            sh_run(["python3", "tools/shadow_signals.py", "record", "--kind", "cf-harvest-add", "--ticker", c["ticker"], "--price", str(c["price"]),
                    "--size", str(c["size_usd"]), "--correct-if", "under",
                    "--note", f"R41 認列桶確認加碼卡 {c['id']}：假設以 {c['price']} 加 {c['shares']} 股；按不按都計分"], False)
            asked[c["ticker"]] = {"open_since": p.get("open_since"), "date": today.isoformat(), "price": c["price"], "shares": c["shares"], "card": c["id"]}
            sent += 1
    if not a.dry_run:
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"認列桶確認加碼：送出 {sent} 張卡")
    return 0


def cmd_status(_a) -> int:
    ps, state = jload(POS, {}), jload(STATE, {"asked": {}})
    for p in ps.get("positions", []):
        if p.get("bucket") == BUCKET:
            ok, why = check(p, ps, state.get("asked", {}))
            print(f"{p['symbol']:6s} {'✅ 會送卡' if ok else '—'} {why}")
    return 0


def selftest(_a) -> int:
    base = {"symbol": "SEI", "bucket": "認列", "leftside_building": False, "open_since": "2026-12-11", "cum_sold_pct": 0.0, "days_held": 14,
            "unrealized_pct": 16.0, "above_sma50": True, "rev_up_30d": 4.0, "rev_down_30d": 3.0, "buy_locked": None, "in_earnings_window": False,
            "open_flags": [], "loss_budget_hit": False, "sector_etf": "SPY", "weight_pct": 1.47, "last": 71.76, "unit_cost": 61.85, "qty": 46}
    ps = {"total_account_value": 224000, "cash": 13800, "pending_buy_notional": 0, "weakest_two": [{"symbol": "CRDO"}],
          "sector_gate": {"SPY": {"extended": False}, "SMH": {"extended": True, "ext_sma50_pct": 6.0}},
          "positions": [base, {"symbol": "VOO", "last": 670.0, "qty": 86, "bucket": "parking(ETF)"}]}
    assert check(base, ps, {}) == (True, "條件全過")
    for k, v in [("bucket", "信念"), ("leftside_building", True), ("cum_sold_pct", 17.6), ("days_held", 13), ("days_held", 200), ("unrealized_pct", 2.0),
                 ("above_sma50", False), ("rev_down_30d", 4.0), ("rev_up_30d", None), ("buy_locked", "R23"), ("in_earnings_window", True),
                 ("open_flags", ["x"]), ("loss_budget_hit", True), ("symbol", "CRDO"), ("sector_etf", "SMH"), ("weight_pct", 2.22)]:
        assert check({**base, k: v}, ps, {})[0] is False, k
    assert check(base, ps, {"SEI": {"open_since": "2026-12-11", "date": "2026-12-25"}})[0] is False
    assert check(base, ps, {"SEI": {"open_since": "2026-09-01", "date": "2026-09-20"}})[0] is True     # 重新進場的新部位可以再問
    assert check(base, {**ps, "embedded_leverage": {"breach": True}}, {})[0] is False
    c = card(base, ps, None, date(2026, 12, 25))
    assert c["shares"] == 31 and c["id"] == "20261225-sei-add" and "賣約" not in c["options"][0]       # $2,240 ÷ 71.76
    c = card(base, ps, 65.83, date(2026, 12, 25))
    assert c["shares"] == 34 and "65.83" in c["options"][0] and "等回檔" in c["detail"]
    c = card(base, {**ps, "cash": 9000}, None, date(2026, 12, 25))
    assert "先賣約 2 股 VOO" in c["options"][0]
    assert card(base, {**ps, "cash": 9000, "positions": [base]}, None, date(2026, 12, 25)) is None
    assert card({**base, "last": 5000.0}, ps, None, date(2026, 12, 25)) is None
    print("selftest ok")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--dry-run", action="store_true")
    sub.add_parser("status")
    sub.add_parser("selftest")
    a = ap.parse_args()
    return {"run": cmd_run, "status": cmd_status, "selftest": selftest}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
