#!/usr/bin/env python3
"""leftside_scan.py — 左側名單：獲利預估在上修、股價還沒動（2026-12-03 用戶「更早找到還沒開始動的股票」「你想辦法挖掘、維護名單」）

Why：2026 秋季修正後，用戶的結論是「買的價錢要夠便宜、願意等久一點」。既有發現層（discovery_scan.py，R34）找的是
「已經轉強」的名字（63 日對 SPY ≥ +15pp），等於股價已反映；這支找相反的一邊：盈餘預期在升、價格落後。
名單自己維護：每次掃描重算，條件還在就留、條件消失就掉，不靠人手增刪。

定義（2026-12-03 寫死；要改先寫理由，只在前瞻帳上驗，不回測挑參數——同 feedback/discovery-layer.md 的規矩）：
  宇宙   briefing-out/cache/universe.json（11 板塊各前 45 大 + SA 榜 + bench，約 600 檔），扣掉在倉
  價格落後  距 52 週收盤高 ≤ −20%，且 63 日對 SPY 相對強度 ≤ +5pp
  預期上修  下一財年 EPS 共識：30 日 上修家數 > 下修家數、30 日變動 > 0、90 日變動 ≥ 0；分析師 ≥ 8 位（H13）
  規模    市值 ≥ 50 億美元、前瞻本益比 > 0
  分數    40 × (上修−下修)/分析師數（截 0–1）＋ 30 × min(30 日 EPS 變動%, 10)/10 ＋ 30 × min(|距高點%|, 50)/50
  名單    分數前 40 檔
「是否止穩」（收盤 ≥ 前 10 日收盤高、收盤 > SMA50）只列欄位，不進篩選也不進分數（H12：技術面只描述狀態）。

這支不下單、不發訊息。進場仍走 R35：名單 → queue 交給 reentry_ev_runner 每晚算 1 年期望報酬 → sync-alerts 在「過門檻價」掛
靜音觀察警報（id `<T>-ls-watch`）→ 到價由 reentry_gate 重算，新名字過門檻只送決定卡，不自動買。

Usage:
  python3 tools/leftside_scan.py scan [--max-age-days 7]   # 重算名單（約 5–10 分鐘），寫 cache + 名單狀態 + 前瞻帳；runner 每晚叫、7 天內算過就略過
  python3 tools/leftside_scan.py queue [--max 2]  # 名單裡還沒有新鮮 1 年期望報酬的代號（給 runner）
  python3 tools/leftside_scan.py sync-alerts [--dry-run]   # 依最新期望報酬掛/調/撤 `-ls-watch` 警報
  python3 tools/leftside_scan.py tranches [--dry-run]      # R38：在倉的左側部位——第二批記影子、第三批送決定卡（不下單）
  python3 tools/leftside_scan.py score          # 滿 63 個交易日的前瞻帳補 63 日對 SPY 超額
  python3 tools/leftside_scan.py stats
輸出：briefing-out/cache/leftside.json、research/leftside-list.json（名單狀態）、research/leftside-signals.jsonl（前瞻帳）
"""
import argparse, json, subprocess, sys, warnings
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "briefing-out" / "cache"
UNI = CACHE / "universe.json"; OUT = CACHE / "leftside.json"
LIST = ROOT / "research" / "leftside-list.json"; LEDGER = ROOT / "research" / "leftside-signals.jsonl"
EV_LEDGER = ROOT / "research" / "ev-ledger.jsonl"; ALERTS = ROOT / "research" / "price-alerts.json"
POS = ROOT / "research" / "position-state.json"; HURDLES = ROOT / "research" / "benchmark-hurdles.json"

DD_MAX = -20.0; RS_MAX = 5.0; MIN_ANALYSTS = 8; MIN_MCAP = 5e9; LIST_SIZE = 40
EV_FRESH_DAYS = 30; ALERT_SUFFIX = "-ls-watch"; ALERT_DAYS = 90; SCORE_DAYS = 63
# R38 分三批（2026-12-03 用戶「三批沒問題」）：每批 1%、單檔上限 3%；第一批＝過門檻價的決定卡（reentry_gate STARTER_PCT_LEFTSIDE）；
# 第二批（再跌 15%）先記影子不用真錢；第三批（站回 SMA50、修正仍上修、不低於第一批成本、距第一批 ≥14 天）送決定卡
TRANCHE_PCT = 0.01; POS_CAP_PCT = 3.0; T2_DROP = 0.15; T3_MIN_DAYS = 14; PHASE_DAYS = 183   # 建倉期上限，同 position_guard R38_PHASE_DAYS


def jload(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def held() -> set:
    return {p.get("symbol") for p in (jload(POS, {}) or {}).get("positions", [])}


def score_row(up, down, n, eps30, dd) -> float:
    breadth = max(0.0, min(1.0, (up - down) / max(n, 1)))
    return round(40 * breadth + 30 * min(max(eps30, 0.0), 10.0) / 10 + 30 * min(abs(dd), 50.0) / 50, 1)


MIN_FUND_COVERAGE = 0.5   # 基本面抓到的比例低於這個 → 視為資料源故障，不覆寫名單（2026-12-17）


def _fund(t: str):
    import yfinance as yf
    try:
        T = yf.Ticker(t); i = T.info or {}
        rv = T.eps_revisions; et = T.eps_trend
        up = float(rv.loc["+1y", "upLast30days"]); down = float(rv.loc["+1y", "downLast30days"])
        cur = float(et.loc["+1y", "current"]); a30 = float(et.loc["+1y", "30daysAgo"]); a90 = float(et.loc["+1y", "90daysAgo"])
        if not (cur == cur and a30 and a90) or a30 <= 0 or a90 <= 0:   # 負基期的百分比沒意義，跳過
            return {"t": t, "skip": True}                               # 有抓到資料，只是不適用；與抓取失敗（None）分開算
        tm = i.get("targetMeanPrice")
        return {"t": t, "name": i.get("shortName"), "industry": i.get("industry"), "mcap_b": round((i.get("marketCap") or 0) / 1e9, 1),
                "n": int(i.get("numberOfAnalystOpinions") or 0), "fpe": i.get("forwardPE"), "target": tm,
                "up": up, "down": down, "eps30": round((cur / a30 - 1) * 100, 1), "eps90": round((cur / a90 - 1) * 100, 1)}
    except Exception:  # noqa: BLE001
        return None


def cmd_scan(a) -> int:
    asof = (jload(LIST, {}) or {}).get("asof")
    if a.max_age_days and asof and (date.today() - date.fromisoformat(asof)).days < a.max_age_days:
        print(f"左側名單 {asof} 還在 {a.max_age_days} 天內，略過重算"); return 0
    import pandas as pd, yfinance as yf
    uni = (jload(UNI, {}) or {}).get("tickers") or {}
    if not uni:
        print("universe.json 不存在或是空的：先跑 python3 tools/discovery_scan.py scan --refresh-universe", file=sys.stderr); return 1
    own = held()
    tks = sorted(t for t in uni if t not in own and t.isalpha())
    px = yf.download(tks + ["SPY"], period="2y", auto_adjust=True, progress=False, threads=True)["Close"]
    spy = px["SPY"].dropna(); spy_rs = spy.iloc[-1] / spy.iloc[-64] - 1
    stage1 = {}
    for t in tks:
        if t not in px: continue
        s = px[t].dropna()
        if len(s) < 252: continue
        last = float(s.iloc[-1]); dd = (last / float(s.iloc[-252:].max()) - 1) * 100
        rs = ((last / float(s.iloc[-64]) - 1) - spy_rs) * 100
        if dd <= DD_MAX and rs <= RS_MAX:
            stage1[t] = {"close": round(last, 2), "dd": round(dd, 1), "rs63": round(rs, 1),
                         "above_sma50": bool(last > s.rolling(50).mean().iloc[-1]),
                         "above_sma200": bool(last > s.rolling(200).mean().iloc[-1]),
                         "reclaimed_10d_high": bool(last >= float(s.iloc[-11:-1].max()))}
    with ThreadPoolExecutor(max_workers=4) as ex:
        got = [f for f in ex.map(_fund, sorted(stage1)) if f]
    if len(got) < MIN_FUND_COVERAGE * len(stage1) or not stage1:
        print(f"左側名單：基本面只抓到 {len(got)}/{len(stage1)} 檔，疑似資料源故障 → 保留 {asof} 的名單，不覆寫", file=sys.stderr)
        return 1
    funds = [f for f in got if not f.get("skip")]
    rows = []
    for f in funds:
        if f["n"] < MIN_ANALYSTS or f["mcap_b"] * 1e9 < MIN_MCAP or not f["fpe"] or f["fpe"] <= 0: continue
        if not (f["up"] > f["down"] and f["eps30"] > 0 and f["eps90"] >= 0): continue
        p = stage1[f["t"]]
        rows.append({**f, **p, "sector": uni.get(f["t"]), "fpe": round(f["fpe"], 1),
                     "target_pct": round((f["target"] / p["close"] - 1) * 100) if f.get("target") else None,
                     "score": score_row(f["up"], f["down"], f["n"], f["eps30"], p["dd"])})
    rows.sort(key=lambda r: -r["score"]); rows = rows[:LIST_SIZE]
    today = date.today().isoformat()
    state = jload(LIST, {"members": {}}); old = state.get("members", {}); new = {}
    fresh = []
    for r in rows:
        m = old.get(r["t"]) or {"first_seen": today, "first_close": r["close"], "scans": 0}
        if r["t"] not in old: fresh.append(r)
        new[r["t"]] = {**m, "last_seen": today, "scans": m.get("scans", 0) + 1, "score": r["score"]}
    dropped = sorted(set(old) - set(new))
    LIST.write_text(json.dumps({"asof": today, "members": new, "dropped_last_scan": dropped, "positions": state.get("positions", {})},
                               ensure_ascii=False, indent=1), encoding="utf-8")
    with LEDGER.open("a", encoding="utf-8") as fh:
        for r in fresh:
            fh.write(json.dumps({"date": today, "ticker": r["t"], "close": r["close"], "dd": r["dd"], "rs63": r["rs63"], "up": r["up"],
                                 "down": r["down"], "n": r["n"], "eps30": r["eps30"], "eps90": r["eps90"], "fpe": r["fpe"],
                                 "above_sma50": r["above_sma50"], "reclaimed_10d_high": r["reclaimed_10d_high"], "score": r["score"],
                                 "status": "open"}, ensure_ascii=False) + "\n")
    OUT.write_text(json.dumps({"asof": today, "universe": len(tks), "stage1_price_lagging": len(stage1), "passed": len(rows),
                               "new": [r["t"] for r in fresh], "dropped": dropped, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"左側名單 {today}：宇宙 {len(tks)} → 價格落後 {len(stage1)} → 名單 {len(rows)}（新進 {len(fresh)}、掉出 {len(dropped)}）")
    for r in rows:
        print(f"  {r['t']:6} 分 {r['score']:5} 距高 {r['dd']:6}% RS63 {r['rs63']:6} 修正 {r['up']:.0f}↑:{r['down']:.0f}↓(N={r['n']}) "
              f"EPS30d {r['eps30']:+}% 90d {r['eps90']:+}% fPE {r['fpe']} 目標 {r['target_pct']}% "
              f"{'>SMA50' if r['above_sma50'] else '<SMA50'} {'站回10日高' if r['reclaimed_10d_high'] else ''} {r.get('industry') or ''}")
    return 0


def latest_ev() -> dict:
    out = {}
    try:
        for ln in EV_LEDGER.read_text(encoding="utf-8").splitlines():
            e = json.loads(ln)
            if (e.get("horizon_days") or 0) >= 300 and e.get("status") == "pending" and e.get("ev_price") and e.get("forecast_date"):
                if e["ticker"] not in out or e["forecast_date"] > out[e["ticker"]]["forecast_date"]:
                    out[e["ticker"]] = e
    except Exception:  # noqa: BLE001
        pass
    return out


def ev_fresh(e) -> bool:
    return bool(e) and (date.today() - date.fromisoformat(e["forecast_date"])).days <= EV_FRESH_DAYS


def cmd_queue(a) -> int:
    members = (jload(LIST, {}) or {}).get("members", {}); evs = latest_ev(); own = held()
    todo = [t for t, m in sorted(members.items(), key=lambda kv: -kv[1].get("score", 0)) if t not in own and not ev_fresh(evs.get(t))]
    for t in todo[: a.max]:
        print(t)
    return 0


def required_ev(t: str) -> float:
    sys.path.insert(0, str(ROOT / "tools"))
    from bench_hurdle import bench_for
    cfg = jload(HURDLES, {})
    return float(cfg["hurdle_12m_pct"][bench_for(t)]) + float(cfg["margin_pp"])


def cmd_sync_alerts(a) -> int:
    members = (jload(LIST, {}) or {}).get("members", {}); evs = latest_ev(); own = held()
    alerts = (jload(ALERTS, {}) or {}).get("alerts", [])
    mine = {x["symbol"]: x for x in alerts if str(x.get("id", "")).endswith(ALERT_SUFFIX)}
    others = {x["symbol"] for x in alerts if not str(x.get("id", "")).endswith(ALERT_SUFFIX) and x.get("status") != "disabled"}
    # 撿回閘門已經在管的名字（出場後的撿回條目、人工觀察線）不重複掛：那邊有自己的觸發線與 EV 流程
    others |= {r.get("ticker") for r in (jload(CACHE / "reentry-gate.json", {}) or {}).get("rows", [])
               if not str(r.get("alert_id", "")).endswith(ALERT_SUFFIX)} - set(mine)
    def run(args):
        print(("[dry-run] " if a.dry_run else "") + " ".join(args[2:5]) + " …")
        if not a.dry_run:
            subprocess.run(args, cwd=ROOT, check=False, capture_output=True)
    state = jload(LIST, {}) or {}; positions = state.setdefault("positions", {})
    held_rows = {p.get("symbol"): p for p in (jload(POS, {}) or {}).get("positions", [])}
    for sym, x in mine.items():                      # 掉出名單或已買進 → 撤
        if sym in own and sym not in positions:      # 經左側警報買進的 → 登記成分批部位（第一批成本與日期），之後由 tranches 追第二、三批
            hp = held_rows.get(sym) or {}
            positions[sym] = {"t1_date": hp.get("open_since") or date.today().isoformat(), "t1_price": hp.get("unit_cost") or hp.get("last")}
            print(f"登記左側分批部位 {sym}：第一批 {positions[sym]}")
            if not a.dry_run:
                LIST.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        if sym not in members or sym in own:
            run(["python3", "tools/price_alerts.py", "remove", "--id", x["id"]])
    for t in members:
        e = evs.get(t)
        if t in own or t in others or not ev_fresh(e): continue   # 已有別的警報（撿回／人工觀察線）就不重複掛
        req = required_ev(t); level = round(e["ev_price"] / (1 + req / 100), 2)
        cur = mine.get(t)
        if cur and abs(cur.get("level", 0) / level - 1) <= 0.02: continue
        if cur: run(["python3", "tools/price_alerts.py", "remove", "--id", cur["id"]])
        note = (f"→ 動作：不用做，也不下單，這不是買進訊號。左側名單（獲利預估上修、股價落後）：{e['forecast_date']} 算的 12 個月期望價 "
                f"${e['ev_price']:.2f}，新倉門檻 +{req:g}% → 跌到 ${level} 才過。到價當晚系統自動重算，過門檻才送決定卡")
        run(["python3", "tools/price_alerts.py", "add", "--symbol", t, "--below", str(level), "--mode", "briefing_only",
             "--expires", (date.today() + timedelta(days=ALERT_DAYS)).isoformat(), "--id", t + ALERT_SUFFIX, "--note", note])
    return 0


def cmd_tranches(a) -> int:
    """R38 第二、三批：只記影子與送決定卡，不下單。"""
    state = jload(LIST, {}) or {}; positions = state.get("positions") or {}
    ps = jload(POS, {}) or {}; by = {p.get("symbol"): p for p in ps.get("positions", [])}; total = ps.get("total_account_value") or 0
    today = date.today(); usd = round(total * TRANCHE_PCT)
    def run(args):
        print(("[dry-run] " if a.dry_run else "") + " ".join(args[1:6]) + " …")
        if not a.dry_run:
            r = subprocess.run(args, cwd=ROOT, check=False, capture_output=True, text=True)
            if r.returncode not in (0,): print(f"  rc={r.returncode} {(r.stderr or r.stdout)[-200:]}")
            return r.returncode == 0
        return False
    for t in list(positions):
        rec, p = positions[t], by.get(t)
        if not p:                                    # 已出場 → 結案
            print(f"{t}: 已不在倉，結束分批追蹤"); positions.pop(t); continue
        last, up, dn, w = p.get("last"), p.get("rev_up_30d"), p.get("rev_down_30d"), p.get("weight_pct") or 0
        if (p.get("cum_sold_pct") or 0) > 0 or (today - date.fromisoformat(rec["t1_date"])).days > PHASE_DAYS:
            print(f"{t}: 建倉期結束（已減碼或超過 {PHASE_DAYS} 天），回到一般認列桶規則"); positions.pop(t); continue
        if not last or not rec.get("t1_price"): continue
        rev_bad = up is not None and dn is not None and dn > up
        if not rec.get("t2_shadow") and last <= rec["t1_price"] * (1 - T2_DROP) and not rev_bad:
            ok = run(["python3", "tools/shadow_signals.py", "record", "--kind", "cf-ls-tranche2", "--ticker", t, "--price", str(last), "--size", str(usd),
                      "--correct-if", "under", "--note", f"R38 第二批影子：第一批 {rec['t1_price']}（{rec['t1_date']}）後再跌 {T2_DROP:.0%}，修正 {up}↑:{dn}↓；假設再買 1%"])
            if ok: rec["t2_shadow"] = {"date": today.isoformat(), "price": last}
        days = (today - date.fromisoformat(rec["t1_date"])).days
        if (not rec.get("t3_card") and not p.get("in_earnings_window") and not p.get("buy_locked") and p.get("above_sma50") and up is not None and dn is not None and up > dn and last >= rec["t1_price"]
                and days >= T3_MIN_DAYS and w + TRANCHE_PCT * 100 <= POS_CAP_PCT + 0.05 and usd > 0):
            sh = int(usd // last)
            ok = sh > 0 and run(["python3", "tools/decision_ledger.py", "add", "--id", f"{today:%Y%m%d}-{t.lower()}-ls-t3", "--ticker", t,
                      "--question", f"{t} 左側部位站回 50 日線，要不要加第三批（約 {sh} 股、${sh * last:,.0f}，加完約 {w + 1:.1f}%）？",
                      "--option", f"buy=加第三批=下一次早上簡報用即時價掛 {sh} 股限價單",
                      "--option", "skip=這次不加=不下單，維持現有部位，之後不再問這一批",
                      "--detail", f"第一批 {rec['t1_date']} @ {rec['t1_price']}，現價 {last}；30 日獲利修正 {up:g} 上修、{dn:g} 下修；單檔上限 {POS_CAP_PCT:g}%",
                      "--expires", (today + timedelta(days=5)).isoformat()])
            if ok: rec["t3_card"] = {"date": today.isoformat(), "price": last, "shares": sh}
    if not a.dry_run:
        state["positions"] = positions
        LIST.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"左側分批部位 {len(positions)} 檔")
    return 0


def cmd_score(a) -> int:
    import yfinance as yf
    if not LEDGER.exists(): return 0
    rows = [json.loads(l) for l in LEDGER.read_text(encoding="utf-8").splitlines() if l.strip()]
    due = [r for r in rows if r.get("status") == "open" and (date.today() - date.fromisoformat(r["date"])).days >= 92]
    if due:
        px = yf.download(sorted({r["ticker"] for r in due}) + ["SPY"], start=min(r["date"] for r in due), auto_adjust=True, progress=False)["Close"]
        for r in due:
            try:
                s = px[r["ticker"]].dropna(); s = s[s.index >= r["date"]]; b = px["SPY"].dropna(); b = b[b.index >= r["date"]]
                if len(s) > SCORE_DAYS and len(b) > SCORE_DAYS:
                    r["ret63"] = round((s.iloc[SCORE_DAYS] / s.iloc[0] - 1) * 100, 1)
                    r["excess63"] = round(r["ret63"] - (b.iloc[SCORE_DAYS] / b.iloc[0] - 1) * 100, 1); r["status"] = "scored"
            except Exception:  # noqa: BLE001
                pass
        LEDGER.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(f"scored {sum(1 for r in rows if r.get('status') == 'scored')} / {len(rows)}")
    return 0


def cmd_stats(a) -> int:
    rows = [json.loads(l) for l in LEDGER.read_text(encoding="utf-8").splitlines() if l.strip()] if LEDGER.exists() else []
    sc = [r for r in rows if r.get("status") == "scored"]
    print(f"前瞻帳 {len(rows)} 筆，已計分 {len(sc)}")
    if sc:
        ex = [r["excess63"] for r in sc]
        print(f"63 日對 SPY 超額：平均 {sum(ex) / len(ex):+.1f}pp、勝率 {sum(1 for x in ex if x > 0) / len(ex):.0%}")
        for label, key in (("當時已站回 10 日高", True), ("當時還沒站回", False)):
            g = [r["excess63"] for r in sc if bool(r.get("reclaimed_10d_high")) is key]
            if g: print(f"  {label}：n={len(g)} 平均 {sum(g) / len(g):+.1f}pp")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="cmd", required=True)
    sc = sub.add_parser("scan"); sc.add_argument("--max-age-days", type=int, default=0, help="名單在這幾天內重算過就略過（runner 用）"); sc.set_defaults(fn=cmd_scan)
    q = sub.add_parser("queue"); q.add_argument("--max", type=int, default=2); q.set_defaults(fn=cmd_queue)
    s = sub.add_parser("sync-alerts"); s.add_argument("--dry-run", action="store_true"); s.set_defaults(fn=cmd_sync_alerts)
    tr = sub.add_parser("tranches"); tr.add_argument("--dry-run", action="store_true"); tr.set_defaults(fn=cmd_tranches)
    sub.add_parser("score").set_defaults(fn=cmd_score); sub.add_parser("stats").set_defaults(fn=cmd_stats)
    a = ap.parse_args(); sys.exit(a.fn(a))
