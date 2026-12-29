#!/usr/bin/env python3
"""manual_check.py — 你自己下的單：下單前在手機查、下單後當天對規則（2026-12-29 用戶「修」）

起因（/trade-review 2026-12-28）：在券商 App 直接下的市價加碼有的高於 R40 急漲上限、有的標的有未結旗標。
`chase_limit.py` 只在互動 session 下單前跑；App 下單沒有任何東西經手，兩週後檢討才看到。

**App 的單系統擋不了**（市價單送出就成交，也不撤你自己掛的單）。能做的是兩件事：
  pre   下單前：把代號傳給 Telegram bot（例：「FN」或「買 FN AMD」），幾秒內回 急漲上限／未結旗標／買方鎖／可動用現金。
        互動 session 收到「買 X」也跑這支（取代單跑 chase_limit.py）。
  scan  下單後：收盤前後與簡報跑完各掃一次訂單登記檔，找出不是系統掛的個股買單（在掛或今天成交），逐筆對同一組規則。
        每張單在掛時處理一次、成交時再一次：事實寫進當天 journal；有超出規則的才發一則 Telegram（沒超出不吵）。
  reason 回覆那則 Telegram 寫一句理由 → 記進當天 journal（/trade-review 的「當時理由」不必兩週後回想）。

「不是系統掛的」= 訂單登記檔沒有 rule_ref，單號也不在 plan.md、撿回閘門的起手單、自動執行紀錄裡。
**不看 journal**：簡報常把你的 App 單連完整單號寫進 journal，看了就會漏掉早上下的單。系統掛單漏跑 register-order 會被誤報成你的單。
ETF、停泊與現金等價物不查。只查買單：賣出沒有 R40。display-only，不下單、不撤單、不改任何閘門。

Usage（pre／scan 要連網抓收盤價；用 uv 時路徑寫絕對路徑，--directory 會換工作目錄）:
  uv run --directory tools python3 "$PWD/tools/manual_check.py" pre FN AMD [--telegram]
  uv run --directory tools python3 "$PWD/tools/manual_check.py" scan [--dry-run] [--asof YYYY-MM-DD]
  python3 tools/manual_check.py reason --mid <訊息 id> --text "<理由>"
  python3 tools/manual_check.py selftest
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import warnings
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import exec_gates as eg  # noqa: E402
from chase_limit import CAP_PCT, cap_from_closes, session_date  # noqa: E402

REGISTRY = ROOT / "research" / "order-registry.json"
POS_STATE = ROOT / "research" / "position-state.json"
FLAGS = ROOT / "research" / "position-flags.json"
ROSTER = ROOT / "research" / "roster.json"
LEFTSIDE = ROOT / "research" / "leftside-list.json"
STATE = ROOT / "briefing-out" / "cache" / "manual-check.json"
JOURNAL = ROOT / "journal"
ET = ZoneInfo("America/New_York")
CASH_BUFFER = 8000.0          # R24 固定緩衝
MAX_WEIGHT_PCT = 10.0         # 單一個股硬線
LOOKBACK_DAYS = 3             # 只看最近幾天掛的／成交的單
JOURNAL_HEAD = "## 你自己下的單（manual_check.py，機械紀錄）"
REASON_HEAD = "## 你自己下的單：理由"
TICKER_RE = re.compile(r"^[A-Z.]{1,6}$")


def now_et() -> datetime:
    return datetime.now(ET)


def jload(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def jsave(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def not_stock() -> set:
    try:
        from fill_shadow import _etfs  # noqa: PLC0415
        return _etfs()
    except Exception:  # noqa: BLE001
        r = jload(ROSTER, {})
        return {str(x).upper() for k in ("cash_equivalents", "benchmark_parking", "benchmark_slots", "passive_sleeve") for x in r.get(k) or []}


def _stamp(ts: str) -> str:
    """守門程式的抓價時間（UTC）→ 美東「MM/DD HH:MM ET」；只有日期就原樣回。"""
    try:
        return datetime.fromisoformat(ts).astimezone(ET).strftime("%m/%d %H:%M ET") if "T" in ts else ts
    except ValueError:
        return ts[:16]


def context() -> dict:
    pos = jload(POS_STATE, {})
    return {"pos": {p.get("symbol"): p for p in pos.get("positions") or []},
            "cash": pos.get("cash") or 0.0, "pending": pos.get("pending_buy_notional") or 0.0,
            "total": pos.get("total_account_value") or 0.0, "asof": _stamp(pos.get("live_at") or pos.get("asof") or ""),
            "flags": [f for f in jload(FLAGS, {"flags": []}).get("flags", []) if f.get("status") in ("open", "forced")],
            "leftside": set((jload(LEFTSIDE, {}) or {}).get("positions") or {})}


def fetch_closes(tickers: list[str]) -> dict[str, list]:
    """ticker → [(date, close)]（還原分割、不還原配息，與 R40 同口徑）。抓不到的不在回傳裡。"""
    import yfinance as yf  # noqa: PLC0415
    warnings.filterwarnings("ignore")
    out = {}
    for t in tickers:
        try:
            h = yf.Ticker(t.replace(".", "-")).history(period="1mo", auto_adjust=False)["Close"].dropna()
            out[t] = [(i.date(), float(v)) for i, v in h.items()]
        except Exception:  # noqa: BLE001
            continue
    return out


def check(tk: str, price: float | None, ses: date, rows: list | None, ctx: dict, *, notional: float = 0.0, filled: bool = False) -> dict:
    """純判定。回 {breaches: [白話], info: [白話], cap}。breaches 非空 = 超出規則。"""
    br, info, cap = [], [], None
    got = cap_from_closes(rows or [], ses)
    if got and price:
        cap, base = got
        if price > cap:
            br.append(f"高於急漲上限 {cap:.2f}（{price / cap - 1:+.1%}）")
        else:
            info.append(f"急漲上限 {cap:.2f}（{base.strftime('%m/%d')} 收盤 ×{1 + CAP_PCT / 100:.2f}），在上限內")
    elif price:
        info.append("急漲上限算不出來（收盤資料不足）")
    fl = [f for f in ctx["flags"] if f.get("ticker") == tk and (f.get("opened") or "") <= ses.isoformat()]     # 下單之後才開的旗標不算
    if fl:
        br.append("有未結旗標 " + "、".join(f"{f['id']}（期限 {f.get('deadline')}）" for f in fl))
    p = ctx["pos"].get(tk) or {}
    if p.get("buy_locked"):
        br.append(f"買方鎖：{str(p['buy_locked'])[:60]}")
    w = p.get("weight_pct") or 0.0
    add_w = (notional / ctx["total"] * 100) if ctx["total"] and not filled else 0.0      # 已成交的單，守門更新後權重已含這筆
    if w + add_w > MAX_WEIGHT_PCT:
        br.append(f"單檔權重 {w + add_w:.1f}% 超過 10% 硬線")
    if tk in ctx["leftside"] and p.get("leftside_building"):
        info.append("左側建倉期：加碼原本走決定卡（R38）")
    return {"breaches": br, "info": info, "cap": cap}


def headroom(ctx: dict) -> float:
    return ctx["cash"] - ctx["pending"] - CASH_BUFFER


# ── pre：下單前查 ─────────────────────────────────────────────────────────
def pre_text(tickers: list[str], ctx: dict, closes: dict, ses: date) -> str:
    out = []
    for tk in tickers:
        rows = closes.get(tk)
        if not rows:
            out.append(f"{tk}：查不到報價，代號對嗎？")
            continue
        last = rows[-1][1]
        got = cap_from_closes(rows, ses)
        lines = [f"{tk} 下單前檢查（{now_et().strftime('%H:%M')} ET）"]
        if got:
            cap, base = got
            if last > cap:
                lines.append(f"⚠️ 急漲上限 {cap:.2f}，最近價 {last:.2f}（高 {last / cap - 1:.1%}）→ 限價掛 {cap:.2f} 以下、當日單，沒成交明天重查")
            else:
                lines.append(f"急漲上限 {cap:.2f}，最近價 {last:.2f}，在上限內")
        else:
            lines.append("急漲上限算不出來（收盤資料不足）")
        res = check(tk, None, ses, rows, ctx)
        lines += [f"⚠️ {b}" for b in res["breaches"]] or ["旗標、買方鎖：無"]
        p = ctx["pos"].get(tk)
        if p:
            lines.append(f"目前持有 {p.get('qty'):g} 股，占 {p.get('weight_pct')}%")
        lines += res["info"]
        out.append("\n".join(lines))
    h = headroom(ctx)
    tail = f"可動用現金 ${max(h, 0):,.0f}（現金 ${ctx['cash']:,.0f}，扣在掛買單與 $8,000 緩衝；{ctx['asof']} 的持倉資料）"
    if h <= 0:
        tail = "⚠️ " + tail + " → 再買會吃到緩衝"
    return "\n\n".join(out + [tail])


def cmd_pre(a) -> int:
    tickers = [t.upper() for t in a.tickers if TICKER_RE.match(t.upper())][:4]
    if not tickers:
        print("沒有可查的代號")
        return 1
    text = pre_text(tickers, context(), fetch_closes(tickers), session_date(now_et()))
    print(text)
    if a.telegram:
        import send_briefing as sb  # noqa: PLC0415
        sb.load_env()
        sb.send_telegram_message(text)
    return 0


# ── scan：下單後對規則 ────────────────────────────────────────────────────
def user_buys(orders: dict, refs: set, today: date, skip: set) -> list[dict]:
    """不是系統掛的個股買單：在掛，或最近 LOOKBACK_DAYS 天內成交。"""
    cut = (today - timedelta(days=LOOKBACK_DAYS)).isoformat()
    out = []
    for oid, o in orders.items():
        sym = (o.get("symbol") or "").upper()
        if o.get("transaction") != "B" or o.get("sec_type") != 1 or sym in skip or o.get("rule_ref") or oid.split("-")[-1] in refs:
            continue
        state = (o.get("state") or "").upper()
        filled = "FILLED" in state and (o.get("filled") or 0) > 0
        if state == "ORDER-UPDATED" or not (filled or eg.is_open(o)):           # 改過價的舊單號（新單號另有一筆）、已撤、被退
            continue
        day = eg.fill_date(o) if filled else (o.get("last_seen") or o.get("first_seen"))   # 舊紀錄沒有 filled_on → 最後看到的日子
        if not day or not (cut <= day <= today.isoformat()) or (not filled and day < today.isoformat()):     # 在掛的要今天還看得到
            continue
        qty = o.get("filled") if filled else o.get("shares")
        px = o.get("avg_exe_price") if filled else (o.get("limit_price") or None)
        out.append({"order_id": oid, "symbol": sym, "qty": qty, "price": px, "filled": filled, "date": day,
                    "market": not filled and not o.get("limit_price")})
    return sorted(out, key=lambda x: (x["date"], x["symbol"]))


def tail4(oid: str) -> str:
    return oid.split("-")[-1]


def order_line(u: dict, res: dict) -> str:
    what = f"{u['symbol']} 買 {u['qty']:g} 股 @{u['price']:.2f}" if u["price"] else f"{u['symbol']} 買 {u['qty']:g} 股（市價單）"
    st = "已成交" if u["filled"] else "還在掛"
    return f"{what}（{st}，單號末四碼 {tail4(u['order_id'])}）：" + ("；".join(res["breaches"]) if res["breaches"] else "沒有超出規則") \
        + ("。" + "；".join(res["info"]) if res["info"] else "")


def journal_append(day: str, head: str, lines: list[str]) -> None:
    """寫進當天 journal 的指定小節（沒有就建在檔尾）。完整單號不寫——歸因程式會把 journal 裡的完整單號當成系統單。"""
    import journal_stub as js  # noqa: PLC0415
    path = JOURNAL / f"{day}.md"
    txt = path.read_text(encoding="utf-8") if path.exists() else js.build(day, snapshot=day == now_et().date().isoformat())
    if head not in txt:
        txt = txt.rstrip("\n") + f"\n\n{head}\n"
    pre, post = txt.split(head, 1)
    body, sep, rest = post.partition("\n## ")
    body = body.rstrip("\n") + "\n" + "\n".join(lines) + "\n"
    path.write_text(pre + head + body + (("\n## " + rest) if sep else ""), encoding="utf-8")


def cmd_scan(a) -> int:
    import journal_stub as js  # noqa: PLC0415
    today = date.fromisoformat(a.asof) if a.asof else now_et().date()
    state = jload(STATE, {"orders": {}, "notices": {}})
    todo = [u for u in user_buys(jload(REGISTRY, {}).get("orders") or {}, js.system_refs(), today, not_stock())
            if (state["orders"].get(u["order_id"]) or {}).get("filled") != u["filled"]       # 在掛 → 成交 會再看一次
            and not (state["orders"].get(u["order_id"]) or {}).get("filled")]
    if not todo:
        print(json.dumps({"asof": today.isoformat(), "new": 0}, ensure_ascii=False))
        return 0
    ctx = context()
    closes = fetch_closes(sorted({u["symbol"] for u in todo}))
    rows_out, bad = [], []
    for u in todo:
        rows = closes.get(u["symbol"])
        px = u["price"] or (rows[-1][1] if rows else None)
        res = check(u["symbol"], px, date.fromisoformat(u["date"]) if u["filled"] else session_date(now_et()), rows, ctx,
                    notional=(px or 0) * (u["qty"] or 0), filled=u["filled"])
        line = order_line({**u, "price": px}, res)
        rows_out.append({**u, "breaches": res["breaches"], "line": line})
        if res["breaches"]:
            bad.append(line)
    h = headroom(ctx)
    cash_line = f"現金 ${ctx['cash']:,.0f}，扣在掛買單後低於 $8,000 緩衝（差 ${-h:,.0f}）" if h < 0 else None
    out = {"asof": today.isoformat(), "new": len(rows_out), "breaching": len(bad), "orders": rows_out, "cash_below_buffer": cash_line}
    if a.dry_run:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 2 if bad else 0
    by_day: dict[str, list[str]] = {}
    for r in rows_out:
        by_day.setdefault(r["date"], []).append("- " + r["line"])
    for day, lines in by_day.items():
        journal_append(day, JOURNAL_HEAD, lines + ([f"- {cash_line}"] if cash_line and day == today.isoformat() else []))
    mid = None
    if bad or cash_line:
        open_n = sum(1 for r in rows_out if r["breaches"] and not r["filled"])
        msg = ["你自己下的單，有超出規則的（App 的單系統擋不了，只能當天告訴你）"] + (bad or [r["line"] for r in rows_out]) + ([cash_line] if cash_line else [])
        msg.append("→ 動作：" + ("還在掛的單要不要改價由你決定；" if open_n else "") + "已成交的不用處理，已記進日誌與影子帳。"
                   "回覆這則訊息寫一句理由，會記進當天日誌。")
        msg.append("下次下單前把代號傳給我（例：FN），先看上限與旗標。")
        try:
            import send_briefing as sb  # noqa: PLC0415
            sb.load_env()
            mid = sb.send_telegram_message("\n".join(msg))
        except Exception as e:  # noqa: BLE001
            out["telegram_error"] = str(e)[:160]
    for r in rows_out:
        state["orders"][r["order_id"]] = {"date": r["date"], "symbol": r["symbol"], "filled": r["filled"], "breaches": r["breaches"],
                                         "at": now_et().isoformat(timespec="seconds")}
    if mid:
        state["notices"][str(mid)] = {"date": max(by_day), "tickers": sorted({r["symbol"] for r in rows_out if r["breaches"] or not bad})}
    jsave(STATE, state)
    out["message_id"] = mid
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 2 if bad or cash_line else 0


# ── reason：回覆的理由進 journal ──────────────────────────────────────────
def cmd_reason(a) -> int:
    n = (jload(STATE, {}).get("notices") or {}).get(str(a.mid))
    if not n:
        print(json.dumps({"action": "not_found", "mid": a.mid}, ensure_ascii=False))
        return 1
    text = " ".join(a.text.split())[:500]
    journal_append(n["date"], REASON_HEAD, [f"- {'、'.join(n['tickers'])}（你 {now_et().strftime('%m/%d %H:%M')} ET 在 Telegram 回覆）：{text}"])
    print(json.dumps({"action": "recorded", "date": n["date"], "tickers": n["tickers"]}, ensure_ascii=False))
    return 0


def selftest(_a) -> int:
    d0 = date(2026, 12, 14)
    rows = [(d0 + timedelta(days=i), 100.0 + i) for i in range(6)]          # 12/14..12/19；12/21 的五個交易日前 = 12/15（101）
    ctx = {"pos": {"AMD": {"symbol": "AMD", "weight_pct": 2.2, "qty": 10, "buy_locked": None},
                   "FN": {"symbol": "FN", "weight_pct": 9.5, "qty": 3, "leftside_building": True, "buy_locked": "R28a：自峰 −9%"}},
           "cash": 5000.0, "pending": 0.0, "total": 200000.0, "asof": "2026-12-21T11:00",
           "flags": [{"id": "AMD:r28b", "ticker": "AMD", "deadline": "2027-01-06", "status": "open"}], "leftside": {"FN"}}
    ses = date(2026, 12, 21)
    assert not any("旗標" in b for b in check("AMD", 120.0, date(2026, 12, 1), rows, {**ctx, "flags": [{**ctx["flags"][0], "opened": "2026-12-15"}]})["breaches"])
    r = check("AMD", 120.0, ses, rows, ctx)
    assert abs(r["cap"] - 111.1) < 1e-6 and len(r["breaches"]) == 2 and "急漲上限 111.10" in r["breaches"][0] and "AMD:r28b" in r["breaches"][1], r
    r = check("XYZ", 110.0, ses, rows, ctx)
    assert not r["breaches"] and "在上限內" in r["info"][0], r
    r = check("FN", 105.0, ses, rows, ctx, notional=2000.0)
    assert any("買方鎖" in b for b in r["breaches"]) and any("10% 硬線" in b for b in r["breaches"]) and "決定卡" in r["info"][-1], r
    assert not any("10% 硬線" in b for b in check("FN", 105.0, ses, rows, ctx, notional=2000.0, filled=True)["breaches"])
    assert headroom(ctx) == -3000.0
    t = pre_text(["AMD", "ZZZ"], ctx, {"AMD": rows}, ses)
    assert "急漲上限 111.10" in t and "AMD:r28b" in t and "ZZZ：查不到報價" in t and "吃到緩衝" in t, t
    orders = {
        "G1-0001": {"symbol": "FN", "transaction": "B", "sec_type": 1, "state": "ORDER-FULL-FILLED", "filled": 10, "avg_exe_price": 130.0, "filled_on": "2026-12-21"},
        "G1-0002": {"symbol": "FN", "transaction": "B", "sec_type": 1, "state": "ORDER-FULL-FILLED", "filled": 6, "avg_exe_price": 120.0, "filled_on": "2026-12-21", "rule_ref": "R38"},
        "G1-0003": {"symbol": "VOO", "transaction": "B", "sec_type": 1, "state": "ORDER-FULL-FILLED", "filled": 2, "avg_exe_price": 670.0, "filled_on": "2026-12-21"},
        "G1-0004": {"symbol": "AMD", "transaction": "B", "sec_type": 1, "state": "ORDER-OPEN", "shares": 3, "limit_price": 125.0, "last_seen": "2026-12-21"},
        "G1-0005": {"symbol": "SEI", "transaction": "S", "sec_type": 1, "state": "ORDER-FULL-FILLED", "filled": 5, "avg_exe_price": 70.0, "filled_on": "2026-12-21"},
        "G1-0006": {"symbol": "STRL", "transaction": "B", "sec_type": 1, "state": "ORDER-FULL-FILLED", "filled": 13, "avg_exe_price": 90.0, "filled_on": "2026-12-21"},
        "G1-0007": {"symbol": "NET", "transaction": "B", "sec_type": 1, "state": "ORDER-OPEN", "shares": 4, "limit_price": 300.0, "last_seen": "2026-12-18"},
        "G1-0008": {"symbol": "MU", "transaction": "B", "sec_type": 1, "state": "ORDER-CANCELLED", "shares": 4, "limit_price": 300.0, "last_seen": "2026-12-21"},
        "G1-0009": {"symbol": "MU", "transaction": "B", "sec_type": 1, "state": "ORDER-UPDATED", "shares": 4, "limit_price": 300.0, "last_seen": "2026-12-21"},
        "G1-0010": {"symbol": "NET", "transaction": "B", "sec_type": 1, "state": "ORDER-FULL-FILLED", "filled": 4, "avg_exe_price": 95.0,
                    "filled_on": None, "first_seen": "2026-12-20", "last_seen": "2026-12-20"},      # 舊紀錄：沒有 filled_on
    }
    got = user_buys(orders, {"0006"}, ses, {"VOO"})
    assert [(u["order_id"], u["filled"]) for u in got] == [("G1-0010", True), ("G1-0004", False), ("G1-0001", True)], got
    line = order_line(got[2], check("FN", 130.0, ses, rows, ctx, filled=True))
    assert "單號末四碼 0001" in line and "G1-0001" not in line, line
    print("selftest ok")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="你自己下的單：下單前查、下單後對規則")
    sub = p.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("pre", help="下單前查：急漲上限／旗標／買方鎖／可動用現金")
    pr.add_argument("tickers", nargs="+")
    pr.add_argument("--telegram", action="store_true", help="結果另外發一則 Telegram")
    sc = sub.add_parser("scan", help="掃訂單登記檔裡不是系統掛的個股買單，對規則；有超出的發 Telegram")
    sc.add_argument("--dry-run", action="store_true", help="只印，不寫 journal、不發訊息、不記已處理")
    sc.add_argument("--asof", default=None)
    rs = sub.add_parser("reason", help="把回覆的理由記進 journal")
    rs.add_argument("--mid", required=True)
    rs.add_argument("--text", required=True)
    sub.add_parser("selftest")
    a = p.parse_args()
    return {"pre": cmd_pre, "scan": cmd_scan, "reason": cmd_reason, "selftest": selftest}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
