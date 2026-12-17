#!/usr/bin/env python3
"""fair_value.py — 一年後基準價：今天的前瞻本益比 × 一年後的前瞻 EPS（2026-12-17 用戶核准，取代三錨點中位數）

為什麼換：三錨點把「公認會計原則的落後本益比」乘上「非公認會計原則的前瞻 EPS」，同一段成長算兩次
  （RULES-LEDGER H15）。拿 2026-12 的 44 份個股分析對照：三錨點基準價中位數比現價高 61%，
  報告實際採用的基準價中位數只高 11%；本法高 16%，與報告平均差 10 個百分點（三錨點差 99）。

算法（EPS 全用同一口徑的賣方共識）：
  NTM      = 本財年剩餘比例 × 本財年 EPS ＋ 其餘 × 下一財年 EPS
  一年後 NTM = 同樣的比例往後推一個財年；再下一財年沒有共識 → 下一財年 ×（1＋成長率的一半，夾在 0–20%）
  本益比    = 現價 ÷ NTM（基準假設一年後市場願付的倍數不變）
  基準 = 本益比 × 一年後 NTM
  樂觀 = 本益比 ×1.25 × 一年後 NTM ×（1＋歷史平均超出幅度，夾在 0–15%；不可靠時 5%）
  悲觀 = 本益比 ×0.70 × 一年後 NTM ×（1−5%；8 季超出比例 <75% 時 −10%）
這是起點，不是結論：倍數會不會變要由機率檢查代理逐檔判斷。下一財年 EPS ≤ 0、缺共識 → 回 N/A，改用營收倍數等方法。
分析師目標價與「合理本益比＝PEG×成長」只列參考，不進基準。

Usage: python3 tools/fair_value.py MU=801.79 CRWD=227.3      # 一定要給現價；加 --json 輸出 JSON
       python3 tools/fair_value.py CLS=201 --fy2-eps 14.5      # 查得到再下一財年共識時帶入（單檔）
"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SNAP = ROOT / "briefing-out" / "cache" / "fundamentals-snapshot.json"
BULL_PE, BEAR_PE = 1.25, 0.70
FY2_GROWTH_CAP = 0.20


def _num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) != float("inf") else None


def fwd_cross(entry: dict, spot: float, today: date, fy2_eps: float | None = None) -> dict:
    """entry = fundamentals-snapshot.json tickers[T]（含 snapshot 與 base_rate）。算不出來回 {"status": "n/a", "why": …}。"""
    na = lambda why: {"status": "n/a", "why": why}  # noqa: E731
    spot = _num(spot)
    if not spot or spot <= 0:
        return na("沒有現價")
    snap = entry.get("snapshot") or {}
    fe = snap.get("forward_estimates") or {}
    cur, nxt = fe.get("curr_fy") or {}, fe.get("next_fy") or {}
    e0, e1 = _num(cur.get("eps_avg")), _num(nxt.get("eps_avg"))
    if e0 is None or e1 is None:
        return na("缺本財年或下一財年 EPS 共識")
    if e1 <= 0:
        return na("下一財年 EPS ≤ 0")
    try:
        end = date.fromisoformat(str(cur.get("date"))[:10])
    except ValueError:
        return na("缺財年結束日")
    left = (end - today).days / 365
    if left < -0.25:
        return na(f"共識過舊：本財年已在 {end} 結束")
    left = min(max(left, 0.0), 1.0)
    flags = []
    g = e1 / e0 - 1 if e0 > 0 else None
    if g is None:
        flags.append("本財年 EPS 為負，成長率無意義")
    elif g > 1:
        flags.append(f"EPS 成長 {g:+.0%}，低基期")
    if fy2_eps is not None:
        e2, fy2_src = float(fy2_eps), "given"
    else:
        e2, fy2_src = e1 * (1 + min(max((g or 0) / 2, 0.0), FY2_GROWTH_CAP)), "proxy"
    share = round((1 - left) * 100)
    if fy2_src == "proxy" and share > 50:
        flags.append(f"一年後 EPS 有 {share}% 靠代理成長率，查再下一財年共識用 --fy2-eps 帶入")
    ntm, ntm1 = left * e0 + (1 - left) * e1, left * e1 + (1 - left) * e2
    if ntm <= 0 or ntm1 <= 0:
        return na("前瞻 EPS ≤ 0")
    pe = spot / ntm
    feed_pe = _num((snap.get("valuation") or {}).get("ForwardPE"))
    if feed_pe and not 0.6 <= feed_pe / pe <= 1.67:
        flags.append(f"資料商前瞻本益比 {feed_pe:.1f} 對不上自算 {pe:.1f}（查幣別、分割或舊價）")
    br = entry.get("base_rate") or {}
    sp, beat = _num(br.get("avg_surprise_pct")), _num(br.get("beat_pct"))
    up = 0.05 if sp is None or br.get("avg_surprise_unreliable") else min(max(sp / 100, 0.0), 0.15)
    down = 0.05 if beat is not None and beat >= 75 else 0.10
    base = pe * ntm1
    bull, bear = pe * BULL_PE * ntm1 * (1 + up), pe * BEAR_PE * ntm1 * (1 - down)
    pt = _num((snap.get("highlights") or {}).get("wall_street_target"))
    rd = lambda v, n=2: None if v is None else round(v, n)  # noqa: E731
    return {"status": "ok", "method": "fwdPE-cross", "spot": spot, "fwd_pe": rd(pe, 1), "ntm_eps": rd(ntm), "ntm_eps_1y": rd(ntm1),
            "fy2_eps": rd(e2), "fy2_src": fy2_src, "fv_bull": rd(bull), "fv_base": rd(base), "fv_bear": rd(bear),
            "base_vs_spot_pct": rd((base / spot - 1) * 100, 1), "analyst_target": pt,
            "justified_pe": _num(snap.get("priced_in_justified_pe") or entry.get("priced_in_justified_pe")),
            "confidence": "low" if flags else "ok", "flags": flags}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="一年後基準價（前瞻本益比 × 一年後前瞻 EPS）")
    ap.add_argument("pairs", nargs="+", metavar="TICKER=現價")
    ap.add_argument("--fy2-eps", type=float, default=None, help="再下一財年 EPS 共識（只限單檔）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.fy2_eps is not None and len(a.pairs) > 1:
        ap.error("--fy2-eps 只能配單一標的")
    data = json.loads(SNAP.read_text(encoding="utf-8"))["tickers"]
    out, bad = {}, 0
    for p in a.pairs:
        t, _, px = p.partition("=")
        t = t.strip().upper()
        if t not in data:
            out[t] = {"status": "n/a", "why": f"快取沒有這檔，先跑 fetch_fundamentals.py --ticker {t}"}
        else:
            out[t] = fwd_cross(data[t], px, date.today(), a.fy2_eps)
        bad += out[t]["status"] != "ok"
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print("| 標的 | 現價 | 前瞻本益比 | NTM EPS → 一年後 | 一年後 樂觀/基準/悲觀 | 基準對現價 | 目標價(參考) | 備註 |\n|---|---|---|---|---|---|---|---|")
        for t, r in out.items():
            if r["status"] != "ok":
                print(f"| {t} | — | — | — | — | — | — | N/A：{r['why']} |")
                continue
            note = "；".join(r["flags"] or (["再下一財年用代理值"] if r["fy2_src"] == "proxy" else []))
            print(f"| {t} | {r['spot']:.2f} | {r['fwd_pe']} | {r['ntm_eps']} → {r['ntm_eps_1y']} | {r['fv_bull']:.0f}/{r['fv_base']:.0f}/{r['fv_bear']:.0f} "
                  f"| {r['base_vs_spot_pct']:+.1f}% | {r['analyst_target'] or '—'} | {note} |")
    return 2 if bad == len(out) else 0


if __name__ == "__main__":
    sys.exit(main())
