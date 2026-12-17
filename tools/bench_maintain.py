#!/usr/bin/env python3
"""bench_maintain.py — 候補池（L1／L2／寄存）每日機械維護（R39，2026-12-06 用戶「每天替 L2 抓基本面，但要有機制維護 L2 大小」）

為什麼：候補表只進不出——2026-12-06 清池前機器版 26 檔、候補表另列約 25 檔，其中 9 檔修正已淨下修、6 檔分析師不到 8 位、
10 檔同時在左側名單，沒有任何東西會把它們請出去。每天替 L2 抓基本面要花額度，名單不設上限就會越抓越多。
這支每天早上在基本面抓完之後跑一次，照寫死的條件把該走的名字移出 research/bench.json，不經模型、不發訊息。

每天做什麼（順序固定）：
  1. 已在持倉的名字 → 自 L1／L2／寄存移除（進場了就不是候補）。
  2. L2 名字同時在左側名單 → 移除（左側名單自己維護，不重複佔位）。
  3. 寄存的警報失效（過期／已觸發／被停用／不存在）→ 移除。
  4. L2 逐檔記「連續幾天」：
       E1 30 日明年 EPS 修正下修 ≥ 上修（分析師 ≥ 8 位、上修＋下修 ≥ 2 筆）
       E2 分析師 < 8 位
     連續 STRIKES 個交易日成立 → 淘汰。條件一天不成立就歸零；當天基本面快取不新鮮或沒有該檔資料 → 不計也不歸零。
  5. 同一條產業鏈（bench.json `chains`）在 L2 超過 CHAIN_CAP 檔 → 淘汰綜合分最低者。
  6. L2 超過上限（bench.json `pool_cap.L2`）→ 淘汰綜合分最低者，直到不超過。L1 超過上限只報、不自動動（L1 是人定的）。
  綜合分 = position_guard 每天算的候補分數（research/position-state.json → rotation.bench_all）；剛加入 GRACE_DAYS 天內的
  名字先不拿來比（還沒有分數），除非全部都是新名字。

不會被自動淘汰的：bench.json `pinned` 清單裡的名字（用戶指定要留的）——只有「已進場」會移除它，但它照樣佔名額。
被淘汰的名字：原來的來源註記搬到 bench.json `evicted`（留最近 60 筆）、plan.md 候補表那一列刪掉並在
「自動淘汰」那一行留一句、research/bench-maintain-log.jsonl 記一筆。要救回來：把代號加回 L2（並補 `chains`）。

Usage:
  python3 tools/bench_maintain.py tickers            # 印 L1+L2 代號（逗號分隔，最多上限檔數）→ runner 拿去抓基本面
  python3 tools/bench_maintain.py run [--dry-run]    # 做一次維護
  python3 tools/bench_maintain.py status             # 印目前池子與各檔連續天數
  python3 tools/bench_maintain.py selftest
"""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "research" / "bench.json"
FUND = ROOT / "briefing-out" / "cache" / "fundamentals-snapshot.json"
STATE = ROOT / "research" / "position-state.json"
LEFTSIDE = ROOT / "research" / "leftside-list.json"
ALERTS = ROOT / "research" / "price-alerts.json"
PLAN = ROOT / "plan.md"
LOG = ROOT / "research" / "bench-maintain-log.jsonl"
OUT = ROOT / "briefing-out" / "cache" / "bench-maintain.json"

STRIKES = 5          # 淘汰條件要連續成立幾個交易日（一天的修正翻向是雜訊）
MIN_ANALYSTS = 8     # 與 revision 訊號的覆蓋門檻一致（H13）
MIN_REVISIONS = 2    # 上修＋下修至少幾筆才判 E1（0↑:0↓ 不算淨下修）
CHAIN_CAP = 2
GRACE_DAYS = 7       # 新加入的名字幾天內不拿來比分數
FRESH_HOURS = 20     # 基本面快取多久以內算「今天的」
DEFAULT_CAP = {"L1": 3, "L2": 12}
AUTO_LINE = "**自動淘汰（bench_maintain.py）**："


def _load(path, default):
    try:
        return json.loads(Path(path).read_text())
    except Exception:
        return default


def _revisions(fund_tickers, sym):
    """回 (上修, 下修, 分析師數)；優先明年，沒有才用今年。查不到回 (None, None, None)。"""
    fe = ((fund_tickers.get(sym) or {}).get("snapshot") or {}).get("forward_estimates") or {}
    for key in ("next_fy", "curr_fy"):
        b = fe.get(key) or {}
        if b.get("revisions_up_30d") is not None or b.get("revisions_down_30d") is not None:
            return float(b.get("revisions_up_30d") or 0), float(b.get("revisions_down_30d") or 0), b.get("eps_num_analysts")
    return None, None, None


def _fund_fresh(fund, now):
    stamps = [fund.get(k) for k in ("merged_at", "generated_at") if fund.get(k)]
    for s in stamps:
        try:
            t = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
            if t.tzinfo is None:
                t = t.replace(tzinfo=dt.timezone.utc)
            if (now - t).total_seconds() <= FRESH_HOURS * 3600:
                return True
        except Exception:
            continue
    return False


def _live_alert_ids(alerts, today_iso):
    return {a.get("id") for a in alerts.get("alerts", [])
            if a.get("status") not in ("triggered", "disabled")
            and (not a.get("expires") or a["expires"] >= today_iso)}


def decide(bench, *, held, leftside, fund, fund_fresh, scores, live_alerts, today):
    """純判定：回 (新的 bench dict, 動作清單)。不讀寫任何檔案，selftest 直接餵資料。"""
    b = json.loads(json.dumps(bench))
    today_iso = today.isoformat()
    cap = {**DEFAULT_CAP, **(b.get("pool_cap") or {})}
    pinned = set(b.get("pinned") or [])
    chains = b.get("chains") or {}
    ms = b.setdefault("maintain_state", {})
    actions = []

    def drop(layer, sym, code, why):
        if layer == "parked":
            b["parked"].pop(sym, None)
        else:
            b[layer] = [s for s in b.get(layer, []) if s != sym]
        ms.pop(sym, None)
        actions.append({"date": today_iso, "ticker": sym, "layer": layer, "code": code, "reason": why})

    b.setdefault("parked", {})
    # 1. 已進場
    for layer in ("L1", "L2"):
        for sym in list(b.get(layer, [])):
            if sym in held:
                drop(layer, sym, "held", "已在持倉")
    for sym in list(b["parked"]):
        if sym in held:
            drop("parked", sym, "held", "已在持倉")
    # 2. 左側名單接管
    for sym in list(b.get("L2", [])):
        if sym in leftside and sym not in pinned:
            drop("L2", sym, "leftside", "左側名單已接管")
    # 3. 寄存警報失效
    for sym, aid in list(b["parked"].items()):
        if aid not in live_alerts:
            drop("parked", sym, "alert-dead", f"寄存警報 {aid} 已失效")
    # 4. 連續天數
    weekday = today.weekday() < 5
    for sym in list(b.get("L2", [])):
        st = ms.setdefault(sym, {"added": today_iso, "e1": 0, "e2": 0, "last": None})
        if sym in pinned or not weekday or st.get("last") == today_iso:
            continue
        up, dn, n = _revisions(fund, sym)
        if not fund_fresh or up is None:
            st["note"] = "快取不新鮮或無資料，本日不計"
            continue
        st.pop("note", None)
        n = int(n) if n is not None else None
        e2 = n is not None and n < MIN_ANALYSTS
        e1 = (not e2) and n is not None and (up + dn) >= MIN_REVISIONS and dn >= up
        st["e1"] = st.get("e1", 0) + 1 if e1 else 0
        st["e2"] = st.get("e2", 0) + 1 if e2 else 0
        st["last"], st["rev"] = today_iso, f"{up:g}↑:{dn:g}↓ N={n}"
        if st["e1"] >= STRIKES:
            drop("L2", sym, "E1", f"30 日明年 EPS 修正連 {STRIKES} 個交易日淨下修（{up:g}↑:{dn:g}↓，N={n}）")
        elif st["e2"] >= STRIKES:
            drop("L2", sym, "E2", f"分析師連 {STRIKES} 個交易日不到 {MIN_ANALYSTS} 位（N={n}）")

    def weakest(cands):
        """先比老名字（過了觀察期）的綜合分；沒有分數的排最後。全是新名字才比新名字。"""
        old = [s for s in cands if s not in pinned
               and (today - dt.date.fromisoformat((ms.get(s) or {}).get("added", today_iso))).days >= GRACE_DAYS]
        pool = old or [s for s in cands if s not in pinned]
        if not pool:
            return None
        return min(pool, key=lambda s: (scores.get(s) is not None, scores.get(s) if scores.get(s) is not None else 0.0))

    def score_txt(sym):
        return f"綜合分 {scores[sym]:g}" if scores.get(sym) is not None else "無綜合分"

    # 5. 同鏈上限
    by_chain = {}
    for sym in b.get("L2", []):
        if chains.get(sym):
            by_chain.setdefault(chains[sym], []).append(sym)
    for chain, members in by_chain.items():
        while len(members) > CHAIN_CAP:
            w = weakest(members)
            if w is None:
                break
            members.remove(w)
            drop("L2", w, "chain-cap", f"「{chain}」在 L2 超過 {CHAIN_CAP} 檔，{score_txt(w)}最低")
    # 6. 池子上限
    while len(b.get("L2", [])) > cap["L2"]:
        w = weakest(b["L2"])
        if w is None:
            break
        drop("L2", w, "pool-cap", f"L2 超過上限 {cap['L2']} 檔，{score_txt(w)}最低")
    for sym in list(ms):
        if sym not in b.get("L2", []):
            ms.pop(sym, None)
    return b, actions


def _update_plan(actions, today_iso):
    """把被淘汰名字在 plan.md 候補表的那一列刪掉，並在「自動淘汰」那一行留一句。找不到段落就不動。"""
    try:
        text = PLAN.read_text()
    except Exception:
        return False
    a = text.find("## 候補表")
    if a < 0:
        return False
    z = text.find("\n## ", a + 1)
    z = len(text) if z < 0 else z
    sec = text[a:z].split("\n")
    gone = {x["ticker"] for x in actions}
    sec = [ln for ln in sec if not any(ln.startswith(f"| **{t}** |") or ln.startswith(f"| {t} |") for t in gone)]
    entry = "；".join(f"{today_iso[5:].replace('-', '/')} {x['ticker']}（{x['reason']}）" for x in actions)
    idx = next((i for i, ln in enumerate(sec) if ln.startswith(AUTO_LINE)), None)
    if idx is None:
        anchor = next((i for i, ln in enumerate(sec) if ln.startswith("**除名（不再佔注意力）**")), len(sec))
        sec[anchor:anchor] = [AUTO_LINE + entry, ""]
    else:
        prev = [p for p in sec[idx][len(AUTO_LINE):].split("；") if p.strip()]
        sec[idx] = AUTO_LINE + "；".join(([entry] + prev)[:12])
    PLAN.write_text(text[:a] + "\n".join(sec) + text[z:])
    return True


def cmd_tickers(_):
    b = _load(BENCH, {})
    cap = {**DEFAULT_CAP, **(b.get("pool_cap") or {})}
    names = (b.get("L1") or [])[: cap["L1"]] + (b.get("L2") or [])[: cap["L2"]]
    print(",".join(dict.fromkeys(names)))
    return 0


def cmd_run(args):
    today = dt.date.fromisoformat(args.today) if args.today else dt.date.today()
    bench = _load(BENCH, None)
    if not bench:
        print("bench.json 讀不到，不動")
        return 0
    fund = _load(FUND, {})
    state = _load(STATE, {})
    held = {p.get("symbol") for p in (state.get("positions") or []) if p.get("symbol")}
    scores = {x["symbol"]: x["score"] for x in ((state.get("rotation") or {}).get("bench_all") or [])}
    leftside = set(_load(LEFTSIDE, {}).get("members") or {})
    live = _live_alert_ids(_load(ALERTS, {"alerts": []}), today.isoformat())
    now = dt.datetime.now(dt.timezone.utc)
    fresh = _fund_fresh(fund, now)
    # 逐檔看抓取時間（2026-12-17）：補抓別的票會更新整檔時間，舊的那幾檔不能再算一天
    fund = {**fund, "tickers": {t: x for t, x in (fund.get("tickers") or {}).items()
                                if _fund_fresh({"generated_at": x.get("fetched_at") or fund.get("generated_at")}, now)}}
    new, actions = decide(bench, held=held, leftside=leftside, fund=fund.get("tickers", fund), fund_fresh=fresh,
                          scores=scores, live_alerts=live, today=today)
    cap = {**DEFAULT_CAP, **(new.get("pool_cap") or {})}
    ms = new.get("maintain_state") or {}
    warn = [{"ticker": s, "e1": v.get("e1", 0), "e2": v.get("e2", 0), "rev": v.get("rev")}
            for s, v in ms.items() if v.get("e1") or v.get("e2")]
    summary = {"asof": today.isoformat(), "dry_run": bool(args.dry_run), "fund_fresh": fresh,
               "counts": {"L1": len(new.get("L1", [])), "L2": len(new.get("L2", [])), "parked": len(new.get("parked", {}))},
               "cap": cap, "strikes_needed": STRIKES, "actions": actions, "warnings": warn,
               "l1_over_cap": len(new.get("L1", [])) > cap["L1"]}
    print(f"候補池 {today}：L1 {summary['counts']['L1']}/{cap['L1']}｜L2 {summary['counts']['L2']}/{cap['L2']}｜寄存 {summary['counts']['parked']}"
          + ("" if fresh else "｜⚠️ 基本面快取不新鮮，本日不計連續天數"))
    for x in actions:
        print(f"  淘汰 {x['ticker']}（{x['layer']}）：{x['reason']}")
    for w in warn:
        print(f"  觀察 {w['ticker']}：{w['rev']}｜淨下修連 {w['e1']} 天／覆蓋不足連 {w['e2']} 天（滿 {STRIKES} 天淘汰）")
    if args.dry_run:
        return 0
    if actions:
        src = new.get("source") or {}
        ev = new.setdefault("evicted", {})
        for x in actions:
            ev[x["ticker"]] = {"date": x["date"], "code": x["code"], "reason": x["reason"], "source": src.pop(x["ticker"], "")}
            (new.get("chains") or {}).pop(x["ticker"], None)
        for k in list(ev)[:-60]:
            ev.pop(k)
        new["updated"] = today.isoformat()
        with LOG.open("a") as f:
            for x in actions:
                f.write(json.dumps(x, ensure_ascii=False) + "\n")
        _update_plan(actions, today.isoformat())
    if new != bench:
        BENCH.write_text(json.dumps(new, ensure_ascii=False, indent=2))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def cmd_status(_):
    b = _load(BENCH, {})
    cap = {**DEFAULT_CAP, **(b.get("pool_cap") or {})}
    ms = b.get("maintain_state") or {}
    print(f"L1 {len(b.get('L1', []))}/{cap['L1']}：{'、'.join(b.get('L1', []))}")
    print(f"L2 {len(b.get('L2', []))}/{cap['L2']}：")
    for s in b.get("L2", []):
        v = ms.get(s) or {}
        print(f"  {s:6} 鏈={((b.get('chains') or {}).get(s) or '—')}｜{v.get('rev') or '尚無資料'}｜淨下修連 {v.get('e1', 0)} 天｜覆蓋不足連 {v.get('e2', 0)} 天"
              + ("｜釘住" if s in (b.get("pinned") or []) else ""))
    print(f"寄存 {len(b.get('parked', {}))}：" + "、".join(f"{s}（{a}）" for s, a in (b.get("parked") or {}).items()))
    return 0


def cmd_selftest(_):
    d0 = dt.date(2026, 12, 7)   # 週一
    F = lambda up, dn, n: {"snapshot": {"forward_estimates": {"next_fy": {"revisions_up_30d": up, "revisions_down_30d": dn, "eps_num_analysts": n}}}}
    base = {"L1": ["L1A"], "L2": ["GOOD", "DOWN", "THIN", "HELD", "LS", "PIN"], "parked": {"P1": "P1-ev-watch", "P2": "P2-dead"},
            "pool_cap": {"L1": 3, "L2": 12}, "pinned": ["PIN"], "chains": {}}
    fund = {"GOOD": F(9, 1, 20), "DOWN": F(2, 9, 20), "THIN": F(3, 0, 5), "PIN": F(0, 9, 20), "HELD": F(5, 0, 20), "LS": F(5, 0, 20)}
    kw = dict(held={"HELD"}, leftside={"LS"}, fund=fund, fund_fresh=True, scores={}, live_alerts={"P1-ev-watch"})
    b, acts = decide(base, today=d0, **kw)
    assert {a["ticker"]: a["code"] for a in acts} == {"HELD": "held", "LS": "leftside", "P2": "alert-dead"}, acts
    assert b["L2"] == ["GOOD", "DOWN", "THIN", "PIN"] and b["maintain_state"]["DOWN"]["e1"] == 1 and b["maintain_state"]["THIN"]["e2"] == 1
    b2, acts2 = decide(b, today=d0, **kw)                      # 同一天重跑不重複計
    assert not acts2 and b2["maintain_state"]["DOWN"]["e1"] == 1
    cur, d = b, d0
    for _ in range(STRIKES - 2):                               # 第 2…STRIKES-1 天：還在
        d += dt.timedelta(days=1)
        cur, a = decide(cur, today=d, **kw)
        assert not a, a
    stale, a = decide(cur, today=d + dt.timedelta(days=1), **{**kw, "fund_fresh": False})   # 快取不新鮮：不計
    assert not a and stale["maintain_state"]["DOWN"]["e1"] == STRIKES - 1
    d = dt.date(2026, 12, 14) if STRIKES == 5 else d + dt.timedelta(days=3)                 # 下一個交易日（跳過週末）
    cur, a = decide(cur, today=d, **kw)
    assert {x["ticker"]: x["code"] for x in a} == {"DOWN": "E1", "THIN": "E2"}, a
    assert cur["L2"] == ["GOOD", "PIN"]                         # 釘住的 PIN 修正再差也不走
    rec, a = decide({**b, "maintain_state": {**b["maintain_state"]}}, today=d0 + dt.timedelta(days=1),
                    **{**kw, "fund": {**fund, "DOWN": F(9, 2, 20)}})                         # 條件消失 → 歸零
    assert rec["maintain_state"]["DOWN"]["e1"] == 0
    old = (d0 - dt.timedelta(days=30)).isoformat()
    capb = {"L1": [], "L2": ["A", "B", "C", "NEW"], "parked": {}, "pool_cap": {"L2": 3},
            "maintain_state": {s: {"added": old, "e1": 0, "e2": 0, "last": None} for s in "ABC"}}
    g = {s: F(5, 0, 20) for s in ["A", "B", "C", "NEW"]}
    c2, a = decide(capb, today=d0, held=set(), leftside=set(), fund=g, fund_fresh=True, scores={"A": 50, "B": 10, "C": 30}, live_alerts=set())
    assert [x["ticker"] for x in a] == ["B"] and a[0]["code"] == "pool-cap" and "NEW" in c2["L2"], a   # 新名字在觀察期內不被擠
    chb = {"L1": [], "L2": ["S1", "S2", "S3", "X"], "parked": {}, "chains": {"S1": "軟體", "S2": "軟體", "S3": "軟體"},
           "maintain_state": {s: {"added": old, "e1": 0, "e2": 0, "last": None} for s in ["S1", "S2", "S3", "X"]}}
    c3, a = decide(chb, today=d0, held=set(), leftside=set(), fund={}, fund_fresh=True, scores={"S1": 5, "S2": 40, "S3": 20}, live_alerts=set())
    assert [x["ticker"] for x in a] == ["S1"] and a[0]["code"] == "chain-cap", a
    print("selftest ok")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tickers").set_defaults(fn=cmd_tickers)
    r = sub.add_parser("run")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--today", help="YYYY-MM-DD（測試用）")
    r.set_defaults(fn=cmd_run)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("selftest").set_defaults(fn=cmd_selftest)
    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
