#!/usr/bin/env python3
"""reentry_gate.py — 撿回名單的機械閘門（2026-11-12 用戶「這環節能否自動化，我看數據決定即可」）

為什麼：R20 撿回原本靠兩支價格警報每天響一次、早上的 briefing 臨場判斷修正方向，卡在「沒有 365 日 EV」就停住，
等用戶手動跑 /stock-analysis（11/9–11/12 四檔連卡三天；LRCX 低線警報重複響 22 次；LITE 被 Marvell 換股收購後
仍連兩天被標「走強確認」）。這支把整條鏈變成機械判定，只在「數據齊了、過門檻」時送一張 Telegram 決定卡。

每檔撿回候選（thesis-ledger 的 pending `*reentry*` 條目 ∪ 未過期的 `*-reentry-low/high` 警報）依序判：
  held          已在倉 → 不是撿回條目
  retired       用戶按過「不撿回」→ 不再追蹤
  snoozed       用戶按過「等事件」或卡片過期未按 → 到期前不問
  no-trigger    收盤在出場價 ±10% 之內
  revision-fail 到價但 30 日修正條件不過（回檔：下修 ≤ 上修；走強：上修 > 下修；分析師 <8 位不單獨成立）
  special       近 180 天有併購類申報（Form 425／DEFM14A／S-4…）→ 原撿回理由可能不適用，問要不要撤
  blocked       名額滿／財報 ±48 小時／走強分支遇板塊延伸（R31）
  needs-ev      以上都過但沒有新鮮的 365 日 EV → 排進無人值守 /stock-analysis（reentry_ev_runner.sh，每天最多 6 檔）
  ev-fail       EV（用今天收盤重算）< R35 門檻 → 安靜、登 cf-reentry 影子；股價跌到門檻價會自動轉 ready
  ready         過門檻 → 隔天早上 briefing 用即時價再判、直接掛起手倉（2026-11-13 起；AUTO_BUY=False 時才送決定卡）
  auto-pending  起手單已掛、等成交；auto-stale = 掛太久沒成交，要撤

EV 不重跑也每天更新：EV% = 預測帳的 ev_price ÷ 今日收盤 − 1。EV 過期 = 預測日超過 30 天，或預測日之後公司又公布過財報。
「扣歷史偏差後」= 用預測帳已驗收樣本的（實際發生率 ÷ 預測機率）對樂觀／悲觀機率做半強度修正後重算，只顯示不裁決。

2026-11-13 改（用戶「改」，AMD 檢討後）：ready 不再送卡——
  ① 還沒到價的候選也先把 EV 算好（precompute，離觸發線近的先跑）；scan 每晚把修正數字、財報日、併購申報都存進 state；
  ② 早上 briefing 拿 Firstrade 即時價跑 `live --prices …`（不連網的純判定），過門檻的直接掛起手倉（≤ $3,000、一天最多 2 檔、
     不動 $8,000 緩衝、不自動賣 VOO），掛完 `mark-bought`；事後在 Telegram 報「✅ 已自動執行」。
  仍送卡的只有併購類特殊情況；已有未結決定卡的名字（例：CRDO 11/12）以按鈕為準，不自動買。AUTO_BUY = False 可改回送卡。
「等」「不撿回」「撤條目」由本腳本 apply 機械處理。

2026-11-13 三改（FSLY 案，用戶「所有要跑 stock analysis 的警報都自動」）：候選多一類「觀察警報」（source=watch）——
  未持有個股、mode=briefing_only 的到價警報（不含 *-reentry-*、指數、標了 "analysis": false 的）。原本每天由 briefing 寫一句
  「要先跑個股分析」就停住（FSLY-ev-entry 響了 16 次沒人跑）。現在跟撿回同一條鏈：到價（單邊）→ 修正方向 → 併購申報 →
  名額／財報窗／R31 → 缺 EV 的當晚自動跑 → 對 R35 門檻判定。差別：新名字不自動買，過門檻一律送決定卡（id 前綴 entry-），
  按「買」之後由 live 出單；還沒到價的只在離觀察線 10% 內才先算 EV。

2026-11-13 再改（CRDO 退單案，用戶「你改下單邏輯」）：卡片上按「買」的單原本由 briefing 照抄卡片文字的價格（前一日收盤
  $139.81）去掛；當天跳空跌到 $128，限價高出市價 9%，送出一秒後被市場端以 ref 1500（excessive price）退件。現在：
  ① 限價一律由 `order_limit()` 決定 = min(即時價, 卡片價)，永遠不高於市價；
  ② 卡片單也從 `live` 的 orders 出來（source=card，股數照卡片），briefing 不再讀卡片文字自己定價；
  ③ `mark-bought` 必須帶 `--state`（get_orders 回的該單狀態）；被退／已撤的單拒絕登記。卡片單掛失敗時卡片維持 answered，
     隔天用新的即時價再判，不必另開一張決定卡。

Usage:
  python3 tools/reentry_gate.py scan [--dry-run] [--prices AMD=585.3,LRCX=233.78] [--no-network]
  python3 tools/reentry_gate.py apply            # 只處理已回答的按鈕（不抓價）
  python3 tools/reentry_gate.py status           # 印上次 scan 的表
  python3 tools/reentry_gate.py queue            # 印待跑 EV 的代號（一行一檔，runner 讀）
  python3 tools/reentry_gate.py mark-run TICKER ok|fail
  python3 tools/reentry_gate.py watch            # 早上要報即時價的代號
  python3 tools/reentry_gate.py live --prices AMD=477.2,LRCX=171.5     # 即時價重判 → 可掛的起手倉買單（不下單）
  python3 tools/reentry_gate.py mark-bought TICKER --order-id G… --qty N --limit P --state ORDER-SUBMITTED
  python3 tools/reentry_gate.py clear-order TICKER                     # 起手單撤掉之後
  python3 tools/reentry_gate.py selftest
"""
import argparse
import json
import re
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
import exec_gates as eg  # noqa: E402

THESIS = ROOT / "research" / "thesis-ledger.json"
ALERTS = ROOT / "research" / "price-alerts.json"
EV_LEDGER = ROOT / "research" / "ev-ledger.jsonl"
DECISIONS = ROOT / "research" / "decisions.json"
POS_STATE = ROOT / "research" / "position-state.json"
REGISTRY = ROOT / "research" / "order-registry.json"
HURDLES = ROOT / "research" / "benchmark-hurdles.json"
STATE = ROOT / "research" / "reentry-gate-state.json"
FUND = ROOT / "briefing-out" / "cache" / "fundamentals-snapshot.json"
OUT = ROOT / "briefing-out" / "cache" / "reentry-gate.json"
ET = ZoneInfo("America/New_York")

BAND_LOW, BAND_HIGH = 0.90, 1.10        # 與 trade_ledger.REENTRY_LOW/HIGH 一致
MIN_ANALYSTS = 8                         # H13：分析師 <8 位的修正不單獨觸發
REV_STALE_DAYS = 45                      # 距上次財報超過此天數的修正數字標過期（只標示，不擋）
EV_FRESH_DAYS = 30
EV_MIN_HORIZON = 300
EV_RUNS_PER_DAY = 6                      # 2026-11-14 用戶「多檔一點」：實測無人值守一檔 5–7 分鐘（11/13 BE 5 分 22 秒、DDOG 7 分 05 秒），
                                         # 慢的不是分析，上限原本只是保守值 → 2 改 6（一晚約 40 分鐘），不另做低配版
EV_RETRY_DAYS = 3                        # 無人值守分析失敗後隔幾天再試
STARTER_PCT, STARTER_CAP_USD = 0.02, 3000.0   # H10 起手 ≤2%；$3,000 = T6.5 無人值守新增曝險上限
STARTER_PCT_RICH = 0.015                 # priced_in_pct > +150% 的名字
STARTER_PCT_LEFTSIDE = 0.01              # R38（2026-12-03 用戶）：左側名單（警報 id 結尾 -ls-watch）分三批、每批 1%、單檔上限 3%
LEFTSIDE_POOL_MAX = 4                    # R38 衝突裁決（2026-12-03）：左側部位同時最多 4 檔（算在 18 檔名額內），滿了不再開第一批
CASH_BUFFER = 8000.0                     # R24 固定緩衝
EARNINGS_BLACKOUT_DAYS = eg.EARN_WINDOW_DAYS   # R18 財報 ±48 小時（前後都算）
ASK_EXPIRE_DAYS = 5
SNOOZE_DEFAULT_DAYS = 14
MERGER_FORMS = {"425", "DEFM14A", "PREM14A", "SC TO-T", "SC TO-T/A", "SC 14D9", "S-4", "S-4/A", "SC 13E3"}
MERGER_LOOKBACK_DAYS = 180
CALIB_MIN_N, CALIB_SHRINK = 5, 0.5
# 2026-11-13 用戶「改」（AMD 檢討：11/9 盤中 $477 到價且會過門檻，但流程要等收盤、等人按按鈕，一天就錯過）：
#   ① 出場後就先把 EV 算好（不等到價）；② 早上簡報拿即時價跑 `live`，過門檻直接掛起手倉，不送決定卡。
#   併購類特殊情況仍送卡；已有未結決定卡的名字不自動買。改回送卡：AUTO_BUY = False。
AUTO_BUY = True
PRECOMPUTE_EV = True
PRECOMPUTE_WATCH_MAX_DIST = 0.10         # 觀察警報還沒到價時，離觀察線 10% 以內才先算 EV（太遠的算了也會過期）
AUTO_BUYS_PER_DAY = 2
AUTO_MIN_USD = 500.0                     # 現金只夠買不到這個金額就不掛
AUTO_ORDER_LIVE_DAYS = 7                 # 起手單掛出後幾個日曆天內視為「等成交」，超過請撤
INFLIGHT = ROOT / "briefing-out" / "cache" / "fund-exec-inflight.json"   # fund_exec.py 正在替哪幾檔下單（防簡報同時重複掛）
INFLIGHT_MAX_MIN = 15
FUND_PREFIX = "fund-"                    # 現金不夠買滿起手倉時問「要不要賣停泊 ETF 補足」的卡（2026-12-21）
SHRINK_ASK_RATIO = 0.5                   # 現金只夠買不到原訂股數的一半 → 不悄悄縮單，改送卡。FN 12/8：卡片寫 6 股、現金只夠 3 股就只買了 3 股
CARD_PREFIXES = ("reentry-", "entry-")     # 本閘門開的決定卡：撿回＝reentry-，觀察警報的新名字＝entry-
CARD_BUY_MAX_DAYS = 7                    # 按了「買」的卡片最多等幾個日曆天；期間每天用即時價重判，到期還掛不出去就作廢、不追價
TICKER_RE = re.compile(r"^[A-Z.]{1,6}$")   # 排除 ^VIX 這類指數
EV_SPOT_DROP_STALE = 0.15                # 股價比 EV 預測當時低超過 15% → EV 視為過期、當晚重算（跌這麼多通常有新消息；
                                         # 不擋的話「跌越多、EV% 越漂亮」會讓舊 EV 自動去接刀）。往上漲不用擋——漲了 EV% 自然變小。


# ── io ────────────────────────────────────────────────────────────────────
def today_et() -> date:
    return datetime.now(ET).date()


def jload(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def jsave(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def run(cmd: list[str], timeout: int = 180) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=ROOT)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as e:  # noqa: BLE001
        return 124, str(e)


def tstate(state: dict, tk: str) -> dict:
    return state.setdefault("tickers", {}).setdefault(tk, {})


# ── 候選 ──────────────────────────────────────────────────────────────────
def exit_price_of(thesis: dict) -> float | None:
    for src, pat in ((thesis.get("ev_snapshot") or "", r"出場價\s*\$?([\d.]+)"), (thesis.get("thesis") or "", r"出場\s*@\s*\$?([\d.]+)")):
        m = re.search(pat, src)
        if m:
            try:
                return float(m.group(1))
            except ValueError:
                pass
    return None


def candidates(today: date) -> dict:
    """ticker → {exit, thesis_id, source, expires}。thesis 優先；thesis 已結但警報未過期者也算（CRDO 11/12 案）。
    source=watch 的是觀察警報（多帶 level／dir／alert_id／note），只有單邊觸發線，沒有出場價。"""
    out: dict[str, dict] = {}
    for t in jload(THESIS, {"theses": []}).get("theses", []):
        if t.get("status") != "pending" or "reentry" not in (t.get("slug") or ""):
            continue
        px = exit_price_of(t)
        if px:
            out[t["ticker"].upper()] = {"exit": px, "thesis_id": t["id"], "source": "thesis", "exit_date": t.get("created")}
    for a in jload(ALERTS, {"alerts": []}).get("alerts", []):
        m = re.match(r"^(.+)-reentry-(low|high)$", a.get("id", ""))
        if not m or not a.get("level"):
            continue
        tk = m.group(1).upper()
        if tk in out or (a.get("expires") and a["expires"] < today.isoformat()):
            continue
        px = a["level"] / (BAND_LOW if m.group(2) == "low" else BAND_HIGH)
        out[tk] = {"exit": round(px, 2), "thesis_id": None, "source": "alert", "exit_date": a.get("created"), "expires": a.get("expires")}
    # 觀察警報（2026-11-13 用戶「所有要跑 stock analysis 的警報都自動」，FSLY 案）：未持有個股、mode=briefing_only 的到價警報，
    # 原本每天由 briefing 寫一句「要先跑個股分析」就停住（FSLY-ev-entry 響了 16 次）。現在跟撿回走同一條鏈，只是單邊觸發、
    # 過門檻一律送決定卡（新名字不自動買）。警報加 "analysis": false 可排除。
    held = held_of(jload(POS_STATE, {}))
    for a in jload(ALERTS, {"alerts": []}).get("alerts", []):
        aid, tk = a.get("id", ""), (a.get("symbol") or "").upper()
        if (re.search(r"-reentry-(low|high)$", aid) or a.get("mode") != "briefing_only" or a.get("status") == "disabled"
                or a.get("analysis") is False or a.get("type") not in ("price_below", "price_above") or not a.get("level")
                or not TICKER_RE.match(tk) or tk in out or tk in held
                or (a.get("expires") and a["expires"] < today.isoformat())):
            continue
        out[tk] = {"exit": a["level"], "level": a["level"], "dir": "below" if a["type"] == "price_below" else "above",
                   "thesis_id": None, "source": "watch", "alert_id": aid, "note": a.get("note"),
                   "exit_date": a.get("created"), "expires": a.get("expires")}
    return out


def with_card_cands(cands: dict, state: dict) -> list[dict]:
    """還沒結案的決定卡（open／answered）對應的名字留在候選裡，直到卡片結案。
    2026-12-28：SITM／FLEX／FORM 按了「買」之後掉出左側名單，觀察警報被收走 → 不再是候選 → 沒有任何流程接手，
    卡片停在 answered 12 個交易日。送卡當下的候選條件存在 state 的 `card_cand`，名字離開名單時從這裡接回來。
    接不回來的（沒有存檔）回傳清單，由 scan／live 的輸出列出，不默默消失。"""
    lost = []
    for d in jload(DECISIONS, {"decisions": []}).get("decisions", []):
        tk = (d.get("ticker") or "").upper()
        if not d.get("id", "").startswith(CARD_PREFIXES) or d.get("status") not in ("open", "answered") or not tk or tk in cands:
            continue
        st = state.get("tickers", {}).get(tk, {})
        if st.get("retired"):
            continue
        cc = st.get("card_cand") or {}
        if cc.get("card_id") == d["id"] and cc.get("exit"):
            cands[tk] = {**{k: v for k, v in cc.items() if k != "card_id"}, "orphan": True}
        else:
            lost.append({"id": d["id"], "ticker": tk, "status": d["status"],
                         "why": "這檔已不在候選名單、也沒有送卡當時的條件可接回；按了「買」的 "
                                f"{CARD_BUY_MAX_DAYS} 天後自動作廢，要買請重新設觀察警報"})
    return lost


def held_of(pos: dict) -> set:
    ps = pos.get("positions", [])
    return {p.get("symbol") for p in ps} if isinstance(ps, list) else set(ps)


# ── 資料 ──────────────────────────────────────────────────────────────────
def fetch_closes(tickers: list[str]) -> dict[str, float]:
    if not tickers:
        return {}
    import yfinance as yf
    out = {}
    df = yf.download(tickers, period="5d", interval="1d", auto_adjust=False, progress=False, group_by="ticker", threads=True)
    for tk in tickers:
        try:
            s = (df[tk]["Close"] if len(tickers) > 1 else df["Close"]).dropna()
            if hasattr(s, "columns"):
                s = s.iloc[:, 0]
            if len(s):
                out[tk] = round(float(s.iloc[-1]), 2)
        except Exception:  # noqa: BLE001
            continue
    return out


def earnings_dates(tk: str, today: date) -> tuple[str | None, str | None]:
    """(上次已公布財報日, 下次財報日)；抓不到回 None。"""
    try:
        import yfinance as yf
        df = yf.Ticker(tk).get_earnings_dates(limit=12)
        days = sorted({d.date() for d in df.index})
        past = [d for d in days if d <= today]
        fut = [d for d in days if d > today]
        return (past[-1].isoformat() if past else None, fut[0].isoformat() if fut else None)
    except Exception:  # noqa: BLE001
        return None, None


def revisions(tk: str, st: dict, today: date, network: bool) -> dict:
    """本財年 30 日 EPS 修正上修／下修家數；當天沒抓過就先補抓單票進 cache。"""
    if network and st.get("fund_fetched") != today.isoformat():
        rc, _ = run([sys.executable, str(TOOLS / "fetch_fundamentals.py"), "--ticker", tk], timeout=240)
        if rc == 0:
            st["fund_fetched"] = today.isoformat()
    f = jload(FUND, {})
    x = (f.get("tickers") or f).get(tk) or {}
    fe = (x.get("snapshot") or {}).get("forward_estimates") or x.get("forward_estimates") or {}
    cur = fe.get("curr_fy") or fe.get("next_fy") or {}
    up, dn, n = cur.get("revisions_up_30d"), cur.get("revisions_down_30d"), cur.get("eps_num_analysts")
    ts = eg.fund_fetched_at(f, tk) if "tickers" in f else None
    if cur and eg.fresh(ts, eg.REENTRY_FUND_MAX_AGE_H * 60):      # 2026-12-17：看這一檔自己的抓取時間，舊資料不能標成今天的
        rv = {"up": int(up or 0), "down": int(dn or 0), "n": int(n or 0), "have": True,
              "priced_in_pct": (x.get("self_valuation") or {}).get("priced_in_pct")}
        st["rev"] = {**rv, "asof": today.isoformat(), "fetched_at": ts}
        return rv
    # 早上 runner 的 fetch_fundamentals 只抓持倉，會把昨晚 prewarm 補進共用快取的候選蓋掉
    # （2026-11-16 AMD 盤中低 502.22 穿過門檻價 503.68，live 卻回 no-data）→ 用 state 裡昨晚存的那份
    old = st.get("rev")
    if old and (eg.fresh(old["fetched_at"], eg.REENTRY_FUND_MAX_AGE_H * 60) if old.get("fetched_at")
                else (today - date.fromisoformat(old["asof"])).days <= 4):
        return {k: v for k, v in old.items() if k not in ("asof", "fetched_at")}
    return {"up": 0, "down": 0, "n": 0, "have": False, "priced_in_pct": None}


def merger_filing(tk: str, st: dict, today: date, network: bool) -> dict | None:
    """近 180 天有沒有併購類申報（Form 425／DEFM14A／S-4…）。一天查一次，結果記在 state。
    來源用 yfinance 的申報清單——本機直連 sec.gov 會回 403（2026-11-12 實測）。收購方自己也會有 425，同樣算特殊情況。"""
    if st.get("sec_checked") == today.isoformat() or not network:
        return st.get("special")
    try:
        import yfinance as yf
        cut = (today - timedelta(days=MERGER_LOOKBACK_DAYS)).isoformat()
        hits = sorted((str(f.get("date"))[:10], str(f.get("type"))) for f in (yf.Ticker(tk).get_sec_filings() or [])
                      if str(f.get("type")) in MERGER_FORMS and str(f.get("date"))[:10] >= cut)
        st["sec_checked"] = today.isoformat()
        st["special"] = {"kind": "merger", "form": hits[0][1], "first_filed": hits[0][0], "n": len(hits)} if hits else None
        st.pop("sec_error", None)
    except Exception as e:  # noqa: BLE001
        st["sec_error"] = str(e)[:120]
    return st.get("special")


def prewarm(tk: str, st: dict, today: date) -> None:
    """收盤後把每檔候選的修正數字、財報日、併購申報都抓好存起來——早上 `live` 用即時價判定時不再連網。"""
    revisions(tk, st, today, True)
    le, ne = earnings_dates(tk, today)
    if not ne:                          # yfinance 沒有下次日期 → 退回基本面快取的財報日；兩邊都沒有就留空，classify 會擋
        f = jload(FUND, {})
        rd = (((((f.get("tickers") or f).get(tk) or {}).get("base_rate") or {}).get("next_earnings") or {}).get("report_date") or "")[:10]
        ne = rd if rd > today.isoformat() else None
    if le or ne:
        st["last_earnings"], st["next_earnings"] = le, ne
    merger_filing(tk, st, today, True)


def latest_ev(tk: str, today: date, last_earn: str | None) -> dict | None:
    best = None
    try:
        lines = EV_LEDGER.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return None
    for ln in lines:
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if e.get("ticker") != tk or e.get("status") != "pending" or (e.get("horizon_days") or 0) < EV_MIN_HORIZON:
            continue
        if not e.get("ev_price") and e.get("ev_pct") is not None and e.get("spot"):
            e["ev_price"] = round(e["spot"] * (1 + e["ev_pct"] / 100), 2)
        if not e.get("ev_price"):
            continue
        if best is None or (e.get("forecast_date") or "") > (best.get("forecast_date") or ""):
            best = e
    if best is None:
        return None
    fd = best.get("forecast_date") or ""
    stale = None
    if fd < (today - timedelta(days=EV_FRESH_DAYS)).isoformat():
        stale = f"預測日 {fd} 超過 {EV_FRESH_DAYS} 天"
    elif last_earn and last_earn > fd:
        stale = f"預測日 {fd} 之後已公布財報（{last_earn}）"
    best["_stale"] = stale
    return best


def calibration() -> dict | None:
    """已驗收且有機率的樣本：樂觀／悲觀的（實際發生率 ÷ 平均預測機率），向 1 收一半。樣本不足回 None。"""
    rows = []
    try:
        for ln in EV_LEDGER.read_text(encoding="utf-8").splitlines():
            e = json.loads(ln)
            r = e.get("resolution") or {}
            if e.get("status") == "resolved" and r.get("bucket") and e.get("p_bull") is not None:
                rows.append(e)
    except Exception:  # noqa: BLE001
        return None
    n = len(rows)
    if n < CALIB_MIN_N:
        return None
    out = {"n": n}
    for cls, pk in (("bull", "p_bull"), ("bear", "p_bear")):
        pred = sum(e[pk] for e in rows) / n
        freq = 100.0 * sum(1 for e in rows if e["resolution"]["bucket"] == cls) / n
        ratio = freq / pred if pred else 1.0
        out[cls] = round(1 + (ratio - 1) * CALIB_SHRINK, 3)
    return out


def calibrated_ev_price(ev: dict, cal: dict | None) -> float | None:
    if not cal or any(ev.get(k) is None for k in ("p_bull", "p_base", "p_bear", "fv_bull", "fv_base", "fv_bear")):
        return None
    pb, pr = ev["p_bull"] * cal["bull"], ev["p_bear"] * cal["bear"]
    if pb + pr > 100:
        pb, pr = pb * 100 / (pb + pr), pr * 100 / (pb + pr)
    pm = 100 - pb - pr
    return round((pb * ev["fv_bull"] + pm * ev["fv_base"] + pr * ev["fv_bear"]) / 100, 2)


def required_ev(tk: str) -> tuple[str, float]:
    import bench_hurdle as bh
    cfg = jload(HURDLES, {"hurdle_12m_pct": {"VOO": 9.0}, "margin_pp": 10.0})
    b = bh.bench_for(tk)
    return b, cfg["hurdle_12m_pct"].get(b, cfg["hurdle_12m_pct"]["VOO"]) + cfg["margin_pp"]


# ── 判定 ──────────────────────────────────────────────────────────────────
def classify(tk: str, c: dict, close: float | None, *, pos: dict, st: dict, today: date, network: bool = False,
             cal: dict | None, live_decision: str | None, inputs: dict | None = None) -> dict:
    """純判定：只讀快取（prewarm 存的）與傳進來的價格，不連網。`close` 可以是收盤價，也可以是早上的即時價。
    `inputs`（測試用）可直接給 rev／ev／req，不讀檔。`network` 參數保留相容、不再使用。"""
    inputs = inputs or {}
    watch = bool(c.get("dir"))
    if watch:                                   # 觀察警報：單邊觸發線
        lo, hi = (c["level"], None) if c["dir"] == "below" else (None, c["level"])
    else:
        lo, hi = round(c["exit"] * BAND_LOW, 2), round(c["exit"] * BAND_HIGH, 2)
    row = {"ticker": tk, "kind": "watch" if watch else "reentry", "exit": c["exit"], "exit_date": c.get("exit_date"), "close": close,
           "source": c["source"], "thesis_id": c.get("thesis_id"), "low": lo, "high": hi, "decision_id": live_decision}
    if watch:
        row.update(alert_id=c.get("alert_id"), alert_note=c.get("note"))

    def done(state: str, why: str) -> dict:
        row.update(state=state, why=why)
        return row

    if tk in held_of(pos):
        return done("held", "已在倉，不是撿回條目")
    if st.get("retired"):
        return done("retired", f"{st['retired']} 已裁決不撿回")
    ao = st.get("auto_order")
    if ao:
        age = (today - date.fromisoformat(ao["date"])).days
        row["auto_order"] = ao
        if age <= AUTO_ORDER_LIVE_DAYS:
            return done("auto-pending", f"{ao['date']} 已掛起手單 {ao.get('qty')} 股 @{ao.get('limit')}（{ao.get('order_id')}），等成交")
        return done("auto-stale", f"起手單 {ao.get('order_id')} 掛了 {age} 天沒成交 → 撤單後跑 clear-order")
    if close is None:
        return done("no-data", "抓不到價格")
    row["vs_exit_pct"] = round((close / c["exit"] - 1) * 100, 1)

    last_e, next_e = st.get("last_earnings"), st.get("next_earnings")
    row.update(last_earnings=last_e, next_earnings=next_e)
    bench, req = inputs.get("req") or required_ev(tk)
    row.update(bench=bench, required_ev_pct=req)
    ev = inputs["ev"] if "ev" in inputs else latest_ev(tk, today, last_e)
    ev_ok = bool(ev) and not ev.get("_stale")
    if ev_ok and ev.get("spot") and close < ev["spot"] * (1 - EV_SPOT_DROP_STALE):
        ev_ok = False
        ev = {**ev, "_stale": f"股價比 EV 預測當時（{ev['spot']}）低 {(1 - close / ev['spot']) * 100:.0f}%，要重算"}
    row["ev_ready"] = ev_ok
    ev_pct = None
    if ev_ok:
        ev_pct = round((ev["ev_price"] / close - 1) * 100, 1)
        calp = calibrated_ev_price(ev, cal)
        row.update(ev_id=ev["id"], ev_forecast_date=ev.get("forecast_date"), ev_price=ev["ev_price"], ev_pct=ev_pct,
                   ev_cal_pct=round((calp / close - 1) * 100, 1) if calp else None,
                   scenarios=[[ev.get("p_bull"), ev.get("fv_bull")], [ev.get("p_base"), ev.get("fv_base")], [ev.get("p_bear"), ev.get("fv_bear")]],
                   threshold_price=round(ev["ev_price"] / (1 + req / 100), 2))
    else:
        row["ev_stale_why"] = ev["_stale"] if ev else "沒有 365 日 EV"
    ev_note = f"；EV 已備妥（{row['threshold_price']} 以下才過門檻）" if ev_ok else f"；EV 未備（{row['ev_stale_why']}）"

    branch = "low" if lo is not None and close <= lo else "high" if hi is not None and close >= hi else None
    row["branch"] = branch
    if branch is None:
        where = (f"價格 {close} 還沒到觀察線（要 {'≤' if c['dir'] == 'below' else '≥'} {c['level']}）" if watch
                 else f"價格 {close} 在 {lo}–{hi} 之內")
        return done("no-trigger", where + ev_note)
    if st.get("snooze_until") and st["snooze_until"] > today.isoformat():
        return done("snoozed", f"等到 {st['snooze_until']}（{st.get('snooze_why', '用戶裁決')}）")

    rv = inputs.get("rev") or revisions(tk, st, today, False)
    row.update(rev_up=rv["up"], rev_down=rv["down"], rev_n=rv["n"], priced_in_pct=rv.get("priced_in_pct"))
    if not rv.get("have", True):
        return done("no-data", "基本面快取沒有修正數字，或超過 4 天沒更新")
    ok = (rv["down"] <= rv["up"]) if branch == "low" else (rv["up"] > rv["down"])
    if rv["n"] < MIN_ANALYSTS:
        return done("revision-fail", f"分析師只有 {rv['n']} 位（<{MIN_ANALYSTS}），修正不單獨成立" + ev_note)
    if not ok:
        need = "下修 ≤ 上修" if branch == "low" else "上修 > 下修"
        return done("revision-fail", f"30 日修正 {rv['up']}↑:{rv['down']}↓，{'回檔' if branch == 'low' else '走強'}分支要 {need}" + ev_note)
    if last_e:
        row["rev_age_days"] = (today - date.fromisoformat(last_e)).days
        row["rev_stale"] = row["rev_age_days"] > REV_STALE_DAYS

    sp = st.get("special")
    if sp and not st.get("special_ack"):
        row["special"] = sp
        return done("special", f"{sp['first_filed']} 起有併購類申報（{sp['form']}，共 {sp['n']} 份）")

    n_pos, max_pos = pos.get("n_positions") or 0, pos.get("max_positions") or 18
    if n_pos >= max_pos:
        return done("blocked", f"名額滿（{n_pos}/{max_pos}），要先砍一檔" + ev_note)
    if str(c.get("alert_id") or "").endswith("-ls-watch"):
        held_now = {p.get("symbol") for p in pos.get("positions") or []}
        ls_held = sorted(set((jload(ROOT / "research" / "leftside-list.json", {}) or {}).get("positions") or {}) & held_now)
        if len(ls_held) >= LEFTSIDE_POOL_MAX:
            return done("blocked", f"左側部位已有 {len(ls_held)} 檔（上限 {LEFTSIDE_POOL_MAX}：{'、'.join(ls_held)}）" + ev_note)
    near = eg.earnings_near((last_e, next_e), today, EARNINGS_BLACKOUT_DAYS)
    if near:                                    # 2026-12-17：公布後 48 小時也擋（原本只看下次財報日）
        return done("blocked", f"財報 {near} 在 ±48 小時內" + ev_note)
    if not next_e or next_e < today.isoformat():
        return done("blocked", "查不到下次財報日，無法確認不在財報窗內 → 不自動買" + ev_note)
    sg = (pos.get("sector_gate") or {}).get(bench if bench in ("SMH", "IGV") else "SPY") or {}
    if branch == "high" and sg.get("extended"):
        return done("blocked", f"走強分支遇 {bench} 高於 50 日線 {sg.get('ext_sma50_pct')}%（R31），只准回檔買" + ev_note)

    if not ev_ok:
        return done("needs-ev", row["ev_stale_why"])
    if ev_pct < req:
        return done("ev-fail", f"12 個月預期報酬 {ev_pct:+.1f}% < 門檻 {req:.0f}%（跌到 {row['threshold_price']} 以下才過）")
    return done("ready", f"12 個月預期報酬 {ev_pct:+.1f}% ≥ 門檻 {req:.0f}%")


# ── 決定卡 ────────────────────────────────────────────────────────────────
def starter(row: dict, pos: dict) -> dict:
    total = pos.get("total_account_value") or 0
    pct = STARTER_PCT_RICH if (row.get("priced_in_pct") or 0) > 150 else STARTER_PCT
    if str(row.get("alert_id") or "").endswith("-ls-watch"):
        pct = STARTER_PCT_LEFTSIDE
    budget = min(total * pct, STARTER_CAP_USD)
    px = row["close"]
    sh = int(budget // px) if px else 0
    cost = round(sh * px, 2)
    head = (pos.get("cash") or 0) - (pos.get("pending_buy_notional") or 0) - CASH_BUFFER
    return {"shares": sh, "limit": px, "cost": cost, "weight_pct": round(cost / total * 100, 1) if total else None,
            "cash_headroom": round(head, 2), "cash_short": round(max(0.0, cost - head), 2)}


def cash_fit(want: int, px: float, head: float, answer: str | None) -> tuple[str, int]:
    """起手倉遇到現金不夠時怎麼辦，回 (做法, 股數)。answer = 這檔 7 天內的補足卡答案（fund／small／skip／open／None）。
    full 買滿｜shrink 照現金縮單（縮不到一半、或用戶選了只買現金夠的）｜fund 先賣停泊 ETF 再買滿｜ask 送卡｜wait 卡還沒按｜skip 不買。"""
    can = int(max(head, 0) // px) if px else 0
    fits = can >= 1 and can * px >= AUTO_MIN_USD
    if can >= want:
        return "full", want
    if answer == "fund":
        return "fund", want
    if answer == "small":
        return ("shrink", can) if fits else ("skip", 0)
    if answer == "skip":
        return "skip", 0
    if answer == "open":
        return "wait", 0
    if fits and can >= want * SHRINK_ASK_RATIO:
        return "shrink", can
    return "ask", can


def parking_source(pos: dict, roster: dict, shortfall: float) -> dict | None:
    """補足要賣哪一檔停泊 ETF、幾股：roster benchmark_parking 裡市值最大的那一檔。"""
    held = [p for p in pos.get("positions", []) if p.get("symbol") in (roster.get("benchmark_parking") or [])
            and (p.get("last") or 0) > 0 and (p.get("qty") or 0) > 0]
    if not held:
        return None
    p = max(held, key=lambda x: x["last"] * x["qty"])
    sh = int(-(-shortfall // p["last"]))
    if sh < 1 or sh > p["qty"]:
        return None
    return {"symbol": p["symbol"], "shares": sh, "est_usd": round(sh * p["last"], 2), "last": p["last"]}


def fund_answers(today: date) -> dict:
    """每檔最近一張補足卡的狀態：open／fund／small／skip（已處理完的一律當 skip，7 天內不重問）。"""
    cut, out = (today - timedelta(days=AUTO_ORDER_LIVE_DAYS)).isoformat(), {}
    for d in sorted(jload(DECISIONS, {"decisions": []}).get("decisions", []), key=lambda x: x.get("opened") or ""):
        if not d.get("id", "").startswith(FUND_PREFIX) or not d.get("ticker") or (d.get("opened") or "") < cut:
            continue
        st, key = d.get("status"), (d.get("answer") or {}).get("key")
        if st == "open":
            out[d["ticker"]] = ("open", d["id"])
        elif st == "answered" and key in ("fund", "small", "skip"):
            out[d["ticker"]] = (key, d["id"])
        elif st == "done":
            out[d["ticker"]] = ("skip", d["id"])
    return out


def fund_card(tk: str, want: int, can: int, px: float, head: float, src: dict, today: date) -> dict:
    when = "盤中按下馬上執行，休市時按則下一次簡報執行："      # 2026-12-23：tg_flag_decisions 收到答案就叫 fund_exec.py
    opts = [f"fund=賣 {src['symbol']} 補足={when}先賣約 {src['shares']} 股 {src['symbol']}（約 ${src['est_usd']:,.0f}），成交後買滿 {want} 股 {tk}"]
    if can >= 1 and can * px >= AUTO_MIN_USD:
        opts.append(f"small=只買 {can} 股={when}不賣 {src['symbol']}，用現有現金買 {can} 股（約 ${can * px:,.0f}）")
    opts.append("skip=這次不買=不下單；7 天內不再問，之後價格條件還在會重新判定")
    return {"id": f"{FUND_PREFIX}{tk.lower()}-{today:%Y%m%d}", "ticker": tk,
            "question": f"{tk} 起手倉要 {want} 股約 ${want * px:,.0f}，可動用現金只夠 {can} 股。要賣 {src['symbol']} 補足嗎？",
            "detail": f"可動用現金 ${max(head, 0):,.0f}（現金 − 在掛買單 − ${CASH_BUFFER:,.0f} 緩衝），差 ${want * px - max(head, 0):,.0f}。系統不會自己賣停泊部位，所以來問你",
            "expires": (today + timedelta(days=3)).isoformat(), "options": opts}


CARD_BUY_RE = re.compile(r"(\d+)\s*股\s*@\s*\$?([\d.]+)")
BAD_ORDER_STATES = ("REJECT", "CANCEL", "EXPIRE")


def order_limit(live_px: float, cap: float | None = None) -> float:
    """買單限價 = 即時價，且不高於 cap（卡片上用戶同意過的價格）。永遠不高於市價。
    CRDO 2026-11-13：照抄卡片上的前一日收盤 $139.81，當天跳空到 $128，高出市價 9% → 市場端 ref 1500 退件。
    券商的試算（preview）不擋這種單，只能在定價這一步防。"""
    return round(min(live_px, cap) if cap else live_px, 2)


def card_terms(d: dict | None) -> tuple[int, float] | None:
    """從卡片答案的按鈕文字（「買起手倉 21 股 @139.81」）讀回股數與價格上限。"""
    m = CARD_BUY_RE.search(((d or {}).get("answer") or {}).get("label") or "")
    return (int(m.group(1)), float(m.group(2))) if m else None


def md(d: str | None) -> str:
    return date.fromisoformat(d).strftime("%m/%d") if d else "—"


def card(row: dict, pos: dict, cal: dict | None, today: date) -> dict:
    tk, s, watch = row["ticker"], starter(row, pos), row.get("kind") == "watch"
    br = "回檔分支" if row["branch"] == "low" else "走強分支"
    ref = f"觀察線 ${row['exit']}" if watch else f"出場價 ${row['exit']}（{row['vs_exit_pct']:+.1f}%）"
    lines = [f"收盤 ${row['close']}｜{ref}｜{br}",
             f"12 個月預期報酬 {row['ev_pct']:+.1f}%（門檻 {row['required_ev_pct']:.0f}%）"]
    if row.get("ev_cal_pct") is not None:
        warn = "，低於門檻" if row["ev_cal_pct"] < row["required_ev_pct"] else ""
        lines.append(f"扣歷史偏差後 {row['ev_cal_pct']:+.1f}%{warn}（已驗收 {cal['n']} 筆）")
    sc = row.get("scenarios") or []
    if sc and all(p is not None and v is not None for p, v in sc):
        lines.append("三情境：" + "／".join(f"{p:g}% ${v:g}" for p, v in sc))
    rev = f"30 日修正 {row['rev_up']}↑:{row['rev_down']}↓（{row['rev_n']} 位）"
    if row.get("rev_stale"):
        rev += f"，距上次財報 {row['rev_age_days']} 天、數字偏舊"
    lines.append(rev)
    if row.get("next_earnings"):
        lines.append(f"下次財報 {md(row['next_earnings'])}（{(date.fromisoformat(row['next_earnings']) - today).days} 天後）")
    lines.append(f"名額 {pos.get('n_positions')}/{pos.get('max_positions')}｜EV 預測日 {md(row.get('ev_forecast_date'))}")
    if watch and row.get("alert_note"):
        lines.append("警報備註（工具沒驗這段，請自己看）：" + " ".join(row["alert_note"].split())[:220])
    if s["cash_short"] > 0:
        lines.append(f"可動用現金 ${s['cash_headroom']:,.0f}，不夠 ${s['cash_short']:,.0f}，要先賣停泊的 VOO")
    wait_to = (date.fromisoformat(row["next_earnings"]) + timedelta(days=1)) if row.get("next_earnings") and \
        (date.fromisoformat(row["next_earnings"]) - today).days <= 45 else today + timedelta(days=SNOOZE_DEFAULT_DAYS)
    wait_label = f"等 {wait_to.strftime('%m/%d')}" + ("（財報後）再看" if row.get("next_earnings") and wait_to.isoformat() > row["next_earnings"] else " 再看")
    opts = [
        f"buy=買起手倉 {s['shares']} 股 @{s['limit']}=下一次簡報用當時即時價掛長效限價買單 {s['shares']} 股，限價不高於 ${s['limit']}，約 ${s['cost']:,.0f}（帳戶 {s['weight_pct']}%）",
        f"wait={wait_label}=到 {wait_to.strftime('%m/%d')} 前不再問，之後用新數字重算",
        ("skip=不買，撤警報=撤掉這支觀察警報，之後不再追蹤這檔" if watch else
         "skip=不撿回，撤條目=撤掉撿回條目與警報，之後不再追蹤這檔"),
    ]
    return {"id": f"{'entry' if watch else 'reentry'}-{tk}-{today.strftime('%Y%m%d')}", "ticker": tk,
            "question": f"{tk} 過了新倉門檻，要{'開起手倉' if watch else '撿回'}嗎？",
            "detail": "\n".join(lines), "options": opts, "expires": (today + timedelta(days=ASK_EXPIRE_DAYS)).isoformat(),
            "wait_to": wait_to.isoformat(), "starter": s}


def special_card(row: dict, today: date) -> dict:
    tk, sp, watch = row["ticker"], row["special"], row.get("kind") == "watch"
    what = "觀察警報" if watch else "撿回條目"
    ref = f"觀察線 ${row['exit']}" if watch else f"出場價 ${row['exit']}（{row['vs_exit_pct']:+.1f}%）"
    return {"id": f"{'entry' if watch else 'reentry'}-{tk}-special", "ticker": tk,
            "question": f"{tk} 有併購類申報，{what}要撤嗎？",
            "detail": f"{md(sp['first_filed'])} 起有 {sp['n']} 份併購類申報（{sp['form']}）。被收購後股價由收購條件決定，原本的{'進場' if watch else '撿回'}理由可能不適用。\n"
                      f"收盤 ${row['close']}｜{ref}",
            "options": [f"retire=撤掉{what}=撤掉條目與警報，之後不再追蹤這檔",
                        "keep=保留，照一般流程評估=當成一般個股繼續跑預期報酬與門檻"],
            "expires": (today + timedelta(days=ASK_EXPIRE_DAYS)).isoformat()}


def add_decision(c: dict, dry: bool) -> str:
    if dry:
        return "dry-run"
    cmd = [sys.executable, str(TOOLS / "decision_ledger.py"), "add", "--id", c["id"], "--ticker", c["ticker"],
           "--question", c["question"], "--detail", c["detail"], "--expires", c["expires"]]
    for o in c["options"]:
        cmd += ["--option", o]
    rc, out = run(cmd, timeout=60)
    try:
        return json.loads(out).get("action", f"rc={rc}")
    except ValueError:
        return f"rc={rc} {out[:120]}"


# ── 副作用 ────────────────────────────────────────────────────────────────
def disable_reentry_alerts(dry: bool) -> list[str]:
    """撿回價格警報改由本腳本判定 → 關掉每日重複響（LRCX 低線響了 22 次）。警報條目保留當價位紀錄。"""
    data = jload(ALERTS, {"alerts": []})
    hit = []
    for a in data.get("alerts", []):
        if re.search(r"-reentry-(low|high)$", a.get("id", "")) and a.get("status") != "disabled":
            a["status"] = "disabled"
            a["disabled_reason"] = "reentry_gate.py 接手判定（2026-11-12）"
            hit.append(a["id"])
    if hit and not dry:
        jsave(ALERTS, data)
    return hit


def retire(tk: str, c: dict | None, st: dict, today: date, why: str) -> list[str]:
    done = []
    data = jload(ALERTS, {"alerts": []})
    if (c or {}).get("source") == "watch":       # 觀察警報：只撤那一支警報，沒有撿回條目要結
        keep = [a for a in data.get("alerts", []) if a.get("id") != c.get("alert_id")]
        if len(keep) != len(data.get("alerts", [])):
            data["alerts"] = keep
            jsave(ALERTS, data)
            done.append("觀察警報已撤")
        st["retired"] = today.isoformat()
        st["retired_why"] = why
        return done
    keep = [a for a in data.get("alerts", []) if not re.match(rf"^{re.escape(tk)}-reentry-(low|high)$", a.get("id", ""))]
    if len(keep) != len(data.get("alerts", [])):
        data["alerts"] = keep
        jsave(ALERTS, data)
        done.append("警報已撤")
    tid = (c or {}).get("thesis_id") or f"{tk}:reentry-dual-branch"
    rc, out = run([sys.executable, str(TOOLS / "thesis_ledger.py"), "close-untested", "--id", tid,
                   "--exit-date", today.isoformat(), "--note", why], timeout=60)
    done.append("撿回條目已結" if rc == 0 else f"撿回條目未結（{out.strip()[:80]}）")
    st["retired"] = today.isoformat()
    st["retired_why"] = why
    return done


def shadow(tk: str, px: float, note: str, kind: str = "cf-reentry") -> None:
    run([sys.executable, str(TOOLS / "shadow_signals.py"), "record", "--kind", kind, "--ticker", tk,
         "--price", str(px), "--correct-if", "under", "--note", note], timeout=60)


def apply_answers(state: dict, cands: dict, today: date, dry: bool) -> list[dict]:
    """處理 reentry-* 決定：skip／retire → 撤；wait → 延後；keep → 記下不再問；buy 留給 briefing 掛單。過期未按 → 延後 14 天。"""
    out = []
    data = jload(DECISIONS, {"decisions": []})
    for d in data.get("decisions", []):
        if not d.get("id", "").startswith(CARD_PREFIXES) or not d.get("ticker"):
            continue
        tk, st = d["ticker"], tstate(state, d["ticker"])
        sk = "cf-watch-entry" if (cands.get(tk) or {}).get("source") == "watch" else "cf-reentry"
        if d["status"] == "expired" and st.get("handled") != d["id"]:
            st.update(snooze_until=(today + timedelta(days=SNOOZE_DEFAULT_DAYS)).isoformat(), snooze_why="卡片過期未按", handled=d["id"])
            out.append({"id": d["id"], "result": "過期未按 → 14 天內不再問"})
            continue
        ans = d.get("answer") or {}
        if d["status"] == "answered" and ans.get("key") == "buy" and not st.get("auto_order"):
            age = (today - date.fromisoformat((ans.get("at") or today.isoformat())[:10])).days
            funding = any(x.get("id", "").startswith(FUND_PREFIX) and x.get("ticker") == tk and x.get("status") in ("open", "answered")
                          for x in data.get("decisions", []))     # 補足卡還開著＝正在等你決定怎麼付錢，不作廢
            if age > CARD_BUY_MAX_DAYS and not funding:             # 按了買卻一直掛不出去：不無限期留著、也不追價
                note = (f"按「買」後 {age} 天，即時價都沒回到可買條件 → 卡片作廢、不追價；"
                        f"{SNOOZE_DEFAULT_DAYS} 天內不再問")
                if not dry:
                    run([sys.executable, str(TOOLS / "decision_ledger.py"), "done", "--id", d["id"], "--note", f"reentry_gate：{note}"], timeout=60)
                    st.update(handled=d["id"], snooze_until=(today + timedelta(days=SNOOZE_DEFAULT_DAYS)).isoformat(), snooze_why="買卡逾期作廢")
                    st.pop("card_cand", None)
                out.append({"id": d["id"], "key": "buy", "result": ("dry-run：" if dry else "") + note})
                continue
        if d["status"] != "answered" or st.get("handled") == d["id"]:
            continue
        key, note = ans.get("key"), None
        if dry:
            out.append({"id": d["id"], "key": key, "result": "dry-run"})
            continue
        if key in ("skip", "retire"):
            note = "；".join(retire(tk, cands.get(tk), st, today, f"用戶 Telegram 按鈕裁決不撿回（{d['id']}）"))
            px = st.get("last_close")
            if px:
                shadow(tk, px, f"reentry_gate：用戶裁決不買（{d['id']}）；30d 跑輸 = 不買對", sk)
        elif key == "wait":
            to = st.get("wait_to") or (today + timedelta(days=SNOOZE_DEFAULT_DAYS)).isoformat()
            st.update(snooze_until=to, snooze_why="用戶按「等」")
            note = f"延到 {to} 再評估"
        elif key == "keep":
            st["special_ack"] = True
            note = "保留條目，照一般流程評估"
        elif key == "buy":
            st["handled"] = d["id"]            # 掛單由 briefing 照 T6.5 條件執行並 done；這裡不動
            out.append({"id": d["id"], "key": key, "result": "留給 briefing 掛單"})
            continue
        if note:
            run([sys.executable, str(TOOLS / "decision_ledger.py"), "done", "--id", d["id"], "--note", f"reentry_gate：{note}"], timeout=60)
            st["handled"] = d["id"]
            out.append({"id": d["id"], "key": key, "result": note})
    return out


# ── 主流程 ────────────────────────────────────────────────────────────────
def scan(a) -> int:
    today = date.fromisoformat(a.asof) if a.asof else today_et()
    network, dry = not a.no_network, a.dry_run
    state = jload(STATE, {"tickers": {}})
    cands = candidates(today)
    with_card_cands(cands, state)                    # 先接回：撤條目要知道這檔原本是觀察警報還是撿回
    applied = apply_answers(state, cands, today, dry)
    cands = candidates(today)                        # apply 可能剛結掉卡片（作廢／撤條目）→ 重組一次，結案的不再接回
    orphan_cards = with_card_cands(cands, state)
    pos = jload(POS_STATE, {})
    manual = {}
    for kv in (a.prices or "").split(","):
        if "=" in kv:
            k, v = kv.split("=", 1)
            manual[k.strip().upper()] = float(v)
    closes = dict(manual)
    need = [t for t in cands if t not in closes]
    if need and network:
        try:
            closes.update(fetch_closes(need))
        except Exception as e:  # noqa: BLE001
            print(f"warn: 抓收盤價失敗：{e}", file=sys.stderr)
    cal = calibration()
    live = {d["ticker"]: d["id"] for d in jload(DECISIONS, {"decisions": []}).get("decisions", [])
            if d.get("id", "").startswith(CARD_PREFIXES) and d.get("status") in ("open", "answered") and d.get("ticker")}
    held = held_of(pos)
    rows, queue, pre, asked = [], [], [], []

    def may_run(st: dict) -> bool:
        last = st.get("last_ev_run")
        return not last or (today - date.fromisoformat(last)).days >= (EV_RETRY_DAYS if st.get("last_ev_result") == "fail" else 1)

    for tk in sorted(cands):
        st = tstate(state, tk)
        if closes.get(tk):
            st["last_close"] = closes[tk]
        if network and tk not in held and not st.get("retired"):
            try:
                prewarm(tk, st, today)
            except Exception as e:  # noqa: BLE001
                st["prewarm_error"] = str(e)[:120]
        row = classify(tk, cands[tk], closes.get(tk), pos=pos, st=st, today=today, cal=cal, live_decision=live.get(tk))
        s, watch = row["state"], row.get("kind") == "watch"
        auto = AUTO_BUY and not watch                # 觀察警報的新名字不自動買，過門檻一律送卡
        if s == "needs-ev":
            if may_run(st):
                queue.append(tk)
            else:
                row["why"] += f"；{st.get('last_ev_run')} 已跑過（{st.get('last_ev_result')}），{EV_RETRY_DAYS} 天後再試"
        elif PRECOMPUTE_EV and s in ("no-trigger", "revision-fail", "blocked") and not row.get("ev_ready") and row.get("close") and may_run(st):
            # 還沒到價也先把 EV 算好：到價那天早上就能直接判定（AMD 11/9 案）。離觸發線近的先跑。
            dist = min(abs(row["close"] - x) for x in (row["low"], row["high"]) if x is not None) / row["close"]
            if not (watch and s == "no-trigger" and dist > PRECOMPUTE_WATCH_MAX_DIST):
                pre.append((dist, tk))
        elif s == "ready" and auto and not live.get(tk):
            row["auto"] = "明早簡報用即時價再判一次，過門檻直接掛起手倉"
        elif s == "ev-fail":
            key = f"{row['ev_id']}@{row['ev_forecast_date']}"
            if st.get("shadow_logged") != key and not dry:
                shadow(tk, row["close"], f"reentry_gate：R35 不過（EV {row['ev_pct']:+.1f}% < {row['required_ev_pct']:.0f}%），不買；30d 跑輸 = 不買對",
                       "cf-watch-entry" if watch else "cf-reentry")
                st["shadow_logged"] = key
        if s in ("ready", "special") and not live.get(tk) and not (s == "ready" and auto):
            c = card(row, pos, cal, today) if s == "ready" else special_card(row, today)
            ask_key = f"{s}:{row.get('ev_id')}@{row.get('ev_forecast_date')}"
            if st.get("asked_key") != ask_key or st.get("last_state") not in ("ready", "special"):
                res = add_decision(c, dry)
                row["decision_id"] = c["id"]
                asked.append({"id": c["id"], "result": res})
                if not dry and res == "opened":
                    st.update(asked_key=ask_key, last_asked=today.isoformat(), wait_to=c.get("wait_to"),
                              card_cand={**cands[tk], "card_id": c["id"]})
                if dry:
                    row["card_preview"] = c
        if not dry:
            st["last_state"] = s
        rows.append(row)
    queue = (queue + [tk for _d, tk in sorted(pre)])[:EV_RUNS_PER_DAY]
    disabled = disable_reentry_alerts(dry)
    out = {"asof": today.isoformat(), "generated_at": datetime.now(ET).isoformat(timespec="seconds"), "calibration": cal,
           "auto_buy": AUTO_BUY, "rows": rows, "queue": queue, "asked": asked, "applied": applied,
           "orphan_cards": orphan_cards, "alerts_disabled": disabled, "dry_run": dry}
    if not dry:
        jsave(OUT, out)
        jsave(STATE, state)
    print(json.dumps(out if a.json else {"asof": out["asof"], "states": {r["ticker"]: f"{r['state']}｜{r['why']}" for r in rows},
                                         "queue": queue, "asked": asked, "applied": applied, "orphan_cards": orphan_cards,
                                         "alerts_disabled": disabled},
                     ensure_ascii=False, indent=2))
    return 0


def cmd_live(a) -> int:
    """早上簡報用：拿即時價（Firstrade 報價）把每檔候選重判一次，輸出可以直接掛的起手倉買單。不連網、不下單。
    掛單的人（briefing）照 orders 逐筆下單後跑 mark-bought。唯一的副作用：現金只夠買不到一半時開一張「賣停泊 ETF 補足」的決定卡（--dry-run 不開）。"""
    today = date.fromisoformat(a.asof) if a.asof else today_et()
    state = jload(STATE, {"tickers": {}})
    cands, pos, cal = candidates(today), jload(POS_STATE, {}), calibration()
    orphan_cards = with_card_cands(cands, state)
    prices = {}
    for kv in (a.prices or "").split(","):
        if "=" in kv:
            k, v = kv.split("=", 1)
            prices[k.strip().upper()] = float(v)
    # fund_exec.py（按鈕當場執行）用券商此刻的現金、在掛買單與停泊 ETF 買價覆寫早上的快照
    if getattr(a, "cash", None) is not None:
        pos = {**pos, "cash": a.cash}
    if getattr(a, "pending_buy", None) is not None:
        pos = {**pos, "pending_buy_notional": a.pending_buy}
    parking = set(jload(ROOT / "research" / "roster.json", {}).get("benchmark_parking") or [])
    pos = {**pos, "positions": [{**p, "last": prices[p["symbol"]]} if p.get("symbol") in parking and p.get("symbol") in prices else p
                                for p in pos.get("positions", [])]}
    inflight = {} if getattr(a, "inflight_ok", False) else {
        tk for tk, ts in (jload(INFLIGHT, {}) or {}).items() if eg.fresh(ts, INFLIGHT_MAX_MIN)}
    decs = [d for d in jload(DECISIONS, {"decisions": []}).get("decisions", [])
            if d.get("id", "").startswith(CARD_PREFIXES) and d.get("ticker")]
    live = {d["ticker"]: d["id"] for d in decs if d.get("status") in ("open", "answered")}
    is_buy = lambda d: (d.get("answer") or {}).get("key") == "buy"  # noqa: E731
    # 卡片上按了「買」、還沒掛出去（answered）：跟自動單走同一條路——股數照卡片，限價 = min(即時價, 卡片價)
    card_todo = {d["ticker"]: d for d in decs if d.get("status") == "answered" and is_buy(d) and card_terms(d)}
    # 卡片單已處理（done）：7 天內不再自動買同一檔，避免卡片單還在掛、這裡又掛一張
    cut = (today - timedelta(days=AUTO_ORDER_LIVE_DAYS)).isoformat()
    card_done = {d["ticker"]: d["id"] for d in decs
                 if d.get("status") == "done" and is_buy(d) and ((d.get("answer") or {}).get("at") or "")[:10] >= cut}
    bought_today = sum(1 for st in state.get("tickers", {}).values() if (st.get("auto_order") or {}).get("date") == today.isoformat())
    head = (pos.get("cash") or 0) - (pos.get("pending_buy_notional") or 0) - CASH_BUFFER
    ready, skipped, watch = [], [], []
    for tk in sorted(cands):
        st = state.get("tickers", {}).get(tk, {})
        if tk not in prices:
            if st.get("last_state") not in ("held", "retired"):
                watch.append(tk)
            continue
        row = classify(tk, cands[tk], prices[tk], pos=pos, st=st, today=today, cal=cal, live_decision=live.get(tk))
        cd = card_todo.get(tk)
        if row["state"] != "ready":
            if cd:
                skipped.append({"ticker": tk, "state": row["state"],
                                "why": f"卡片 {cd['id']} 已按「買」，但用即時價重判不過：{row['why']} → 今天不掛，卡片保留、明天再判"})
            elif row["state"] not in ("held", "retired", "no-trigger"):
                skipped.append({"ticker": tk, "state": row["state"], "why": row["why"]})
            continue
        if cd:                                      # 用戶按過「買」→ 不看 AUTO_BUY 開關
            row["card"] = cd
            ready.append(row)
        elif live.get(tk) and row.get("kind") == "watch":
            skipped.append({"ticker": tk, "state": "ready", "why": f"決定卡 {live[tk]} 還沒按，新名字不自動買"})
        elif row.get("kind") == "watch":
            skipped.append({"ticker": tk, "state": "ready", "why": "觀察警報的新名字：即時價過門檻，今晚收盤後送決定卡，不自動買"})
        elif not AUTO_BUY:
            skipped.append({"ticker": tk, "state": "ready", "why": "AUTO_BUY 關閉，走決定卡"})
        elif live.get(tk):
            skipped.append({"ticker": tk, "state": "ready", "why": f"已有未結決定卡 {live[tk]}，以你的按鈕為準，不自動買"})
        elif card_done.get(tk):
            skipped.append({"ticker": tk, "state": "ready", "why": f"卡片 {card_done[tk]} 已按「買」並處理過（7 天內不重複自動買）"})
        else:
            ready.append(row)
    # 2026-12-17：名額整批一起算。原本每檔都拿同一個「已有幾檔」去比 18，兩檔同時過就會變 19 檔；掛著還沒成交的新名字也要佔位
    held = held_of(pos)
    roster = jload(ROOT / "research" / "roster.json", {})
    no_slot = {s for k in ("cash_equivalents", "benchmark_parking", "benchmark_slots", "passive_sleeve", "exiting") for s in roster.get(k) or []}
    pending = {o.get("symbol") for o in (jload(REGISTRY, {}).get("orders") or {}).values()
               if o.get("transaction") == "B" and o.get("sec_type") == 1 and eg.is_open(o)}
    pending |= {tk for tk, st in state.get("tickers", {}).items() if (st.get("auto_order") or {}).get("date", "") >= cut}
    pending -= held | no_slot | {None}
    is_ls = lambda tk: str((cands.get(tk) or {}).get("alert_id") or "").endswith("-ls-watch")  # noqa: E731
    ls_pos = set((jload(ROOT / "research" / "leftside-list.json", {}) or {}).get("positions") or {})
    max_pos = pos.get("max_positions") or 18
    slots = max_pos - (pos.get("n_positions") or 0) - len(pending)
    ls_slots = LEFTSIDE_POOL_MAX - len((ls_pos & held) | {t for t in pending if is_ls(t) or t in ls_pos})
    levered = (pos.get("embedded_leverage") or {}).get("breach")
    funds = fund_answers(today)
    ready.sort(key=lambda r: (0 if r.get("card") else 1, -(r["ev_pct"] - r["required_ev_pct"])))   # 卡片單先
    orders = []
    for row in ready:
        tk, cd = row["ticker"], row.get("card")
        if tk in inflight:
            skipped.append({"ticker": tk, "state": "ready", "why": "補足卡按下後 fund_exec.py 正在下這檔的單，這裡不重複掛；幾分鐘後看 Telegram 的結果"})
            continue
        if bought_today + len(orders) >= AUTO_BUYS_PER_DAY:
            skipped.append({"ticker": tk, "state": "ready", "why": f"今天已達自動撿回上限 {AUTO_BUYS_PER_DAY} 檔，明天再判"})
            continue
        if levered:
            skipped.append({"ticker": tk, "state": "ready", "why": "內嵌槓桿超過 1.00（C7），不新增曝險"})
            continue
        if slots < 1:
            skipped.append({"ticker": tk, "state": "ready", "why": f"名額滿：已有 {pos.get('n_positions') or 0} 檔、掛單未成交 {len(pending)} 檔、本批 {len(orders)} 檔，上限 {max_pos}"})
            continue
        if is_ls(tk) and ls_slots < 1:
            skipped.append({"ticker": tk, "state": "ready", "why": f"左側部位（含掛單）已滿 {LEFTSIDE_POOL_MAX} 檔"})
            continue
        s, terms = starter(row, pos), card_terms(cd)
        cap = terms[1] if terms else None
        qty, px = (terms[0] if terms else s["shares"]), order_limit(row["close"], cap)
        want, (ans, fund_id) = qty, funds.get(tk, (None, None))
        mode, qty = cash_fit(want, px, head, ans)
        fund = None
        if mode in ("ask", "fund"):
            fund = parking_source(pos, roster, want * px - max(head, 0))
            if not fund:
                skipped.append({"ticker": tk, "state": "ready", "why": f"可動用現金 ${max(head, 0):,.0f} 不夠掛起手倉，也沒有夠賣的停泊 ETF"})
                continue
        if mode == "ask":
            card = fund_card(tk, want, qty, px, head, fund, today)
            res = add_decision(card, getattr(a, "dry_run", False))
            skipped.append({"ticker": tk, "state": "ready", "fund_card": card["id"], "card_result": res,
                            "why": f"可動用現金 ${max(head, 0):,.0f} 只夠 {qty}/{want} 股（縮超過一半）→ 不縮單，已送決定卡 {card['id']} 問要不要賣 {fund['symbol']} 補足"})
            continue
        if mode == "wait":
            skipped.append({"ticker": tk, "state": "ready", "why": f"現金不夠買滿，補足卡 {fund_id} 還沒按，今天不掛"})
            continue
        if mode == "skip":
            skipped.append({"ticker": tk, "state": "ready", "why": (f"補足卡 {fund_id} 選了不買（7 天內不重問）；卡片還是 answered 的話跑 decision_ledger.py done --id {fund_id} --note 不買" if ans == "skip" and fund_id
                                                                    else f"可動用現金 ${max(head, 0):,.0f} 不夠掛起手倉")})
            continue
        cost = round(qty * px, 2)
        shrink_note = f"現金只夠 {qty}/{want} 股，照現金縮單；" if mode == "shrink" else ""
        head -= min(cost, max(head, 0))
        slots -= 1
        ls_slots -= 1 if is_ls(tk) else 0
        br, watch = ("回檔" if row["branch"] == "low" else "走強"), row.get("kind") == "watch"
        rule = "R35" if watch else "R20"
        head_txt = (f"觀察警報 {row.get('alert_id')}（{'≤' if row['branch'] == 'low' else '≥'} {row['exit']}）到價：即時價 {row['close']}" if watch
                    else f"撿回{br}分支：即時價 {row['close']} vs 出場價 {row['exit']}（{row['vs_exit_pct']:+.1f}%）")
        how = ""
        if cd:
            how = f"卡片 {cd['id']} 已按「買」，限價取即時價 {row['close']} 與卡片價 {cap} 較低者 = {px}；"
        how += shrink_note
        if mode == "fund":
            how += f"補足卡 {fund_id} 已按「賣 {fund['symbol']} 補足」；"
        after = [f"trade_ledger.py register-order --id <單號> --rule {rule}",
                 f"reentry_gate.py mark-bought {tk} --order-id <單號> --qty {qty} --limit {px} --state <get_orders 回的 state>"]
        if cd:
            after.append(f"decision_ledger.py done --id {cd['id']} --note \"掛 {qty} 股 @{px}（單號 <單號>）\"")
        if fund_id and ans in ("fund", "small"):
            after.append(f"decision_ledger.py done --id {fund_id} --note \"掛 {qty} 股 @{px}（單號 <單號>）\"")
        orders.append({
            "symbol": tk, "action": "BUY", "qty": qty, "order": {"type": "limit", "limit": px, "duration": "gt90"},
            "cost": cost, "rule": rule, "source": "card" if cd else "auto", "card_id": cd["id"] if cd else None,
            "basis": how + head_txt + f"；30 日修正 {row['rev_up']}↑:{row['rev_down']}↓（{row['rev_n']} 位）；"
                     f"12 個月預期報酬 {row['ev_pct']:+.1f}% ≥ 門檻 {row['required_ev_pct']:.0f}%（EV {row['ev_price']}，{row['ev_forecast_date']} 算）"
                     + (f"；扣歷史偏差後 {row['ev_cal_pct']:+.1f}%" if row.get("ev_cal_pct") is not None else ""),
            "thesis_ref": row.get("ev_id"),
            "after": after,
            **({"fund": {**fund, "card_id": fund_id,
                         "steps": f"先賣 {fund['shares']} 股 {fund['symbol']}（day 限價單，價格用即時買價），get_orders 確認成交後才掛這張買單；"
                                  "沒成交就不買（不開槓桿），補足卡保留、明天再判"}} if mode == "fund" else {}),
        })
    skipped += [{"ticker": o["ticker"], "state": "orphan-card", "why": f"卡片 {o['id']}（{o['status']}）：{o['why']}"} for o in orphan_cards]
    print(json.dumps({"asof": today.isoformat(), "orders": orders, "skipped": skipped, "no_price": watch,
                      "cash_headroom_after": round(head, 2),
                      "verify": "下單後先用 get_orders 查該單 state。ORDER-REJECTED／已取消 = 下單失敗：抄 reject_msg、標「⚠️ 自動下單失敗」、"
                                "不跑 after。卡片單失敗時卡片保留 answered，明天用新的即時價再判，不另開決定卡。"},
                     ensure_ascii=False, indent=2))
    return 0


def cmd_watch(_a) -> int:
    """早上要報即時價的代號（逗號分隔）：EV 已備妥、還沒在倉也沒被撤的候選。"""
    d = jload(OUT, {}) or {}
    print(",".join(r["ticker"] for r in d.get("rows", []) if r.get("ev_ready") and r["state"] not in ("held", "retired", "auto-pending", "auto-stale", "special", "snoozed")))
    return 0


def cmd_mark_bought(a) -> int:
    if any(b in a.state.upper() for b in BAD_ORDER_STATES):
        print(json.dumps({"action": "refused", "ticker": a.ticker.upper(), "order_id": a.order_id, "state": a.state,
                          "why": "這張單沒掛上（被退或已撤）→ 不登記。照下單失敗處理，明天用新的即時價再判"}, ensure_ascii=False))
        return 2
    state = jload(STATE, {"tickers": {}})
    st = tstate(state, a.ticker.upper())
    st["auto_order"] = {"date": today_et().isoformat(), "order_id": a.order_id, "qty": a.qty, "limit": a.limit}
    jsave(STATE, state)
    print(json.dumps({"action": "marked", "ticker": a.ticker.upper(), "auto_order": st["auto_order"]}, ensure_ascii=False))
    return 0


def cmd_clear_order(a) -> int:
    state = jload(STATE, {"tickers": {}})
    st = tstate(state, a.ticker.upper())
    old = st.pop("auto_order", None)
    jsave(STATE, state)
    print(json.dumps({"action": "cleared", "ticker": a.ticker.upper(), "was": old}, ensure_ascii=False))
    return 0


def cmd_apply(a) -> int:
    state = jload(STATE, {"tickers": {}})
    today = today_et()
    cands = candidates(today)
    with_card_cands(cands, state)
    res = apply_answers(state, cands, today, a.dry_run)
    if not a.dry_run:
        jsave(STATE, state)
    print(json.dumps({"applied": res}, ensure_ascii=False, indent=2))
    return 0


def cmd_status(_a) -> int:
    d = jload(OUT, None)
    if not d:
        print("尚無 scan 結果")
        return 1
    print(f"撿回閘門 {d['asof']}（{d['generated_at']}）")
    for r in d["rows"]:
        ev = f"｜EV {r['ev_pct']:+.1f}%／門檻 {r['required_ev_pct']:.0f}%" if r.get("ev_pct") is not None else ""
        auto = f"｜{r['auto']}" if r.get("auto") else ""
        ref = f"觀察線 {r['exit']}" if r.get("kind") == "watch" else f"出場 {r['exit']}"
        print(f"  {r['ticker']:5s} {r['state']:13s} 收 {r.get('close')}｜{ref}{ev}｜{r['why']}{auto}")
    if d.get("queue"):
        print("待跑 EV：" + "、".join(d["queue"]))
    for o in d.get("orphan_cards") or []:
        print(f"  ⚠️ {o['ticker']:5s} 卡片 {o['id']}（{o['status']}）{o['why']}")
    for x in d.get("applied") or []:
        if "作廢" in str(x.get("result")):
            print(f"  卡片 {x['id']}：{x['result']}")
    return 0


def cmd_queue(_a) -> int:
    for t in (jload(OUT, {}) or {}).get("queue", []):
        print(t)
    return 0


def cmd_mark_run(a) -> int:
    state = jload(STATE, {"tickers": {}})
    st = tstate(state, a.ticker.upper())
    st.update(last_ev_run=today_et().isoformat(), last_ev_result=a.result)
    jsave(STATE, state)
    return 0


def cmd_has_ev(a) -> int:
    """runner 用：預測帳有沒有這檔在指定日期登的 365 日 EV。有 → exit 0。"""
    try:
        for ln in EV_LEDGER.read_text(encoding="utf-8").splitlines():
            e = json.loads(ln)
            if (e.get("ticker") == a.ticker.upper() and (e.get("horizon_days") or 0) >= EV_MIN_HORIZON
                    and e.get("forecast_date") == a.day and e.get("status") == "pending"):
                return 0
    except Exception:  # noqa: BLE001
        pass
    return 1


def selftest(_a) -> int:
    t = date(2026, 11, 12)
    ev = {"id": "X:e", "forecast_date": "2026-11-12", "ev_price": 185.13, "p_bull": 27, "p_base": 31, "p_bear": 42,
          "fv_bull": 315, "fv_base": 197.5, "fv_bear": 92.5}
    cal = {"n": 7, "bull": 0.725, "bear": 1.557}
    cp = calibrated_ev_price(ev, cal)
    assert abs(cp - 151.84) < 0.05, cp  # 27×0.725／42×1.557 重配後；11/12 人工四捨五入機率算的是 $152.75
    assert exit_price_of({"ev_snapshot": "出場價 537.41；flag X"}) == 537.41
    assert exit_price_of({"thesis": "2026-09-30 出場 @322.50（用戶…"}) == 322.5
    pos = {"positions": [{"symbol": "NVDA"}], "n_positions": 14, "max_positions": 18, "total_account_value": 227211.09,
           "cash": 13521.27, "pending_buy_notional": 0, "sector_gate": {"SMH": {"extended": False}}}
    base = {"exit": 100.0, "thesis_id": "X:reentry-dual-branch", "source": "thesis"}
    r = classify("X", base, 100.0, pos=pos, st={}, today=t, network=False, cal=cal, live_decision=None)
    assert r["state"] == "no-trigger", r
    r = classify("NVDA", base, 80.0, pos=pos, st={}, today=t, network=False, cal=cal, live_decision=None)
    assert r["state"] == "held", r
    r = classify("X", base, 80.0, pos=pos, st={"retired": "2026-11-01"}, today=t, network=False, cal=cal, live_decision=None)
    assert r["state"] == "retired", r
    r = classify("X", base, 80.0, pos=pos, st={"snooze_until": "2026-12-02"}, today=t, network=False, cal=cal, live_decision=None)
    assert r["state"] == "snoozed", r
    # AMD 2026-11 案：出場 413.27、EV 價 629.6、門檻 25% → 可買區間 454.60–503.68
    E = {"next_earnings": "2027-02-02"}
    amd = {"exit": 413.27, "thesis_id": "AMD:reentry-dual-branch", "source": "thesis"}
    inp = {"rev": {"up": 8, "down": 0, "n": 44, "have": True, "priced_in_pct": -65.9}, "req": ("SMH", 25.0),
           "ev": {"id": "AMD:e", "forecast_date": "2026-11-06", "ev_price": 629.6, "_stale": None}}
    for px, want in ((449.04, "no-trigger"), (477.24, "ready"), (508.58, "ev-fail"), (360.0, "ready")):
        r = classify("AMD", amd, px, pos=pos, st=E, today=t, cal=None, live_decision=None, inputs=inp)
        assert r["state"] == want, (px, r["state"], r["why"])
    crash = {**inp, "ev": {**inp["ev"], "spot": 449.04}}          # 預測當時 449，現在 360（−20%）→ 舊 EV 不准拿來接刀
    r = classify("AMD", amd, 360.0, pos=pos, st=E, today=t, cal=None, live_decision=None, inputs=crash)
    assert r["state"] == "needs-ev" and "要重算" in r["why"], r
    r = classify("AMD", amd, 477.24, pos=pos, st=E, today=t, cal=None, live_decision=None, inputs=crash)
    assert r["state"] == "ready", r
    r = classify("AMD", amd, 477.24, pos=pos, st=E, today=t, cal=None, live_decision=None, inputs={**inp, "ev": None})
    assert r["state"] == "needs-ev" and not r["ev_ready"], r
    r = classify("AMD", amd, 477.24, pos=pos, st=E, today=t, cal=None, live_decision=None,
                 inputs={**inp, "rev": {"up": 1, "down": 3, "n": 44, "have": True}})
    assert r["state"] == "revision-fail", r
    r = classify("AMD", amd, 477.24, pos=pos, st={**E, "special": {"first_filed": "2026-11-02", "form": "425", "n": 4}}, today=t, cal=None,
                 live_decision=None, inputs=inp)
    assert r["state"] == "special", r
    r = classify("AMD", amd, 477.24, pos=pos, st={**E, "auto_order": {"date": "2026-11-10", "order_id": "X", "qty": 6, "limit": 477.24}},
                 today=t, cal=None, live_decision=None, inputs=inp)
    assert r["state"] == "auto-pending", r
    r = classify("AMD", amd, 477.24, pos=pos, st={"next_earnings": "2026-11-13"}, today=t, cal=None, live_decision=None, inputs=inp)
    assert r["state"] == "blocked", r
    # 2026-12-17：公布後 48 小時內、查不到財報日 → 都擋
    for st_, want in (({"last_earnings": "2026-11-10", "next_earnings": "2027-02-02"}, "±48"), ({}, "查不到"), ({"next_earnings": "2026-11-01"}, "查不到")):
        r = classify("AMD", amd, 477.24, pos=pos, st=st_, today=t, cal=None, live_decision=None, inputs=inp)
        assert r["state"] == "blocked" and want in r["why"], r
    s = starter({"close": 139.81, "priced_in_pct": -61.6}, pos)
    assert s["shares"] == 21 and s["cash_short"] == 0, s  # $3,000 上限 → 21 股，現金夠
    s = starter({"close": 139.81, "priced_in_pct": -61.6}, {**pos, "cash": 9000})
    assert s["cash_short"] > 0, s
    # CRDO 2026-11-13 退單案：卡片價 139.81、即時價 127.91 → 限價取低者；即時價高於卡片價 → 守卡片價
    assert order_limit(127.91, 139.81) == 127.91 and order_limit(150.0, 139.81) == 139.81 and order_limit(127.914) == 127.91
    assert card_terms({"answer": {"label": "買起手倉 21 股 @139.81"}}) == (21, 139.81)
    assert card_terms({"answer": {"label": "等 12/02（財報後）再看"}}) is None and card_terms(None) is None
    # 觀察警報（FSLY 2026-11-13）：單邊觸發；跌破觀察線 + 修正過 + EV 過門檻 → ready；沒到線 → no-trigger；另一邊不會誤觸發
    w = {"exit": 13.96, "level": 13.96, "dir": "below", "source": "watch", "alert_id": "FSLY-ev-recheck", "note": "→ 動作：不下單"}
    winp = {"rev": {"up": 11, "down": 0, "n": 12, "have": True, "priced_in_pct": 46.5}, "req": ("VOO", 19.0),
            "ev": {"id": "FSLY:e", "forecast_date": "2026-11-13", "ev_price": 16.61, "spot": 16.14, "_stale": None}}
    for px, want in ((16.14, "no-trigger"), (30.0, "no-trigger"), (13.9, "ready"), (13.0, "needs-ev")):
        r = classify("FSLY", w, px, pos=pos, st=E, today=t, cal=None, live_decision=None, inputs=winp)
        assert r["state"] == want and r["kind"] == "watch", (px, r["state"], r["why"])
    up = {"exit": 1900.0, "level": 1900.0, "dir": "above", "source": "watch", "alert_id": "ASML-L1-strength"}
    uinp = {"rev": {"up": 28, "down": 0, "n": 30, "have": True}, "req": ("SMH", 25.0),
            "ev": {"id": "ASML:e", "forecast_date": "2026-11-10", "ev_price": 2500.0, "_stale": None}}
    for px, want in ((1850.0, "no-trigger"), (1905.0, "ready"), (2100.0, "ev-fail")):
        r = classify("ASML", up, px, pos=pos, st=E, today=t, cal=None, live_decision=None, inputs=uinp)
        assert r["state"] == want and r["branch"] == (None if want == "no-trigger" else "high"), (px, r["state"], r["why"])
    c = card(classify("FSLY", w, 13.9, pos=pos, st=E, today=t, cal=None, live_decision=None, inputs=winp), pos, None, t)
    assert c["id"].startswith("entry-FSLY-") and "開起手倉" in c["question"] and "觀察線" in c["detail"], c
    # 現金不夠買滿（2026-12-21）：縮不到一半照縮、縮超過一半送卡、按了才賣停泊 ETF
    assert cash_fit(6, 310, 5000, None) == ("full", 6)
    assert cash_fit(6, 310, 1150, None) == ("shrink", 3)            # 剛好一半：照縮
    assert cash_fit(7, 310, 1150, None) == ("ask", 3)               # 3/7 縮超過一半：送卡
    assert cash_fit(6, 310, 400, None) == ("ask", 1)                # 連最低金額都不到：送卡
    assert cash_fit(7, 310, 1150, "open") == ("wait", 0)
    assert cash_fit(7, 310, 1150, "fund") == ("fund", 7)
    assert cash_fit(7, 310, 1150, "small") == ("shrink", 3)
    assert cash_fit(7, 310, 200, "small") == ("skip", 0)
    assert cash_fit(7, 310, 1150, "skip") == ("skip", 0)
    assert cash_fit(7, 310, 9000, "skip") == ("full", 7)            # 現金夠了就不看舊卡
    _pos = {"positions": [{"symbol": "VOO", "last": 670.0, "qty": 86}, {"symbol": "QQQ", "last": 676.0, "qty": 31}, {"symbol": "FN", "last": 375.0, "qty": 3}]}
    _r = {"benchmark_parking": ["VOO", "QQQ"]}
    assert parking_source(_pos, _r, 1020.0) == {"symbol": "VOO", "shares": 2, "est_usd": 1340.0, "last": 670.0}
    assert parking_source({"positions": []}, _r, 1020.0) is None
    assert parking_source(_pos, _r, 670.0 * 87) is None             # 停泊不夠賣
    _c = fund_card("FN", 7, 3, 310.0, 1150.0, parking_source(_pos, _r, 1020.0), date(2026, 12, 21))
    assert _c["id"] == "fund-fn-20261221" and len(_c["options"]) == 3 and "賣 VOO 補足" in _c["options"][0]
    assert len(fund_card("FN", 6, 1, 310.0, 400.0, parking_source(_pos, _r, 1460.0), date(2026, 12, 21))["options"]) == 2
    # 2026-12-28 SITM／FLEX／FORM 案：按了「買」的卡片，名字掉出名單後要留在候選；7 天掛不出去作廢
    import tempfile  # noqa: PLC0415
    global DECISIONS  # noqa: PLW0603
    _keep = DECISIONS
    with tempfile.TemporaryDirectory() as _td:
        DECISIONS = Path(_td) / "decisions.json"
        _d = lambda i, tk, st, at=None: {"id": i, "ticker": tk, "status": st, "history": [],  # noqa: E731
                                         **({"answer": {"key": "buy", "label": "買起手倉 2 股 @10.00", "at": at}} if at else {})}
        jsave(DECISIONS, {"decisions": [_d("entry-FORM-20261210", "FORM", "answered", "2026-12-10T12:00:00-05:00"),
                                        _d("entry-SITM-20261204", "SITM", "answered", "2026-12-04T12:00:00-05:00"),
                                        _d("entry-FLEX-20261210", "FLEX", "done", "2026-12-10T12:00:00-05:00"),
                                        _d("other-XYZ", "XYZ", "open")]})
        _wc = {"exit": 10.0, "level": 10.0, "dir": "below", "source": "watch", "alert_id": "FORM-ls-watch", "thesis_id": None}
        _st = {"tickers": {"FORM": {"card_cand": {**_wc, "card_id": "entry-FORM-20261210"}},
                           "FLEX": {"card_cand": {**_wc, "card_id": "entry-FLEX-20261210"}}}}
        _cands = {}
        _lost = with_card_cands(_cands, _st)
        assert set(_cands) == {"FORM"} and _cands["FORM"]["orphan"] and _cands["FORM"]["alert_id"] == "FORM-ls-watch", _cands
        assert [x["ticker"] for x in _lost] == ["SITM"], _lost          # 沒存條件的列出來；已結案的 FLEX、別的卡不管
        _have = {"FORM": {"exit": 1.0}}
        assert with_card_cands(_have, _st) == _lost and _have["FORM"] == {"exit": 1.0}      # 還在名單裡的不覆寫
        _ap = apply_answers(_st, _cands, date(2026, 12, 15), dry=True)   # 第 5 天：留給簡報掛單
        assert not any("作廢" in str(x.get("result")) for x in _ap if x["id"] == "entry-FORM-20261210"), _ap
        assert any(x["id"] == "entry-SITM-20261204" and "作廢" in x["result"] for x in _ap), _ap     # 第 11 天
        _ap = apply_answers(_st, _cands, date(2026, 12, 18), dry=True)   # 第 8 天
        assert any(x["id"] == "entry-FORM-20261210" and "作廢" in x["result"] for x in _ap), _ap
        _st["tickers"]["FORM"]["auto_order"] = {"date": "2026-12-12"}    # 已掛出去的不作廢
        _ap = apply_answers(_st, _cands, date(2026, 12, 28), dry=True)
        assert not any(x["id"] == "entry-FORM-20261210" and "作廢" in str(x.get("result")) for x in _ap), _ap
    DECISIONS = _keep
    print("selftest ok")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="撿回名單機械閘門")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--no-network", action="store_true")
    s.add_argument("--prices", default="")
    s.add_argument("--asof", default=None)
    s.add_argument("--json", action="store_true")
    ap = sub.add_parser("apply")
    ap.add_argument("--dry-run", action="store_true")
    sub.add_parser("status")
    sub.add_parser("queue")
    m = sub.add_parser("mark-run")
    m.add_argument("ticker")
    m.add_argument("result", choices=["ok", "fail"])
    h = sub.add_parser("has-ev")
    h.add_argument("ticker")
    h.add_argument("day")
    lv = sub.add_parser("live")
    lv.add_argument("--prices", required=True, help="即時價，例 AMD=477.2,LRCX=171.5")
    lv.add_argument("--asof", default=None)
    lv.add_argument("--dry-run", action="store_true", help="不開補足決定卡")
    lv.add_argument("--cash", type=float, default=None, help="用券商此刻的現金覆寫快照（fund_exec.py 用）")
    lv.add_argument("--pending-buy", type=float, default=None, help="用券商此刻的在掛買單金額覆寫快照（fund_exec.py 用）")
    lv.add_argument("--inflight-ok", action="store_true", help="不看 fund-exec-inflight 標記（只有 fund_exec.py 自己用）")
    sub.add_parser("watch")
    mb = sub.add_parser("mark-bought")
    mb.add_argument("ticker")
    mb.add_argument("--order-id", required=True)
    mb.add_argument("--qty", type=float, required=True)
    mb.add_argument("--limit", type=float, required=True)
    mb.add_argument("--state", required=True, help="get_orders 回的該單狀態，例 ORDER-SUBMITTED；REJECTED／CANCELLED 會被拒絕登記")
    co = sub.add_parser("clear-order")
    co.add_argument("ticker")
    sub.add_parser("selftest")
    a = p.parse_args()
    return {"scan": scan, "live": cmd_live, "watch": cmd_watch, "mark-bought": cmd_mark_bought, "clear-order": cmd_clear_order, "has-ev": cmd_has_ev, "apply": cmd_apply, "status": cmd_status, "queue": cmd_queue, "mark-run": cmd_mark_run,
            "selftest": selftest}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
