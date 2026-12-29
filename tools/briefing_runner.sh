#!/usr/bin/env bash
# briefing_runner.sh — launchd entry point for daily briefing push.
#
# Called by com.fadacai.briefing.plist at 17:00 system-local (CET/CEST) on
# weekdays — one attempt per day, no backup windows.
# Checks NYSE calendar, adds --codex on Fridays, then invokes Claude CLI.

set -euo pipefail

# Report/log/trading-day timestamps stay on US market time (ET).
# NOTE: TZ lives here, NOT in the plist's EnvironmentVariables — keeping it out
# of the plist means launchd's StartCalendarInterval is evaluated in the system
# local timezone (CET/CEST), so the job fires at the wall-clock time we set.
: "${TZ:=America/New_York}"
export TZ

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"
LOG_DIR="$REPO_ROOT/briefing-out"

mkdir -p "$LOG_DIR"

# ── Load .env ──────────────────────────────────────────────────────────────
ENV_FILE="$REPO_ROOT/.env"
if [[ -f "$ENV_FILE" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
fi

# ── 美東時間為準（2026-09-30 用戶：「人在台灣都變成盤前寄送，時間要以美國時間為準」）──
# 1) 整支 runner 與所有子程序（python date.today、claude session 的「今天」、send-log、journal 檔名）一律用 ET。
# 2) launchd 改每 5 分鐘叫一次（StartInterval 300），這裡自己判斷時窗：
#    主窗 A = ET 11:00–14:59（開盤 90 分鐘後，盤中）；備援窗 B = ET 15:00–15:45（A 失敗才會走到）。
#    每窗每日只試一次（marker），已推送成功則兩窗都跳過（下方 send-log 檢查）。
#    手動補發：BRIEFING_FORCE=1 bash tools/briefing_runner.sh
export TZ=America/New_York
if [[ "${BRIEFING_FORCE:-0}" != "1" ]]; then
  ET_HM=$(date +%H%M); ET_DATE=$(date +%F)
  if   (( 10#$ET_HM >= 1100 && 10#$ET_HM <= 1459 )); then SLOT=A
  elif (( 10#$ET_HM >= 1500 && 10#$ET_HM <= 1545 )); then SLOT=B
  else exit 0; fi
  SLOT_MARK="$LOG_DIR/cache/briefing-slot-${SLOT}-${ET_DATE}"
  [[ -f "$SLOT_MARK" ]] && exit 0
  mkdir -p "$LOG_DIR/cache" && touch "$SLOT_MARK"
fi

# 每個預載步驟硬逾時（2026-10-06）：10/5 `uv run fetch_macro` 在 11:02 ET 卡死，整支 runner 掛住 → launchd 單實例
# 不再叫起新的 → 15:00 備援窗也沒跑 → 當天零簡報零 Telegram。任何一步最多 STEP_TIMEOUT 秒，逾時視同該步失敗（非致命）。
STEP_TIMEOUT="${STEP_TIMEOUT:-300}"
step() { perl -e 'alarm shift; exec @ARGV' "$STEP_TIMEOUT" "$@"; }   # macOS 無 timeout(1)，perl alarm 可攜
RETRY_MAX="${RETRY_MAX:-5}"
FRIDAY_CODEX="${FRIDAY_CODEX:-true}"
SKIP_NON_TRADING="${SKIP_NON_TRADING_DAYS:-true}"
# telegram tier 規定模型 = Sonnet（CLAUDE.md 模型分工）。2026-08-04/05 連兩日
# 5 次 headless run 全被 API mid-stream 斷流殺掉，每次跑 55-72 分鐘 —— 未指定
# 模型時繼承大模型，run 時間拉長 = 長 stream 曝險最大化。Sonnet 縮短單次時間
# 兼回歸文件規範；可用 BRIEFING_MODEL 覆寫。
BRIEFING_MODEL_ENV="${BRIEFING_MODEL:-}"     # 使用者顯式指定 → 不動態升級
BRIEFING_MODEL="${BRIEFING_MODEL:-sonnet}"

# 備援窗 B（ET 15:00）或手動重跑時：若今天已成功推送則直接退出，
# 避免第二窗重燒一次 claude session（send_briefing.py 本身也有 dedup，這裡提前擋在 claude 之前）。
if SEND_LOG="$SCRIPT_DIR/../briefing-out/send-log.jsonl" python3 - <<'PY'
import json, datetime, pathlib, sys, os
log = pathlib.Path(os.environ["SEND_LOG"])
today = datetime.date.today().isoformat()
try:
    for line in log.read_text().splitlines():
        r = json.loads(line)
        if r.get("date") == today and not r.get("dry_run") and r.get("telegram") == "ok":
            # 盤前（ET 10:30 前）那份不算，讓 ET 11:00 主窗照跑（2026-09-30）
            try:
                from zoneinfo import ZoneInfo
                t = datetime.datetime.fromisoformat(r.get("sent_at", "")).astimezone(ZoneInfo("America/New_York"))
                if (t.hour, t.minute) < (10, 30):
                    continue
            except Exception:
                pass
            sys.exit(0)
except FileNotFoundError:
    pass
sys.exit(1)
PY
then
  echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] today already sent (send-log) — skip (backup window)"
  exit 0
fi

log() { echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] $*"; }

# ── NYSE calendar check ────────────────────────────────────────────────────
if [[ "$SKIP_NON_TRADING" == "true" ]]; then
  if ! python3 "$SCRIPT_DIR/check_trading_day.py"; then
    log "Non-trading day — exiting without briefing"
    exit 0
  fi
fi

# ── Friday → add --codex ───────────────────────────────────────────────────
DOW=$(python3 -c "from datetime import date; print(date.today().weekday())")  # 4 = Friday
CODEX_FLAG=""
if [[ "$FRIDAY_CODEX" == "true" && "$DOW" == "4" ]]; then
  CODEX_FLAG="--codex"
  log "Friday detected — appending --codex"
fi

# ── Pre-load data caches (non-fatal) ──────────────────────────────────────
log "Refreshing macro cache (FRED)..."
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/fetch_macro.py" \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "macro refresh failed (non-fatal, briefing continues with stale/missing cache)"

log "Refreshing earnings cache (yfinance)..."
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/earnings_history.py" \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "earnings refresh failed (non-fatal, briefing continues with stale/missing cache)"

log "Refreshing fundamentals cache (EODHD)..."
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/fetch_fundamentals.py" \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "fundamentals refresh failed (non-fatal, briefing continues with stale/missing cache)"

# R39（2026-12-06 用戶「每天替 L2 抓基本面，但要有機制維護 L2 大小」）：L1／L2 候補不在持倉名單裡，上面那步不會抓到它們，
# 守門程式的汰弱換強比分因此一直是空的。這裡補抓（併進同一份快取），名單由 bench_maintain 的上限約束（最多 L1 3 + L2 12 檔）；
# 抓完馬上跑一次機械維護：淨下修／覆蓋不足連 5 個交易日、與左側名單重複、超過上限 → 自動移出 bench.json。不發訊息。
BENCH_TICKERS=$(python3 "$SCRIPT_DIR/bench_maintain.py" tickers 2>> "$LOG_DIR/launchd.err" || true)
if [[ -n "$BENCH_TICKERS" ]]; then
  log "Refreshing fundamentals for bench pool ($BENCH_TICKERS)..."
  step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/fetch_fundamentals.py" --ticker "$BENCH_TICKERS" \
    >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
    || log "bench fundamentals refresh failed (non-fatal; bench_maintain 當天不計連續天數)"
fi
log "Bench pool maintenance (R39, bench_maintain.py)..."
python3 "$SCRIPT_DIR/bench_maintain.py" run >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "bench_maintain failed (non-fatal)"

log "Refreshing news cache (EODHD raw articles)..."
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/fetch_news.py" \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "news refresh failed (non-fatal, briefing continues without news cache)"

log "Labeling news into event ledger (label_events.py, claude-haiku batch)..."
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/label_events.py" run \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "label_events failed (non-fatal)"
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/label_events.py" score >> "$LOG_DIR/launchd.log" 2>&1 || true

# 2026-10-30 用戶裁決（訊號層凍結、X API 停）：預設跳過；要跑設 X_FETCH_ENABLED=1
if [[ "${X_FETCH_ENABLED:-0}" == "1" ]]; then
  log "Refreshing X source signals (X API v2, pay-per-use, cost-capped)..."
  step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/fetch_twitter.py" \
    >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
    || log "twitter refresh failed (non-fatal, briefing continues without source signals)"
else
  log "X source fetch skipped (disabled 2026-10-30; X_FETCH_ENABLED=1 to run)"
fi

# 追蹤作者的新文章（RSS，免費；2026-11-20 用戶「幫我定期追蹤這個作者」）。只抓標題／連結／代號當閱讀清單，display-only。
log "Fetching tracked-author feeds (fetch_feeds.py, RSS)..."
step python3 "$SCRIPT_DIR/fetch_feeds.py" >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "fetch_feeds failed (non-fatal)"
# 把新存下來的全文各讀成三句中文摘要（claude haiku），並把 Seeking Alpha 的看多／看空評等登進計分帳。週報只讀摘要。
step python3 "$SCRIPT_DIR/fetch_feeds.py" summarize >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "fetch_feeds summarize failed (non-fatal)"

# SA 自訂 screener 成員每週一自動刷新（2026-10-07：VICR 9/19–22 進榜時我們的成員還停在 9/4 手貼版）。需 .env SA_COOKIE，
# 失效時腳本自己印 ⚠️ 並退回舊成員；非致命。產出 briefing-out/cache/sa-screener-delta.json（新進/掉榜）供 briefing Key Alerts 讀。
if [[ "$(date +%u)" == "1" || "${SA_REFRESH_FORCE:-0}" == "1" ]]; then
  log "Refreshing SA screener membership (weekly, SA_COOKIE)..."
  step python3 "$SCRIPT_DIR/fetch_sa_quant.py" --refresh --list strong-buy \
    >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
    || log "SA screener refresh failed (non-fatal)"
fi

log "Refreshing talks-book 13F agenda cache (EDGAR, TTL 7d)..."
python3 "$SCRIPT_DIR/agenda_check.py" >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "agenda_check failed (non-fatal)"

log "Refreshing leading indicators cache (FRED/yfinance/EODHD/TWSE-TPEx)..."
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/fetch_leading.py" \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "leading indicators refresh failed (non-fatal, briefing continues with stale/missing cache)"

# H13（2026-10-08）：小 N（<8 家分析師）名字的上修訊號被門檻擋下 → 自動登影子 cf-smalln-block（display-only，30d 計分）
log "Small-N revision shadow scan (H13, display-only)..."
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/smalln_shadow.py" scan \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "smalln_shadow scan failed (non-fatal)"

# 2026-10-31：SPX 短線回檔影子 cf-spx-dip（quantgt 多頭訊號同等觸發：SPY 收 5 日新低且距 10 日高 ≤ −2%；display-only，30d 絕對報酬計分）
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/spx_dip_shadow.py" scan \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "spx_dip_shadow scan failed (non-fatal)"

# 2026-11-07：VIX 飆升買指數影子 cf-vix-spike（VIX 收盤首次站上 30 / 40，前 20 日未見 → 影子買 SPY+SMH；display-only，主驗收 60/250 日）
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/vix_spike_shadow.py" scan \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "vix_spike_shadow scan failed (non-fatal)"
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/vix_spike_shadow.py" score \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "vix_spike_shadow score failed (non-fatal)"

# 2026-11-10：成交當下的兩個影子（display-only）——cf-volsize-high/low（個股買進的波動倍數，驗「部位按波動倒數」）、
# cf-preearn-sell（財報前 10 個交易日內的個股賣出，驗「財報前停利賣早」）。看最近 7 天成交，去重靠 (日期, 標的, kind)
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/fill_shadow.py" scan \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "fill_shadow scan failed (non-fatal)"
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/fill_shadow.py" score \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "fill_shadow score failed (non-fatal)"

# 2026-11-20：配置政策影子帳（display-only，只記錄不下單）——波動目標 20/25/30%、停泊 VOO 改 SGOV、波動目標保留 R33／R15 的版本，
# 跟實際配置共用同一個個股格報酬，每天補到最後一個收盤已定的日子。放在 guard 之前：此時 position-state 是前一晚收盤後的快照，
# 與成交帳一致。到裁決點（status exit 2）直推 Telegram，一週最多一次；裁決條件寫死在工具 SPEC，
# 2026-11-21 用戶確認後以指紋鎖定——條件被改或紀錄斷更（exit 3）也直推。
log "Policy shadow update (vol-target / parking / R15 variants, display-only)..."
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/policy_shadow.py" update \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "policy_shadow update failed (non-fatal)"
PS_RC=0; PS_STATUS=$(step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/policy_shadow.py" status 2>> "$LOG_DIR/launchd.err") || PS_RC=$?
PS_MARK="$LOG_DIR/cache/policy-shadow-due-$(date +%G-W%V)"
PS_FAULT_MARK="$LOG_DIR/cache/policy-shadow-fault-$(date +%G-W%V)"
if [[ $PS_RC -ne 0 && $PS_RC -ne 2 && ! -f "$PS_FAULT_MARK" ]]; then
  # 這本帳要連續記一年以上：條件被改（exit 3）、紀錄斷更（exit 3）、或 status 自己跑不起來，都不准靜默
  log "Policy shadow fault (status rc=$PS_RC) — pushing to Telegram"
  printf '⚠️ 政策影子帳異常（briefing_runner，機械提醒，rc=%s）\n%s\n→ 動作：開互動 session 說「政策影子帳壞了」；修好後缺的日子會自動補回\n' \
    "$PS_RC" "${PS_STATUS:-（沒有輸出，錯誤在 briefing-out/launchd.err）}" \
    | python3 "$SCRIPT_DIR/tg_send.py" - >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
    && touch "$PS_FAULT_MARK" || log "tg_send failed (non-fatal)"
fi
if [[ $PS_RC -eq 2 && ! -f "$PS_MARK" ]]; then
  log "Policy shadow reached its ruling point — pushing to Telegram"
  printf '⚖️ 政策影子帳到裁決點（briefing_runner，機械提醒）\n%s\n→ 動作：開互動 session 跑 /trade-review，照 tools/policy_shadow.py 的事前條件裁決波動目標、R33、R15；系統不會自己改規則\n' "$PS_STATUS" \
    | python3 "$SCRIPT_DIR/tg_send.py" - >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
    && touch "$PS_MARK" || log "tg_send failed (non-fatal)"
fi

# 成交帳分割口徑每週一稽核（2026-12-27：SPLITS 漏了 7 檔、已存的列沒重算，68 筆舊成交的價格口徑錯了一年多沒人發現）。
# 對照 yfinance 的分割紀錄，只查近 400 天有成交的代號；有缺漏（exit 2）直推 Telegram，一週一次。
if [[ "$(date +%u)" == "1" || "${SPLIT_AUDIT_FORCE:-0}" == "1" ]]; then
  log "Trade ledger split audit (weekly)..."
  SA_RC=0; SA_OUT=$(step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/trade_ledger.py" split-audit --recent-days 400 2>> "$LOG_DIR/launchd.err") || SA_RC=$?
  if [[ $SA_RC -eq 2 ]]; then
    log "Split audit found gaps — pushing to Telegram"
    printf '⚠️ 成交帳分割口徑有缺漏（briefing_runner，機械提醒）\n%s\n→ 動作：開互動 session 說「補分割表」——把 missing_in_SPLITS 那幾行加進 tools/trade_ledger.py 的 SPLITS，再跑 split-audit --fix\n' "$SA_OUT" \
      | python3 "$SCRIPT_DIR/tg_send.py" - >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
      || log "tg_send failed (non-fatal)"
  elif [[ $SA_RC -ne 0 ]]; then
    log "split-audit failed rc=$SA_RC (non-fatal)"
  fi
fi

# R34（2026-10-20）：發現層跨板塊新鮮訊號（display-only，63 日計分）；宇宙每週刷新
# 2026-10-30 ranker F8 驗證後只供 L2 名單、不觸發進場；每筆同日 enrich 30 日 revision 方向 + priced_in_pct（前瞻翻案門的資料層）
log "Discovery scan (R34, display-only)..."
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/discovery_scan.py" scan $([[ "$(date +%u)" == "1" ]] && echo --refresh-universe) \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" || log "discovery_scan failed (non-fatal)"
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/discovery_scan.py" enrich >> "$LOG_DIR/launchd.log" 2>&1 || log "discovery enrich failed (non-fatal)"
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/discovery_scan.py" score >> "$LOG_DIR/launchd.log" 2>&1 || true
# 左側名單（2026-12-03）：獲利預估上修、股價落後——名單重算在收盤後的 reentry_ev_runner.sh（不佔早上簡報時間），這裡只做每日補計分
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/leftside_scan.py" score >> "$LOG_DIR/launchd.log" 2>&1 || true
# 反向折現影子帳（2026-12-21，H19）：每週記一次各檔「現價要求的成長 − 共識延伸」，滿 63 個交易日補對基準超額。display-only，不發訊息
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/rdcf_shadow.py" log >> "$LOG_DIR/launchd.log" 2>&1 || true
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/rdcf_shadow.py" score >> "$LOG_DIR/launchd.log" 2>&1 || true

# Order snapshot must run daily and cannot be backfilled: Firstrade's order_status
# endpoint returns ONLY resting orders, so an order placed and filled between two
# snapshots leaves no trace to attribute the fill to. Prefetching here (rather than
# inside the Claude turn) keeps the cost-sensitive telegram tier cheap and lets a
# broker-session failure degrade gracefully.
log "Snapshotting resting orders (attribution ground truth)..."
python3 "$SCRIPT_DIR/trade_ledger.py" snapshot-orders \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "order snapshot failed (non-fatal; attribution for today's fills may fall back to journal parsing)"

# Optional untracked local hooks (machine-local watchers etc.; kept out of the
# repo by design). Non-fatal: a failing hook never blocks the briefing.
if [[ -x "$SCRIPT_DIR/briefing_local_hooks.sh" ]]; then
  log "Running local hooks..."
  "$SCRIPT_DIR/briefing_local_hooks.sh" \
    >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
    || log "local hooks failed (non-fatal)"
fi

log "Refreshing rotation correlation dashboard (H8, display-only)..."
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/rotation_corr.py" \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "rotation_corr failed (non-fatal)"

log "Position guard (fresh state for auto_exec)..."
python3 "$SCRIPT_DIR/position_guard.py" --sync-alerts \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "position_guard exit≠0 (gaps or failure; briefing re-runs it)"

# T6.5 機械單清單（v1 dry-run）：以前一收盤判定，寫 briefing-out/cache/auto-exec-plan.json；
# briefing T6.5 只准執行此清單，不自行判定機械觸發。--execute 解鎖前不送單。
# 月度格子（2026-10-30 用戶裁決，核心／衛星提案 P4 輕版）：每月第一個交易日一則 Telegram，其餘日子無輸出
log "Monthly grid (first trading day of month → Telegram)..."
step python3 "$SCRIPT_DIR/monthly_grid.py" >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "monthly_grid failed (non-fatal)"

log "auto_exec dry-run (T6.5 mechanical plan)..."
step uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/auto_exec.py" \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "auto_exec failed (non-fatal; briefing falls back to prose T6.5)"

log "Refreshing account metrics (R15 drawdown circuit breaker input)..."
python3 "$SCRIPT_DIR/account_metrics.py" scan \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  && python3 "$SCRIPT_DIR/account_metrics.py" report \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "account metrics refresh failed (non-fatal)"

log "Recording shadow signals (A4 overvaluation flags)..."
python3 "$SCRIPT_DIR/shadow_signals.py" flag \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "shadow signal flagging failed (non-fatal, records only)"

# RULES-LEDGER consistency (skill-vs-luck.md): runs without the model; a failure
# goes straight to Telegram so it cannot be skipped by a lazy /trade-review.
log "Checking RULES-LEDGER consistency (rule_stats ledger-audit --check)..."
if ! RULES_CHECK=$(python3 "$SCRIPT_DIR/rule_stats.py" ledger-audit --check 2>&1); then
  log "RULES-LEDGER check FAILED — pushing to Telegram"
  printf '%s\n' "$RULES_CHECK" >> "$LOG_DIR/launchd.log"
  printf '⚠️ RULES-LEDGER 一致性檢查失敗（briefing_runner）\n%s\n→ 動作：下次 /trade-review 前先修帳本（python3 tools/rule_stats.py ledger-audit --write，再補 regime 標籤 / 狀態欄）\n' "$RULES_CHECK" \
    | python3 "$SCRIPT_DIR/tg_send.py" - >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
    || log "tg_send failed (non-fatal)"
else
  log "RULES-LEDGER consistent"
fi

# Review cadence (trade-review 14d / portfolio-review 30d / SA scan 35d): also runs
# without the model and pushes straight to Telegram. 2026-09-14: the prose-only
# reminder in SKILL.md was skipped by the telegram tier 16 days after the last review.
log "Checking review cadence (review_due.py)..."
if ! REVIEW_DUE=$(python3 "$SCRIPT_DIR/review_due.py" 2>&1); then
  log "Review(s) due — pushing to Telegram"
  printf '%s\n' "$REVIEW_DUE" >> "$LOG_DIR/launchd.log"
  printf '⏰ 檢討週期到期（briefing_runner，機械提醒）\n%s\n' "$REVIEW_DUE" \
    | python3 "$SCRIPT_DIR/tg_send.py" - >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
    || log "tg_send failed (non-fatal)"
else
  log "Review cadence OK"
fi

log "Resolving due source-credit claims (views scored by price; facts listed only)..."
python3 "$SCRIPT_DIR/source_credit.py" resolve-due \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "source credit resolve-due failed (non-fatal)"

# Freeze today's decision inputs AFTER the caches above have refreshed. Like the
# order snapshot, a day not archived cannot be backfilled — and without the original
# data cut, no past call can ever be re-derived without hindsight contamination.
log "Archiving today's decision inputs..."
python3 "$SCRIPT_DIR/archive_cache.py" \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "cache archive failed (non-fatal; today's inputs will not be reproducible)"

# 舊的每日 briefing 每週一收一次（2026-11-06 用戶「報告越來越多…太老的 briefing 清掉」）：
# 超過 60 天的本機檔搬到 briefing-out/archive/YYYY-MM/、報告站的每日報告頁移出（留在 reports repo 的 git 歷史）。
# 交易檢討／組合審查／個股分析不動。保留天數 PRUNE_KEEP_DAYS；手動 python3 tools/prune_reports.py（預設乾跑）。
if [[ "$(date +%u)" == "1" || "${PRUNE_FORCE:-0}" == "1" ]]; then
  log "Pruning old daily briefings (prune_reports.py)..."
  python3 "$SCRIPT_DIR/prune_reports.py" --apply \
    >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
    || log "prune_reports failed (non-fatal)"
fi

# ── Invoke Claude CLI ──────────────────────────────────────────────────────
# Must cd to REPO_ROOT so Claude Code finds .claude/skills/ and project settings
cd "$REPO_ROOT"

# ── 動態選模型（2026-09-14）：平常日 Sonnet 夠（機械判定已在 code）；「有事的日子」升 Opus ──
#    有事 = auto-exec plan 非空 / guard 有缺口 / forced 或逾期旗標。使用者以 BRIEFING_MODEL 顯式指定時不覆寫。
if [[ -z "$BRIEFING_MODEL_ENV" ]]; then
  ESC=""
  python3 - "$LOG_DIR/cache/auto-exec-plan.json" <<'PY' 2>/dev/null && ESC="auto-exec plan 非空"
import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if d.get("plan") else 1)
PY
  python3 - "$REPO_ROOT/research/position-state.json" <<'PY' 2>/dev/null && ESC="${ESC:+$ESC; }guard 缺口"
import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if d.get("gaps") else 1)
PY
  python3 "$SCRIPT_DIR/trade_ledger.py" flags 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if (d.get("forced_action_required") or d.get("overdue")) else 1)' 2>/dev/null \
    && ESC="${ESC:+$ESC; }forced/逾期旗標"
  if [[ -n "$ESC" ]]; then
    BRIEFING_MODEL="opus"
    log "Model escalated to opus: $ESC"
  else
    log "Model: sonnet (no escalation triggers)"
  fi
fi

PROMPT="/briefing telegram --send $CODEX_FLAG"
log "Running: claude -p \"$PROMPT\" --model $BRIEFING_MODEL (cwd: $REPO_ROOT)"


attempt=0
success=false
while [[ $attempt -lt $RETRY_MAX ]]; do
  attempt=$((attempt + 1))
  log "Attempt $attempt/$RETRY_MAX"

  # Wrap in a hard timeout (default 900s) so a hung headless claude -p
  # can't block for hours — alarm kills it and the retry loop takes over.
  # macOS has no `timeout`; perl's alarm is built-in and portable.
  CLAUDE_TIMEOUT="${CLAUDE_TIMEOUT:-1800}"  # 2026-09-23 900→1800：briefing 改 effort high；9/21 opus 跑 15 分已貼 900 上限
  # --dangerously-skip-permissions: this is an unattended trusted run on the
  # user's own repo; without it, any Claude Code tool-permission prompt has no
  # way to be answered headless and the job hangs until the alarm timeout.
  # (NOTE: this does NOT bypass macOS TCC file-access dialogs — those need
  #  Full Disk Access granted to /bin/bash. See docs/briefing-auto-send.md.)
  LOG_LINES_BEFORE=$(wc -l < "$LOG_DIR/launchd.log")
  ERR_LINES_BEFORE=$(wc -l < "$LOG_DIR/launchd.err" 2>/dev/null || echo 0)
  if perl -e 'alarm shift; exec @ARGV' "$CLAUDE_TIMEOUT" claude -p "$PROMPT" --model "$BRIEFING_MODEL" --dangerously-skip-permissions >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err"; then
    log "Claude briefing completed successfully"
    success=true
    break
  else
    EXIT_CODE=$?
    if [[ $EXIT_CODE -eq 142 ]]; then
      log "Claude TIMED OUT after ${CLAUDE_TIMEOUT}s (alarm) — treating as failure"
    fi
    log "Claude exited with code $EXIT_CODE"
    # 登入失敗不會自己好，重試無意義 → 立刻推一則警告後退出（2026-09-28 OAuth 過期、
    # 靜默全滅一天案；用戶 2026-09-29 指定：只有這類錯誤破例推 Telegram，一般斷線照舊只記 log）
    if { tail -n +"$((LOG_LINES_BEFORE + 1))" "$LOG_DIR/launchd.log"; \
         tail -n +"$((ERR_LINES_BEFORE + 1))" "$LOG_DIR/launchd.err" 2>/dev/null; } \
       | grep -qiE "Failed to authenticate|OAuth session expired|OAuth token has expired|Invalid API key|authentication_error"; then
      log "Claude auth failure detected — no retry, pushing Telegram warning"
      printf '%s\n' "⚠️ 今日 briefing 未產出：Claude CLI 登入失敗（$(TZ=America/New_York date +%F)）" \
        "→ 動作：終端機跑 claude setup-token，把新 token 以 CLAUDE_CODE_OAUTH_TOKEN= 寫進 fadacai-portfolio/.env，再回 session 手動 /briefing telegram --send 補發。" \
        "詳見 briefing-out/launchd.log" \
        | python3 "$SCRIPT_DIR/tg_send.py" - >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
        || log "tg_send failed (auth warning)"
      exit 1
    fi
    if [[ $attempt -lt $RETRY_MAX ]]; then
      # 60s/120s/180s/240s 遞增 backoff — API 斷流常是短窗不穩，攤開重試時點
      log "Retrying in $((attempt * 60))s…"
      sleep $((attempt * 60))
    fi
  fi
done

if [[ "$success" != "true" ]]; then
  # 失敗只記 log，不推 Telegram 錯誤訊息（用戶偏好：Telegram 只收正式 briefing；登入失敗例外，見上）
  log "All $RETRY_MAX attempts failed — see briefing-out/launchd.err (no Telegram error notify by design)"
  exit 1
fi

# ── Post-run mechanical checks（2026-09-14：散文規則被跳過的漏口改由 code 補）──
TODAY="$(TZ=America/New_York date +%F)"   # briefing 檔名以美東交易日為準
OUT_DIR="$LOG_DIR"
# auto_exec 乾跑對照：plan vs 實際單，有差異直推 Telegram（missed = 模型漏做；unplanned = 模型自判機械觸發）
log "Post-run: auto_exec audit (plan vs actual)..."
python3 "$SCRIPT_DIR/trade_ledger.py" snapshot-orders >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" || true
python3 "$SCRIPT_DIR/trade_ledger.py" ingest --range today >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" || true
# journal 缺檔 → 建骨架（歸因/旗標稽核的資料層不能斷天）；已存在 → 用最新成交帳重寫成交段（2026-12-29）
log "Post-run: journal stub if missing / refresh fills..."
python3 "$SCRIPT_DIR/journal_stub.py" "$TODAY" --refresh >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "journal_stub failed (non-fatal)"
# 你自己下的個股買單（不是系統掛的）對 R40／旗標／買方鎖／緩衝；每張單只講一次（2026-12-29）
perl -e 'alarm shift; exec @ARGV' 120 uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/manual_check.py" scan \
  >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" || log "manual_check rc=$?（2 = 有手動單超出規則，已發 Telegram）"
if ! AUDIT=$(python3 "$SCRIPT_DIR/auto_exec.py" --audit 2>&1); then
  printf '%s\n' "$AUDIT" >> "$LOG_DIR/launchd.log"
  printf '🧾 auto_exec 乾跑對照有差異（briefing_runner）\n%s\n→ 動作：missed = plan 該下的單今天沒下，請開 session 補；unplanned = 認列桶出現 plan 外賣單，查是不是模型自判觸發\n' "$AUDIT" \
    | python3 "$SCRIPT_DIR/tg_send.py" - >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
    || log "tg_send failed (non-fatal)"
else
  printf '%s\n' "$AUDIT" >> "$LOG_DIR/launchd.log"
fi
# T5.5 跨日一致性：今日 telegram vs 昨日；有反轉直推 Telegram（不經模型）
if [[ -f "$OUT_DIR/$TODAY-telegram.txt" ]]; then
  log "Post-run: cross-day consistency check..."
  if ! XDAY=$(python3 "$SCRIPT_DIR/crossday_check.py" "$OUT_DIR/$TODAY-telegram.txt" 2>&1); then
    printf '%s\n' "$XDAY" >> "$LOG_DIR/launchd.log"
    printf '⚠️ T5.5 跨日反轉（briefing_runner 機械檢查）\n%s\n→ 動作：這些 ticker 今日若被 T6.5 自動執行，明早 briefing 需在 Key Alerts 寫明新依據；無新依據則視為違規進 /trade-review\n' "$XDAY" \
      | python3 "$SCRIPT_DIR/tg_send.py" - >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
      || log "tg_send failed (non-fatal)"
  else
    log "Cross-day consistency OK"
  fi
fi
# 旗標決定按鈕（2026-11-04 用戶「在手機上快速決定 defer 與否」）：到期（≤ 下一個交易日）且未裁決的旗標各送一則 Telegram，
# 附「執行（不 defer）／defer 一次」兩顆按鈕；回答由 launchd com.fadacai.tg-decisions 每 60 秒 poll 收回寫進旗標檔（不經模型）
log "Post-run: flag decision buttons (tg_flag_decisions.py ask)..."
python3 "$SCRIPT_DIR/tg_flag_decisions.py" ask >> "$LOG_DIR/launchd.log" 2>> "$LOG_DIR/launchd.err" \
  || log "tg_flag_decisions ask failed (non-fatal)"
