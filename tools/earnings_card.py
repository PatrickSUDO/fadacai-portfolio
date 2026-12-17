#!/usr/bin/env python3
"""earnings_card.py — 財報卡：財報前寫好關鍵數字與三種動作，財報後照卡判定（2026-12-17 用戶核准，取代財報後 7 項計分）

為什麼換：7 項加總會讓一個致命的指引下修被其他六項蓋掉；而且財報對錯與賺不賺錢是兩件事
  （thesis 說對 73%，但預測帳 22 筆實際報酬平均比預測低 11 個百分點）。
卡片只決定「既有規則走哪一條」，不新增下單權限：動作欄必須是既有規則的動作（R32 降桶、不加碼、R30／R20 照原條件…）。

財報後判定四選一：
  broken    關鍵數字破了         → act_broken（信念桶照 R32 當日降級；停止加碼）
  unclear   資料不足或互相矛盾   → 不加碼，note 寫補查日
  priced-in 數字好，但下一財年 EPS 上修幅度 < 股價漲幅 → act_priced（持有或略過，不加碼）
  good      數字好，且 EPS 上修 ≥ 股價漲幅         → act_good（過財報窗後照原規則）
第 7 天用 `day7` 機械比對「下一財年 EPS 改了多少 vs 股價動了多少」，覆核當天的判定。

Usage:
  earnings_card.py due                         # 要寫卡的持倉（財報 ≤4 天）、要判定的、要做第 7 天覆核的
  earnings_card.py add --ticker MU --date 2026-12-17 --timing AMC --why … --kill "…" --price 801.79 \\
      --act-broken … --act-priced … --act-good … [--consensus …] [--implied-pct 8] [--weight-pct 8.3] [--thesis-ref …]
  earnings_card.py result --ticker MU --date 2026-12-17 --verdict broken|unclear|priced-in|good --actual … --guide … [--worst …] [--note …]
  earnings_card.py day7 --ticker MU --date 2026-12-17 --price 850
  earnings_card.py show [--ticker MU]
"""
import argparse
import json
import os
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
CARDS = ROOT / "research" / "earnings-cards.json"
EARN = ROOT / "briefing-out" / "cache" / "earnings-dates.json"
SNAP = ROOT / "briefing-out" / "cache" / "fundamentals-snapshot.json"
ROSTER = ROOT / "research" / "roster.json"
PRE_DAYS = 4            # 財報前幾個日曆日開始催寫卡
VERDICTS = ("broken", "unclear", "priced-in", "good")


def _read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def load() -> dict:
    return _read(CARDS, {"cards": {}})


def save(d: dict) -> None:
    CARDS.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=CARDS.parent, prefix=".earnings-cards-")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, CARDS)


def now_et() -> datetime:
    return datetime.now(ZoneInfo("America/New_York"))


def today_et() -> date:
    return now_et().date()


def held() -> set:
    b = _read(ROSTER, {}).get("buckets", {})
    return {s for k in ("信念", "認列", "樂透") for s in b.get(k, [])}


def fy_eps(ticker: str) -> dict:
    """{財年結束日: EPS 共識}（本財年＋下一財年）。用結束日對，資料商換財年後仍比得到同一年。"""
    s = (_read(SNAP, {}).get("tickers", {}).get(ticker, {}).get("snapshot") or {})
    fe = s.get("forward_estimates") or {}
    return {str(f["date"])[:10]: f["eps_avg"] for f in (fe.get("curr_fy") or {}, fe.get("next_fy") or {}) if f.get("date") and f.get("eps_avg") is not None}


def due(today: date) -> dict:
    cards = load()["cards"]
    dates = _read(EARN, {}).get("tickers", {})
    write, judge, recheck = [], [], []
    for t in sorted(held()):
        d = (dates.get(t) or {}).get("next_date")
        if d and 0 <= (date.fromisoformat(d) - today).days <= PRE_DAYS:
            # 財報日常挪一兩天：5 天內已有未判定的卡就算同一次財報，不重複催
            near = [c for c in cards.values() if c["ticker"] == t and abs((date.fromisoformat(c["date"]) - date.fromisoformat(d)).days) <= 5]
            if not near:
                write.append({"ticker": t, "date": d, "timing": dates[t].get("timing")})
    for c in cards.values():
        d = date.fromisoformat(c["date"])
        if not c.get("verdict"):
            if today > d or (today == d and c.get("timing") == "BMO"):
                judge.append({k: c.get(k) for k in ("ticker", "date", "kill", "consensus", "act_broken", "act_priced", "act_good")})
        elif not c.get("day7") and today >= d + timedelta(days=7):
            recheck.append({"ticker": c["ticker"], "date": c["date"], "verdict": c["verdict"]})
    return {"write": write, "judge": judge, "day7": recheck}


def _card(d, a):
    k = f"{a.ticker.upper()}:{a.date}"
    if k not in d["cards"]:
        raise SystemExit(f"❌ 沒有這張卡：{k}（先 add）")
    return d["cards"][k]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="財報卡")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("due")
    p = sub.add_parser("add")
    for f in ("ticker", "date", "why", "kill", "act-broken", "act-priced", "act-good"):
        p.add_argument(f"--{f}", required=True)
    p.add_argument("--price", type=float, required=True, help="財報前收盤")
    p.add_argument("--timing", choices=["AMC", "BMO"], required=True)
    for f in ("consensus", "thesis-ref", "note"):
        p.add_argument(f"--{f}", default="")
    for f in ("implied-pct", "weight-pct"):
        p.add_argument(f"--{f}", type=float)
    p.add_argument("--force", action="store_true", help="覆寫還沒判定的同一張卡")
    r = sub.add_parser("result")
    for f in ("ticker", "date", "actual", "guide"):
        r.add_argument(f"--{f}", required=True)
    r.add_argument("--verdict", choices=VERDICTS, required=True)
    r.add_argument("--worst", default="", help="法說最不利的一句與出處；沒找到逐字稿寫「未知」")
    r.add_argument("--note", default="")
    s7 = sub.add_parser("day7")
    for f in ("ticker", "date"):
        s7.add_argument(f"--{f}", required=True)
    s7.add_argument("--price", type=float, required=True)
    sh = sub.add_parser("show")
    sh.add_argument("--ticker")
    a = ap.parse_args(argv)
    today = today_et()
    if a.cmd == "due":
        print(json.dumps(due(today), ensure_ascii=False, indent=1))
        return 0
    d = load()
    if a.cmd == "show":
        print(json.dumps([c for c in d["cards"].values() if not a.ticker or c["ticker"] == a.ticker.upper()], ensure_ascii=False, indent=1))
        return 0
    when = date.fromisoformat(a.date)
    if a.cmd == "add":
        t, k = a.ticker.upper(), f"{a.ticker.upper()}:{a.date}"
        if today > when or (today == when and a.timing == "BMO"):
            raise SystemExit("❌ 財報已公布，不能補寫事前卡")
        old = d["cards"].get(k)
        if old and (old.get("verdict") or not a.force):
            raise SystemExit(f"❌ {k} 已存在（{'已判定，不可覆寫' if old.get('verdict') else '要改用 --force'}）")
        d["cards"][k] = {"ticker": t, "date": a.date, "timing": a.timing, "why": a.why, "kill": a.kill, "consensus": a.consensus,
                         "price_before": a.price, "fy_eps_before": fy_eps(t),
                         "implied_pct": a.implied_pct, "weight_pct": a.weight_pct, "act_broken": a.act_broken, "act_priced": a.act_priced,
                         "act_good": a.act_good, "thesis_ref": a.thesis_ref, "note": a.note, "created": today.isoformat()}
        out = d["cards"][k]
    elif a.cmd == "result":
        c = _card(d, a)
        if today < when or (today == when and c.get("timing") == "AMC" and now_et().hour < 16):
            raise SystemExit("❌ 財報還沒公布")
        if c.get("verdict"):
            raise SystemExit(f"❌ 已判定為 {c['verdict']}，不可改判（要更正寫進 trade-review）")
        act = {"broken": c["act_broken"], "unclear": "不加碼，補查後再判", "priced-in": c["act_priced"], "good": c["act_good"]}[a.verdict]
        c.update(verdict=a.verdict, actual=a.actual, guide=a.guide, worst=a.worst or "未知", result_note=a.note, judged=today.isoformat(), action=act)
        out = c
    else:
        c = _card(d, a)
        if today < when + timedelta(days=7):
            raise SystemExit("❌ 還沒滿 7 天")
        before, after = c.get("fy_eps_before") or {}, fy_eps(c["ticker"])
        same = sorted(k for k in before if k in after and before[k] > 0)
        if not same:
            c["day7"] = {"date": today.isoformat(), "reading": "算不出來：EPS 缺值、為負，或兩次共識沒有同一個財年"}
        else:
            k = same[-1]                # 兩次都有的最遠財年
            de, dp = (after[k] / before[k] - 1) * 100, (a.price / c["price_before"] - 1) * 100
            gap = dp - de
            c["day7"] = {"date": today.isoformat(), "fy_end": k, "fy_eps_chg_pct": round(de, 1), "price_chg_pct": round(dp, 1),
                         "reading": "股價動得比獲利預估好，利多已反映" if gap > 2 else "獲利預估改得比股價好" if gap < -2 else "兩者相當（差 2 個百分點內）"}
        out = c
    save(d)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
