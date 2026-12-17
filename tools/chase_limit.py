#!/usr/bin/env python3
"""chase_limit.py — R40 急漲追買限價：手動買單的限價 ≤ 五個交易日前收盤 ×1.10，掛 3 個交易日沒成交就取消（2026-12-17 用戶核准）

只管「用戶自己決定的」新買、買回、加碼；系統單（R20／R30／R38／T6.5）照原規則，由 fill_shadow.py 記影子 `cf-chase`。
依據（描述性，2023-07～2026-12 的成交）：成交價高於上限的 107 筆，改照本規則（盤中碰到上限就成交），60 個交易日後
  平均多 4.6 個百分點 [1.3, 7.9]，去掉貢獻最大 5 檔剩 2.4。同一批股票、用戶沒買的急漲日照做（收盤價近似）少 2.3 個百分點
  → 這是針對追買習慣，不是市場通則。
上限每天重算（五日窗往前滾），所以掛 day 單、隔天重查，不掛 GTC。用戶看過數字仍要買就照買，成交會自動進影子帳。

Usage: python3 tools/chase_limit.py NET AMD          # 需要連網（yfinance）；uv run --directory tools python3 …
"""
import json
import sys
import warnings
from datetime import date, datetime
from zoneinfo import ZoneInfo

CAP_PCT, LOOKBACK, VALID_DAYS = 10.0, 5, 3


def cap_from_closes(rows, session: date):
    """rows = [(date, close)] 由舊到新；session = 打算成交的那個交易日。回傳 (上限, 基準日)，資料不足回 None。"""
    prior = [(d, float(c)) for d, c in rows if d < session and c == c]
    if len(prior) < LOOKBACK:
        return None
    d, c = prior[-LOOKBACK]
    return c * (1 + CAP_PCT / 100), d


def session_date(now: datetime) -> date:
    """美東 16:00 前算當天，之後算隔天（週末、假日無妨：只拿它來切「之前的收盤」）。"""
    d = now.date()
    return d if now.hour < 16 else date.fromordinal(d.toordinal() + 1)


def main(argv=None) -> int:
    tickers = [t.strip().upper() for t in (sys.argv[1:] if argv is None else argv) if not t.startswith("-")]
    if not tickers:
        print(__doc__)
        return 1
    import yfinance as yf  # noqa: PLC0415
    warnings.filterwarnings("ignore")
    ses, bad = session_date(datetime.now(ZoneInfo("America/New_York"))), 0
    for t in tickers:
        try:
            h = yf.Ticker(t.replace(".", "-")).history(period="1mo", auto_adjust=False)["Close"].dropna()
            rows = [(i.date(), v) for i, v in h.items()]
        except Exception as e:  # noqa: BLE001
            rows, err = [], str(e)[:80]
        else:
            err = "收盤資料不足"
        got = cap_from_closes(rows, ses)
        if not got or (ses - [d for d, _ in rows if d < ses][-1]).days > 5:
            print(json.dumps({"ticker": t, "error": err if not got else "收盤資料過舊"}, ensure_ascii=False))
            bad += 1
            continue
        cap, d = got
        last = rows[-1][1]
        print(json.dumps({"ticker": t, "max_limit": round(cap, 2), "base_close_date": d.isoformat(), "last": round(last, 2),
                          "chasing": last > cap, "valid_trading_days": VALID_DAYS,
                          "action": f"限價不高於 {cap:.2f}，day 單，最多掛 {VALID_DAYS} 個交易日（每天重查上限），沒成交就取消"}, ensure_ascii=False))
    return 2 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
