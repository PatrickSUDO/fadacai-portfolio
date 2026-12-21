#!/usr/bin/env python3
"""rdcf_shadow.py — 反向折現差距的前瞻計分帳（2026-12-21 用戶「好做自動計分」；display-only，RULES-LEDGER H19）

驗的假設：現價要求的 EPS 成長明顯高於共識延伸的名字（tools/reverse_dcf.py 的 gap_pp），之後 63 個交易日對基準比較差。
不下單、不發訊息、不進任何閘門。

  log       每週一次：把基本面快取裡各檔的 rdcf_* 記成一列（同一週同一檔只記一次）。runner 每日叫，自己判斷這週記過沒。
  backfill  從每日封存回補：每週取第一個封存日，用當時的共識與前一交易日收盤重算。回補列只當參考，不計入裁決。
  score     滿 63 個交易日的列補上報酬：對 SPY、對自己的基準（半導體 SMH、軟體 IGV、其餘照 bench_hurdle）。
  stats     分「要求高／中間／要求低」三組看之後的超額；/trade-review 讀這個。

分組：要求高 = 差距 > +3pp 且九組假設方向一致；要求低 = 差距 < −3pp 且一致；其餘（相近、對假設敏感）= 中間。
裁決門檻（登記於 2026-12-21，不事後調）：只看 log 記的列（不含回補）；以「檔」為單位（同一檔每週的列高度重疊，不當獨立樣本），
  要求高、要求低兩組各 ≥ 5 檔，且 要求高組的平均對基準超額 − 要求低組 ≤ −5pp，連兩期 /trade-review 成立，
  而且與 priced_in_pct 的等級相關 < 0.8（否則兩者是同一個訊號，只留一個）→ 才討論當 R35 新倉門檻的扣分項。
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
SNAP = ROOT / "briefing-out" / "cache" / "fundamentals-snapshot.json"
ARCHIVE = ROOT / "briefing-out" / "cache" / "archive"
LEDGER = ROOT / "research" / "rdcf-shadow.jsonl"

SCORE_DAYS = 63            # 交易日
CACHE_MAX_AGE_DAYS = 3     # 快取比這個舊就不記（避免把舊差距記成本週）
MIN_TICKERS_PER_SIDE = 5
VERDICT_DIFF_PP = -5.0
SAME_SIGNAL_RHO = 0.8
GROUPS = (("high", "要求高"), ("mid", "中間"), ("low", "要求低"))


def load() -> list:
    if not LEDGER.exists():
        return []
    return [json.loads(l) for l in LEDGER.read_text(encoding="utf-8").splitlines() if l.strip()]


def save(rows: list) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    tmp = LEDGER.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    tmp.replace(LEDGER)


def week_of(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def group_of(label: str, robust) -> str:
    import reverse_dcf as rd
    if robust and label == rd.LABEL_HIGH:
        return "high"
    if robust and label == rd.LABEL_LOW:
        return "low"
    return "mid"


def bench_of(t: str) -> str:
    try:
        from bench_hurdle import bench_for
        return bench_for(t)
    except Exception:  # noqa: BLE001
        return "VOO"


def make_row(d: date, t: str, source: str, price, gap, implied_g, expected_g, label, robust, priced_in) -> dict:
    return {"date": d.isoformat(), "week": week_of(d), "ticker": t, "source": source, "price": price,
            "gap_pp": gap, "implied_g": implied_g, "expected_g": expected_g, "label": label, "robust": robust,
            "group": group_of(label, robust), "priced_in_pct": priced_in, "bench": bench_of(t), "status": "open"}


# ── log ────────────────────────────────────────────────────────────────────
def cmd_log(a) -> int:
    today = date.today()
    rows = load()
    seen = {(r["week"], r["ticker"]) for r in rows}
    try:
        data = json.loads(SNAP.read_text(encoding="utf-8"))["tickers"]
    except Exception as e:  # noqa: BLE001
        print(f"rdcf_shadow log: 讀不到基本面快取（{type(e).__name__}），這次不記")
        return 0
    added = 0
    for t, e in sorted(data.items()):
        sv = e.get("self_valuation") or {}
        if sv.get("rdcf_gap_pp") is None or (week_of(today), t) in seen:
            continue
        try:
            age = (datetime.now(tz=timezone.utc) - datetime.fromisoformat(e["fetched_at"])).days
        except Exception:  # noqa: BLE001
            continue
        if age > CACHE_MAX_AGE_DAYS:
            continue
        rows.append(make_row(today, t, "live", sv.get("rdcf_price"), sv["rdcf_gap_pp"], sv.get("rdcf_implied_g"),
                             sv.get("rdcf_expected_g"), sv.get("rdcf_label"), sv.get("rdcf_robust"), sv.get("priced_in_pct")))
        added += 1
    if added and not a.dry_run:
        save(rows)
    print(f"rdcf_shadow log: {week_of(today)} 新增 {added} 列（帳上共 {len(rows)} 列）")
    return 0


# ── backfill ───────────────────────────────────────────────────────────────
def _raw_closes(tickers: list, start: date):
    """回 {ticker: Series}：當時實際成交的收盤價（把之後的分割還原回去）。"""
    import yfinance as yf
    df = yf.download(tickers, start=(start - timedelta(days=10)).isoformat(), auto_adjust=False, actions=True, progress=False)
    out = {}
    for t in tickers:
        try:
            close = df["Close"][t].dropna()
            sp = df["Stock Splits"][t].reindex(close.index).fillna(0.0)
            factor = sp.where(sp > 0, 1.0)[::-1].cumprod()[::-1].shift(-1).fillna(1.0)   # 之後發生的分割比例連乘
            out[t] = close * factor
        except Exception:  # noqa: BLE001
            continue
    return out


def cmd_backfill(a) -> int:
    import reverse_dcf as rd
    rows = load()
    seen = {(r["week"], r["ticker"]) for r in rows}
    days = sorted(p.name for p in ARCHIVE.iterdir() if (p / "fundamentals-snapshot.json").exists()) if ARCHIVE.exists() else []
    first_of_week = {}
    for d in days:
        try:
            first_of_week.setdefault(week_of(date.fromisoformat(d)), d)
        except ValueError:
            continue
    picks = sorted(first_of_week.values())
    if not picks:
        print("rdcf_shadow backfill: 沒有封存可用")
        return 0
    snaps = {d: json.loads((ARCHIVE / d / "fundamentals-snapshot.json").read_text(encoding="utf-8")).get("tickers", {}) for d in picks}
    tickers = sorted({t for s in snaps.values() for t in s})
    closes = _raw_closes(tickers, date.fromisoformat(picks[0]))
    added = skipped = 0
    for d in picks:
        dd = date.fromisoformat(d)
        if dd >= date.today():
            continue                       # 今天這一週交給 log
        for t, e in sorted(snaps[d].items()):
            if (week_of(dd), t) in seen or t not in closes:
                continue
            prev = closes[t][closes[t].index < d]          # 封存在盤中產生：只用前一交易日收盤
            if prev.empty:
                continue
            px = round(float(prev.iloc[-1]), 2)
            r = rd.implied(e, px, dd)
            if r.get("status") != "ok":
                skipped += 1
                continue
            rows.append(make_row(dd, t, "backfill", px, r["gap_pp"], r["implied_g_after"], r["expected_g"], r["label"], r["robust"],
                                 (e.get("self_valuation") or {}).get("priced_in_pct")))
            seen.add((week_of(dd), t))
            added += 1
    rows.sort(key=lambda r: (r["date"], r["ticker"]))
    if added and not a.dry_run:
        save(rows)
    print(f"rdcf_shadow backfill: {len(picks)} 個週封存，新增 {added} 列、算不出來略過 {skipped}（帳上共 {len(rows)} 列）")
    return 0


# ── score ──────────────────────────────────────────────────────────────────
def cmd_score(a) -> int:
    rows = load()
    due = [r for r in rows if r.get("status") == "open" and (date.today() - date.fromisoformat(r["date"])).days >= 88]
    if due:
        import yfinance as yf
        syms = sorted({r["ticker"] for r in due} | {r["bench"] for r in due} | {"SPY"})
        px = yf.download(syms, start=min(r["date"] for r in due), auto_adjust=True, progress=False)["Close"]

        def fwd(sym, d):
            s = px[sym].dropna()
            s = s[s.index >= d]
            return (s.iloc[SCORE_DAYS] / s.iloc[0] - 1) * 100 if len(s) > SCORE_DAYS else None

        for r in due:
            try:
                me, spy, b = fwd(r["ticker"], r["date"]), fwd("SPY", r["date"]), fwd(r["bench"], r["date"])
            except Exception:  # noqa: BLE001
                continue
            if me is None or spy is None or b is None:
                continue
            r.update(ret63=round(me, 1), ex_spy63=round(me - spy, 1), ex_bench63=round(me - b, 1), status="scored")
        if not a.dry_run:
            save(rows)
    print(f"rdcf_shadow score: 已計分 {sum(1 for r in rows if r.get('status') == 'scored')} / {len(rows)}")
    return 0


# ── stats ──────────────────────────────────────────────────────────────────
def _mean(xs):
    return sum(xs) / len(xs) if xs else None


def spearman(xs, ys):
    """等級相關；樣本 <5 或其中一邊沒有變化回 None。"""
    if len(xs) < 5:
        return None

    def rank(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
                j += 1
            for k in range(i, j + 1):
                r[order[k]] = (i + j) / 2 + 1
            i = j + 1
        return r

    rx, ry = rank(xs), rank(ys)
    mx, my = _mean(rx), _mean(ry)
    sx = sum((x - mx) ** 2 for x in rx) ** 0.5
    sy = sum((y - my) ** 2 for y in ry) ** 0.5
    if not sx or not sy:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(rx, ry)) / (sx * sy)


def by_ticker(rows: list) -> dict:
    """同一檔的多列併成一檔：組別取最常出現的，超額取平均。回 {group: [(ticker, ex_bench, ex_spy), …]}。"""
    per = defaultdict(list)
    for r in rows:
        per[r["ticker"]].append(r)
    out = defaultdict(list)
    for t, rs in per.items():
        g = Counter(r["group"] for r in rs).most_common(1)[0][0]
        out[g].append((t, _mean([r["ex_bench63"] for r in rs]), _mean([r["ex_spy63"] for r in rs])))
    return out


def summarize(rows: list) -> dict:
    """給一批已計分的列，回各組統計與裁決判定用的數字。"""
    res = {"n_rows": len(rows), "n_tickers": len({r["ticker"] for r in rows}), "rows": {}, "tickers": {}}
    bt = by_ticker(rows)
    for g, _ in GROUPS:
        rs = [r for r in rows if r["group"] == g]
        res["rows"][g] = {"n": len(rs), "ex_bench": _mean([r["ex_bench63"] for r in rs]), "ex_spy": _mean([r["ex_spy63"] for r in rs]),
                          "win": _mean([1.0 if r["ex_bench63"] > 0 else 0.0 for r in rs])}
        ts = bt.get(g, [])
        res["tickers"][g] = {"n": len(ts), "ex_bench": _mean([x[1] for x in ts]), "ex_spy": _mean([x[2] for x in ts]),
                             "names": sorted(x[0] for x in ts)}
    hi, lo = res["tickers"]["high"], res["tickers"]["low"]
    res["diff_pp"] = hi["ex_bench"] - lo["ex_bench"] if hi["n"] and lo["n"] else None
    pin = [(r["gap_pp"], r["priced_in_pct"]) for r in rows if r.get("priced_in_pct") is not None]
    res["rho_priced_in"] = spearman([p[0] for p in pin], [p[1] for p in pin])
    res["rho_outcome"] = spearman([r["gap_pp"] for r in rows], [r["ex_bench63"] for r in rows])
    res["enough"] = hi["n"] >= MIN_TICKERS_PER_SIDE and lo["n"] >= MIN_TICKERS_PER_SIDE
    res["meets"] = bool(res["enough"] and res["diff_pp"] is not None and res["diff_pp"] <= VERDICT_DIFF_PP
                        and (res["rho_priced_in"] is None or res["rho_priced_in"] < SAME_SIGNAL_RHO))
    return res


def _fmt(v, unit="pp"):
    return "—" if v is None else f"{v:+.1f}{unit}"


def _print_block(title: str, rows: list) -> dict:
    s = summarize(rows)
    print(f"\n{title}：{s['n_rows']} 列、{s['n_tickers']} 檔")
    if not rows:
        return s
    print("| 組別 | 檔數 | 平均對基準超額（以檔計） | 平均對 SPY 超額（以檔計） | 列數 | 列的勝率（對基準） | 哪些檔 |")
    print("|---|---|---|---|---|---|---|")
    for g, name in GROUPS:
        t, r = s["tickers"][g], s["rows"][g]
        win = "—" if r["win"] is None else f"{r['win']:.0%}"
        print(f"| {name} | {t['n']} | {_fmt(t['ex_bench'])} | {_fmt(t['ex_spy'])} | {r['n']} | {win} | {'、'.join(t['names']) or '—'} |")
    print(f"要求高組 − 要求低組（對基準、以檔計）：{_fmt(s['diff_pp'])}")
    rho = s["rho_priced_in"]
    print("差距與 priced_in_pct 的等級相關：" + ("—（樣本不足）" if rho is None else f"{rho:+.2f}（≥ {SAME_SIGNAL_RHO} 就是同一個訊號）"))
    ro = s["rho_outcome"]
    print("差距與之後超額的等級相關（以列計，列與列高度重疊，只看方向）：" + ("—" if ro is None else f"{ro:+.2f}"))
    return s


def cmd_stats(a) -> int:
    rows = load()
    sc = [r for r in rows if r.get("status") == "scored"]
    live = [r for r in sc if r["source"] == "live"]
    back = [r for r in sc if r["source"] == "backfill"]
    n_live = sum(1 for r in rows if r["source"] == "live")
    print(f"反向折現影子帳：{len(rows)} 列（每週記的 {n_live}、回補 {len(rows) - n_live}），已計分 {len(sc)}。計分 = 之後 {SCORE_DAYS} 個交易日的報酬。")
    print("分組：要求高 = 現價要的成長比共識延伸多 3 個百分點以上且換假設不翻；要求低 = 少 3 個百分點以上且不翻；其餘是中間。pp = 百分點。")
    s_live = _print_block("每週記錄（計入裁決）", live)
    _print_block("回補（定義寫於 2026-12-21，之後才回頭算；只當參考，不計入裁決）", back)
    print()
    if not s_live["enough"]:
        hi, lo = s_live["tickers"]["high"]["n"], s_live["tickers"]["low"]["n"]
        first = min((r["date"] for r in rows if r["source"] == "live"), default=None)
        eta = f"；最早的一列記於 {first}，約 {(date.fromisoformat(first) + timedelta(days=92)).isoformat()} 之後開始有計分" if first and not live else ""
        print(f"裁決：樣本還不夠（要求高 {hi} 檔、要求低 {lo} 檔，兩邊各要 ≥ {MIN_TICKERS_PER_SIDE} 檔）。只列數字，不下結論{eta}。")
    elif s_live["meets"]:
        print(f"裁決：本期達到門檻（要求高組比要求低組差 {s_live['diff_pp']:+.1f}pp ≤ {VERDICT_DIFF_PP:g}pp，且不是 priced_in 的翻版）。"
              "連兩期成立才討論當 R35 的扣分項。")
        return 2
    else:
        print(f"裁決：本期未達門檻（門檻：要求高組 − 要求低組 ≤ {VERDICT_DIFF_PP:g}pp，且與 priced_in 的等級相關 < {SAME_SIGNAL_RHO}）。")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="反向折現差距的前瞻計分帳（display-only）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("log", cmd_log), ("backfill", cmd_backfill), ("score", cmd_score)):
        p = sub.add_parser(name)
        p.add_argument("--dry-run", action="store_true")
        p.set_defaults(fn=fn)
    sub.add_parser("stats").set_defaults(fn=cmd_stats)
    args = ap.parse_args()
    sys.exit(args.fn(args))
