#!/usr/bin/env python3
"""exec_gates.py — 自動下單各支程式共用的判定（2026-12-17，Claude＋GPT-6.3 審查 16 項）

同一件事原本在 auto_exec／position_guard／reentry_gate／evening_pass 各寫一次、彼此不一致，集中在這裡：
  收盤時間（半天交易日 13:00）、掛單算不算還在、剩幾股、警報是否有效、財報前後 48 小時、資料多久以前抓的、今天是否按了暫停。

Usage（evening_pass.sh／reentry_ev_runner.sh 用）：
  python3 tools/exec_gates.py window preclose|close    # 印「開始 結束 最後重試」三個 HHMM（美東）；非交易日印 none
"""
import json
import os
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "briefing-out" / "cache"
ET = ZoneInfo("America/New_York")
CLOSED_STATES = ("ORDER-FULL-FILLED", "ORDER-CANCELLED", "ORDER-CANCELED", "ORDER-REJECTED", "ORDER-EXPIRED", "GONE", "REGISTERED-PRE-SNAPSHOT")
EARN_WINDOW_DAYS = 2            # 財報 ±48 小時 = 前後各 2 個日曆天
STATE_MAX_AGE_MIN = 20          # 下單時，持倉與委託簿最多幾分鐘前抓的（guard 上限 10 分鐘）
FUND_MAX_AGE_H = 72             # R30 加碼用的獲利預估修正最多幾小時前抓的（週五早上 → 週一下午約 76 小時 = 週一沒刷新就不加碼）
REENTRY_FUND_MAX_AGE_H = 100    # 撿回候選在收盤後抓、下一個交易日早上用（週五晚 → 連假後週二早約 90 小時）


def now_et() -> datetime:
    return datetime.now(ET)


# ── 交易時間 ──────────────────────────────────────────────────────────────
def session_close(day: date) -> datetime | None:
    """該日收盤時間（美東）；非交易日 → None。"""
    try:
        import exchange_calendars as xcals
        cal = xcals.get_calendar("XNYS")
        if not cal.is_session(day.isoformat()):
            return None
        return cal.session_close(day.isoformat()).to_pydatetime().astimezone(ET)
    except ImportError:
        if day.weekday() > 4:
            return None
        nov1 = date(day.year, 11, 1)
        thanksgiving = nov1 + timedelta(days=(3 - nov1.weekday()) % 7 + 21)
        half = day == thanksgiving + timedelta(days=1) or (day.month, day.day) in ((12, 24), (7, 3))
        return datetime.combine(day, time(13 if half else 16), ET)


def prev_session(day: date) -> date:
    d = day - timedelta(days=1)
    while session_close(d) is None:
        d -= timedelta(days=1)
    return d


def last_closed_session(now: datetime | None = None) -> date:
    """最近一個已經收盤的交易日。"""
    now = now or now_et()
    c = session_close(now.date())
    return now.date() if c and now >= c else prev_session(now.date())


def pass_window(pas: str, day: date) -> tuple[datetime, datetime, datetime] | None:
    """(開始, 結束, 最後一次重試)；收盤前那輪 = 收盤前 20 到 2 分鐘，收盤後那輪 = 收盤後 15 分鐘到 19:00。"""
    c = session_close(day)
    if c is None:
        return None
    m = lambda n: timedelta(minutes=n)  # noqa: E731
    if pas == "preclose":
        return c - m(20), c - m(2), c - m(10)
    end = datetime.combine(day, time(19), ET)
    return c + m(15), end, end - m(20)


# ── 掛單 ──────────────────────────────────────────────────────────────────
def is_open(o: dict) -> bool:
    """還在委託簿上、可能成交。不認得的狀態（例如撤單處理中、部分成交的其他寫法）一律當成還在：寧可少賣一輪，不要重複賣。
    ORDER-UPDATED（App 改過價）只有最近 4 天還看得到的才算。"""
    s = str(o.get("state") or "")
    if s == "ORDER-UPDATED":
        return (o.get("last_seen") or "") >= (now_et().date() - timedelta(days=4)).isoformat()
    return bool(s) and not s.startswith(CLOSED_STATES)


def filled_shares(o: dict) -> float:
    """券商確認成交的股數；GONE-FILLED-OR-CANCELLED 去向不明，不當成交。"""
    f = float(o.get("filled") or 0)
    if str(o.get("state") or "") == "ORDER-FULL-FILLED":
        return max(f, float(o.get("shares") or 0))
    return f


def remaining(o: dict) -> float:
    return max(0.0, float(o.get("shares") or 0) - float(o.get("filled") or 0))


def fill_date(o: dict) -> str:
    """成交日：快照看到成交股數增加的那天；舊紀錄沒有這欄就用最後看到的日子。"""
    return str(o.get("filled_on") or o.get("last_seen") or o.get("placed") or o.get("first_seen") or "")[:10]


# ── 警報 ──────────────────────────────────────────────────────────────────
def alert_dead(a: dict, today_iso: str) -> str | None:
    """警報已停用／已觸發／已撤／已過期 → 原因；有效 → None。"""
    if a.get("status") in ("triggered", "disabled", "removed"):
        return str(a["status"])
    if a.get("expires") and today_iso > a["expires"]:
        return f"{a['expires']} 已過期"
    return None


# ── 財報窗 ────────────────────────────────────────────────────────────────
def earnings_near(dates, today: date, days: int = EARN_WINDOW_DAYS) -> str | None:
    """任一財報日（上次或下次）在前後 days 天內 → 回那一天。"""
    for d in dates:
        try:
            if d and abs((date.fromisoformat(str(d)[:10]) - today).days) <= days:
                return str(d)[:10]
        except ValueError:
            continue
    return None


def earnings_dates_of(sym: str, dates_cache: dict, hist_cache: dict | None = None) -> list[str]:
    """快取裡這檔的 [下次, 上次]；上次另看歷史檔最新一季（兩個來源都收，缺一個不會漏）。"""
    e = (dates_cache.get("tickers") or {}).get(sym) or {}
    h = ((hist_cache or {}).get("tickers") or {}).get(sym) or {}
    q = (h.get("last_8q") or [{}])[0].get("date")
    return [d for d in (e.get("next_date"), e.get("last_date"), q) if d]


# ── 新鮮度 ────────────────────────────────────────────────────────────────
def age_minutes(ts, now: datetime | None = None) -> float | None:
    """ISO 時間字串距今幾分鐘；沒有、壞掉或沒帶時區 → None。"""
    try:
        t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if t.tzinfo is None:
        return None
    return ((now or datetime.now(timezone.utc)) - t).total_seconds() / 60


def fresh(ts, max_min: float) -> bool:
    a = age_minutes(ts)
    return a is not None and -2 <= a <= max_min


def fund_fetched_at(cache: dict, sym: str):
    """這一檔的基本面實際抓取時間；2026-12-17 以前的快取沒有逐檔時間，退回整檔時間。"""
    x = (cache.get("tickers") or {}).get(sym) or {}
    return x.get("fetched_at") or (cache.get("generated_at") if x else None)


# ── 用戶暫停 ──────────────────────────────────────────────────────────────
def skip_file(day_iso: str, cache_dir=None) -> Path:
    return Path(cache_dir or CACHE) / f"auto-exec-skip-{day_iso}"


def user_skipped(day_iso: str) -> bool:
    """Telegram「今天不要跑」。EVENING_PASS_FORCE=1（手動強跑）不受限。"""
    return os.environ.get("EVENING_PASS_FORCE") != "1" and skip_file(day_iso).exists()


def load(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "window" or sys.argv[2] not in ("preclose", "close"):
        sys.exit(__doc__)
    w = pass_window(sys.argv[2], now_et().date())
    if w is None:
        print("none")        # 非交易日；跟「這支當掉所以沒輸出」分得開
        sys.exit(0)
    print(*(t.strftime("%H%M") for t in w))
