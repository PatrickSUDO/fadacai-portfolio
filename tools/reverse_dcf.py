#!/usr/bin/env python3
"""reverse_dcf.py — 反向折現：現價要求的 EPS 成長率，對照共識延伸出來的成長率（2026-12-21 用戶；display-only）

問的問題：照現價買進、持有 N 年、每年要賺到 r，N 年後市場只肯給 exit_pe 倍前瞻本益比——EPS 得長多快？
再把這個「要求的成長率」跟「賣方共識往後延伸的成長率」放在一起。只比成長率，不產生公允價
（基準價仍只用 fair_value.py，H15）；不進 EV、不進任何閘門（RULES-LEDGER H19 驗過才討論）。

算法（EPS 用與 fair_value.py 同一口徑的賣方共識；每股算，回購已反映在 EPS；股息用「要求報酬 − 殖利率」處理）：
  left      = 本財年剩餘年數（0–1）
  要求·全程 g_all   = (1+r−殖利率) ×（今天前瞻本益比 ÷ exit_pe）^(1/N) − 1            從未來 12 個月 EPS 起算
  要求·之後 g_after = [現價 ×(1+r−殖利率)^N ÷（exit_pe × 下一財年 EPS）]^(1/(N−left)) − 1
            本財年、下一財年照共識走，之後每年還要長多少。低基期、轉盈年不會把它灌水，主指標用這個。
  共識延伸  下一財年 EPS 成長率（上限 40%）每年向 8% 收斂三成（與 A4 自建錨同一組常數），取同一段期間的年化。
            分析師的三到五年成長預估免費來源拿不到（EODHD 無此欄、yfinance 個股為空）；查得到時用 --start-growth 帶入當起點。
  差距      gap_pp = g_after − 共識延伸。超過 ±3 個百分點才下判讀；
            九組假設（r 8/10/12% × exit_pe 15/20/25）方向不一致 → 標「對假設敏感」，當作沒有結論。
已知盲點：差距深負不等於便宜。週期頂峰時市場不信下一財年 EPS 守得住（MU 型），差距會很負；先看修正方向。

Usage: python3 tools/reverse_dcf.py NVDA=141.57 CRWD=256.03          # 一定要給現價；加 --json 輸出 JSON
       python3 tools/reverse_dcf.py NET=392 --r 12 --exit-pe 25 --years 10
       python3 tools/reverse_dcf.py CRWD=256 --start-growth 25         # 查到分析師長期成長預估時帶入（單檔，百分比）
"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SNAP = ROOT / "briefing-out" / "cache" / "fundamentals-snapshot.json"

R_REQ = 0.10            # 要求的年報酬（折現率）
EXIT_PE = 20.0          # N 年後的前瞻本益比
YEARS = 10
GRID_R = (0.08, 0.10, 0.12)
GRID_PE = (15.0, 20.0, 25.0)
FADE_TERMINAL = 0.08    # 以下三個與 fetch_fundamentals.py 的 TERMINAL_GROWTH／DECEL_FACTOR／GROWTH_CAP 同值（測試會擋漂移）
FADE_DECEL = 0.30
FADE_CAP = 0.40
FADE_FLOOR = -0.50
BAND_PP = 3.0           # 差距在 ±3 個百分點內不下判讀
DY_MAX = 0.06
MIN_ANALYSTS = 8
HIGH_PE = 60.0          # 前瞻本益比超過這個倍數 → 提醒 EPS 成長主要來自獲利率擴張

LABEL_HIGH, LABEL_LOW, LABEL_NEAR = "要求高於共識延伸", "要求低於共識延伸", "相近"


def _num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) != float("inf") else None


def fade_cagr(start: float, span: float) -> float:
    """成長率從 start 起、每年向 FADE_TERMINAL 收斂 FADE_DECEL，回 span 年的年化。第一年就已收斂一次。"""
    s = min(max(start, FADE_FLOOR), FADE_CAP)
    cum, left, k = 1.0, span, 0
    while left > 1e-9:
        k += 1
        g = FADE_TERMINAL + (s - FADE_TERMINAL) * (1 - FADE_DECEL) ** k
        step = min(1.0, left)
        cum *= (1 + g) ** step
        left -= step
    return cum ** (1 / span) - 1


def _cagr(series, n):
    """series = [{date, value}, …]；回最近 n 年年化，頭尾任一 ≤ 0 或資料不足回 None。"""
    rows = sorted((r for r in (series or []) if _num(r.get("value")) is not None), key=lambda r: str(r.get("date")), reverse=True)
    if len(rows) <= n:
        return None
    a, b = _num(rows[0]["value"]), _num(rows[n]["value"])
    if not a or not b or a <= 0 or b <= 0:
        return None
    return (a / b) ** (1 / n) - 1


def _g_after(spot, e1, r_p, exit_pe, years, left):
    return (spot * (1 + r_p) ** years / (exit_pe * e1)) ** (1 / (years - left)) - 1


def implied(entry: dict, spot, today: date, r: float = R_REQ, exit_pe: float = EXIT_PE, years: int = YEARS,
            start_growth: float | None = None) -> dict:
    """entry = fundamentals-snapshot.json tickers[T]。算不出來回 {"status": "n/a", "why": …}。成長率一律小數（0.12 = 12%）。"""
    na = lambda why: {"status": "n/a", "why": why}  # noqa: E731
    spot = _num(spot)
    if not spot or spot <= 0:
        return na("沒有現價")
    if not (0 < r < 1) or exit_pe <= 0 or years < 3:
        return na("假設不合理（r 要在 0–1、exit_pe > 0、years ≥ 3）")
    snap = entry.get("snapshot") or {}
    fe = snap.get("forward_estimates") or {}
    cur, nxt = fe.get("curr_fy") or {}, fe.get("next_fy") or {}
    e0, e1 = _num(cur.get("eps_avg")), _num(nxt.get("eps_avg"))
    if e0 is None or e1 is None:
        return na("缺本財年或下一財年 EPS 共識")
    if e1 <= 0:
        return na("下一財年 EPS ≤ 0，本法不適用（改看營收成長與獲利率）")
    try:
        end = date.fromisoformat(str(cur.get("date"))[:10])
    except ValueError:
        return na("缺財年結束日")
    left = (end - today).days / 365
    if left < -0.25:
        return na(f"共識過舊：本財年已在 {end} 結束")
    left = min(max(left, 0.0), 1.0)

    flags = []
    dy = _num((snap.get("highlights") or {}).get("dividend_yield")) or 0.0
    if dy < 0 or dy > DY_MAX:
        flags.append(f"殖利率 {dy:.1%} 超出 0–{DY_MAX:.0%}，已截斷")
        dy = min(max(dy, 0.0), DY_MAX)
    r_p = r - dy                                  # 靠股價與 EPS 要賺到的部分

    ntm = left * e0 + (1 - left) * e1
    fwd_pe = spot / ntm if ntm > 0 else None
    g_all = (1 + r_p) * (fwd_pe / exit_pe) ** (1 / years) - 1 if fwd_pe else None
    g_after = _g_after(spot, e1, r_p, exit_pe, years, left)
    span = years - left
    eps_needed = spot * (1 + r_p) ** years / exit_pe

    g1 = e1 / e0 - 1 if e0 > 0 else None          # 共識：下一財年對本財年
    g0 = _num(cur.get("eps_growth"))              # 共識：本財年對上一財年（資料商給的）
    if start_growth is not None:
        start, start_src = float(start_growth), "given"
    elif g1 is None:
        start, start_src = FADE_CAP, "cap"
        flags.append(f"本財年 EPS ≤ 0，成長率無意義；共識延伸從上限 {FADE_CAP:.0%} 起算")
    else:
        start, start_src = g1, "next_fy"
        if g1 > 1:
            flags.append(f"下一財年 EPS 成長 {g1:+.0%}，低基期；共識延伸從上限 {FADE_CAP:.0%} 起算")
        elif g1 < 0:
            flags.append(f"下一財年 EPS 共識比本財年低（{g1:+.0%}），共識延伸從負成長起算，可能被一次性項目扭曲")
    g_exp = fade_cagr(start, span)
    gap = (g_after - g_exp) * 100

    n_an = _num(nxt.get("eps_num_analysts"))
    if n_an is not None and n_an < MIN_ANALYSTS:
        flags.append(f"下一財年只有 {n_an:.0f} 位分析師，共識薄")
    if fwd_pe and fwd_pe > HIGH_PE:
        flags.append(f"前瞻本益比超過 {HIGH_PE:g} 倍：獲利率還沒到成熟水準，EPS 成長主要靠獲利率擴張，要對照營收成長一起看")
    if g_after < 0:
        flags.append("現價要求的成長是負的：市場不信下一財年 EPS 守得住（週期頂峰常見），先看修正方向，不等於便宜")

    grid = [(_g_after(spot, e1, rr - dy, pe, years, left) - g_exp) * 100 for rr in GRID_R for pe in GRID_PE]
    label = LABEL_HIGH if gap > BAND_PP else LABEL_LOW if gap < -BAND_PP else LABEL_NEAR
    if label == LABEL_HIGH:
        robust = all(x > BAND_PP for x in grid)
    elif label == LABEL_LOW:
        robust = all(x < -BAND_PP for x in grid)
    else:
        robust = None

    fin = snap.get("financials") or {}
    rd = lambda v, n=4: None if v is None else round(v, n)  # noqa: E731
    return {
        "status": "ok", "method": "reverse-dcf-exit-pe", "spot": spot, "r": r, "exit_pe": exit_pe, "years": years,
        "dividend_yield": rd(dy), "fy_left": rd(left, 2), "fwd_pe": rd(fwd_pe, 1), "eps_fy0": e0, "eps_fy1": e1,
        "implied_g_all": rd(g_all), "implied_g_after": rd(g_after),
        "eps_needed": rd(eps_needed, 2), "eps_needed_x_fy1": rd(eps_needed / e1, 2),
        "consensus_g_fy0": rd(g0), "consensus_g_fy1": rd(g1),
        "expected_g": rd(g_exp), "expected_start": rd(min(max(start, FADE_FLOOR), FADE_CAP)), "expected_src": start_src,
        "gap_pp": rd(gap, 1), "label": label, "robust": robust,
        "grid_gap_min_pp": rd(min(grid), 1), "grid_gap_max_pp": rd(max(grid), 1),
        "grid_g_min": rd(min(grid) / 100 + g_exp), "grid_g_max": rd(max(grid) / 100 + g_exp),
        "hist": {"ni_cagr_3y": rd(_cagr(fin.get("net_income_yearly"), 3)), "ni_cagr_5y": rd(_cagr(fin.get("net_income_yearly"), 5)),
                 "rev_cagr_3y": rd(_cagr(fin.get("revenue_yearly"), 3)), "rev_cagr_5y": rd(_cagr(fin.get("revenue_yearly"), 5))},
        "confidence": "low" if flags else "ok", "flags": flags,
    }


def reading(r: dict) -> str:
    """給人看的判讀一句。"""
    if r.get("status") != "ok":
        return "N/A"
    if r["label"] == LABEL_NEAR:
        return LABEL_NEAR
    return r["label"] + ("" if r["robust"] else "（對假設敏感，當作沒有結論）")


def _pct(v):
    if v is None:
        return "—"
    n = round(v * 100)
    return "0%" if n == 0 else f"{n:+d}%"


def _pctf(s):
    v = float(s)
    return v / 100 if abs(v) >= 1 else v


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="反向折現：現價要求的 EPS 成長率 vs 共識延伸")
    ap.add_argument("pairs", nargs="+", metavar="TICKER=現價")
    ap.add_argument("--r", type=_pctf, default=R_REQ, help="要求的年報酬，10 或 0.10 都可（預設 10%%）")
    ap.add_argument("--exit-pe", type=float, default=EXIT_PE, help="N 年後的前瞻本益比（預設 20）")
    ap.add_argument("--years", type=int, default=YEARS, help="持有年數（預設 10）")
    ap.add_argument("--start-growth", type=_pctf, default=None, help="共識延伸的起始成長率（例：分析師長期成長預估 25）；只限單檔")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.start_growth is not None and len(a.pairs) > 1:
        ap.error("--start-growth 只能配單一標的")
    data = json.loads(SNAP.read_text(encoding="utf-8"))["tickers"]
    out, bad = {}, 0
    for p in a.pairs:
        t, _, px = p.partition("=")
        t = t.strip().upper()
        if t not in data:
            out[t] = {"status": "n/a", "why": f"快取沒有這檔，先跑 fetch_fundamentals.py --ticker {t}"}
        else:
            out[t] = implied(data[t], px, date.today(), a.r, a.exit_pe, a.years, a.start_growth)
        bad += out[t]["status"] != "ok"
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 2 if bad == len(out) else 0

    print(f"假設：每年要賺 {a.r:.0%}、{a.years} 年後前瞻本益比 {a.exit_pe:g} 倍。「現價要求」＝本財年與下一財年照共識走，之後每年 EPS 還要長多少。")
    print(f"「共識延伸」＝下一財年成長率（上限 {FADE_CAP:.0%}）每年向 {FADE_TERMINAL:.0%} 收斂三成後的同期年化。只比成長率，不是公允價。\n")
    print("| 標的 | 現價 | 前瞻本益比 | 現價要求 | 共識延伸 | 差距 | 判讀 | 換假設後的要求範圍 | 屆時 EPS 需達 | 共識成長 本財年／下一財年 | 過去 5 年年化 淨利／營收 | 備註 |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for t, r in out.items():
        if r["status"] != "ok":
            print(f"| {t} | — | — | — | — | — | N/A | — | — | — | — | {r['why']} |")
            continue
        h = r["hist"]
        print(f"| {t} | {r['spot']:.2f} | {r['fwd_pe'] if r['fwd_pe'] is not None else '—'} | {_pct(r['implied_g_after'])} | {_pct(r['expected_g'])} "
              f"| {r['gap_pp']:+.1f}pp | {reading(r)} | {_pct(r['grid_g_min'])} 到 {_pct(r['grid_g_max'])} "
              f"| {r['eps_needed']:.2f}（下一財年的 {r['eps_needed_x_fy1']:.1f} 倍） | {_pct(r['consensus_g_fy0'])}／{_pct(r['consensus_g_fy1'])} "
              f"| {_pct(h['ni_cagr_5y'])}／{_pct(h['rev_cagr_5y'])} | {'；'.join(r['flags'])} |")
    print(f"\n讀法：差距為正 = 現價要的成長比共識延伸多（偏貴的方向）；為負 = 要的比較少。±{BAND_PP:g}pp 內不下判讀。"
          f"\n「換假設後的要求範圍」是要求報酬 8–12%、屆時本益比 15–25 倍九組組合的最低到最高。pp = 百分點。")
    return 2 if bad == len(out) else 0


if __name__ == "__main__":
    sys.exit(main())
