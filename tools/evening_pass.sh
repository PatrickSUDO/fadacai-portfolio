#!/bin/bash
# evening_pass.sh <preclose|close> — 機械執行 pass（2026-09-15，MYRG 手動案）
#
# 為什麼：原本 auto_exec 早上 11:00 ET 才由 briefing 執行前一收盤的判定，中間隔一夜 + 開盤 90 分鐘；
# 防守線警報又在盤中每天一發。MYRG $274 線 8/27–9/15 來回觸價、用戶收一堆通知、最後自己手動賣。
#
#   （時間以 16:00 收盤為例；半天交易日跟著 13:00 收盤提前，見 exec_gates.pass_window）
#   preclose（15:40–15:58 ET）：即時價當準收盤、線多破 0.5% 才算 → day 限價貼盤，收盤前成交，沒成交自動失效
#   close   （16:15–19:00 ET）：真正收盤重算 → 補網：15:45 沒抓到/沒成交的掛 gt90 隔日生效；ingest 今日成交讓 R23 峰值重置
# 兩支都：guard --sync-alerts → auto_exec --execute（AUTO_EXEC_LIVE=1）→ 有動作才發一則 Telegram。
# launchd：com.fadacai.auto-exec-preclose / -evening 每 5 分鐘叫一次（StartInterval 300），時窗與「今天跑過沒」由本腳本用 ET 判斷，與本機時區無關。
set -uo pipefail
PASS="${1:-close}"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SCRIPT_DIR="$REPO_ROOT/tools"
LOG_DIR="$REPO_ROOT/briefing-out"
LOG="$LOG_DIR/evening-pass.log"
export PATH="/Users/supatrick/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
export TZ=America/New_York   # 美東日期為準（2026-09-30）
cd "$REPO_ROOT" || exit 1
log() { printf '[%s] [%s] %s\n' "$(date '+%F %T')" "$PASS" "$*" >> "$LOG"; }

# ── 美東時窗閘（2026-09-30）：launchd 用「本機時區」排程，Mac 9/19 改 Asia/Taipei、9/28 重開機後 launchd 才吃到新時區，
#    21:45/22:20 本地變成 09:45/10:20 ET——preclose 拿開盤 15 分鐘的價當「準收盤」，真正的收盤 pass 沒跑。
#    改成 launchd 每 5 分鐘叫一次，本腳本自己用 ET 判斷該不該跑、今天跑過沒有（時區搬家不再壞）。
#    2026-12-17：時窗跟著「當天幾點收盤」走。半天交易日（感恩節隔天、12/24、7/3）13:00 收盤，原本 15:40 才送 day 單、整輪落空。
ET_HM=$(TZ=America/New_York date +%H%M); ET_DATE=$(TZ=America/New_York date +%F)
FORCE_RUN="${EVENING_PASS_FORCE:-0}"
MARK="$LOG_DIR/cache/evening-pass-${PASS}-${ET_DATE}.done"
if [[ "$FORCE_RUN" != "1" ]]; then
  [[ -f "$MARK" ]] && exit 0
  # 先用最寬的範圍擋掉大部分 tick，才去查日曆
  case "$PASS" in
    preclose) (( (10#$ET_HM >= 1240 && 10#$ET_HM <= 1258) || (10#$ET_HM >= 1540 && 10#$ET_HM <= 1558) )) || exit 0 ;;
    close)    (( 10#$ET_HM >= 1315 && 10#$ET_HM <= 1900 )) || exit 0 ;;
    *)        echo "usage: evening_pass.sh <preclose|close>" >&2; exit 1 ;;
  esac
fi
# 「開始 結束 最後重試」；非交易日 → none；空 = 日曆程式壞了，要出聲，不能當成休市安靜跳過
read -r WIN_LO WIN_HI LAST_CALL <<< "$(python3 "$SCRIPT_DIR/exec_gates.py" window "$PASS" 2>> "$LOG")"
if [[ -z "${LAST_CALL:-}" ]]; then
  if [[ "${WIN_LO:-}" == "none" ]]; then
    [[ "$FORCE_RUN" == "1" ]] && log "non-trading day, skip"
  elif [[ ! -f "${MARK%.done}.calendar-broken" ]]; then
    mkdir -p "$LOG_DIR/cache"; touch "${MARK%.done}.calendar-broken"; log "exec_gates.py window 沒有輸出 → 今天這一輪不跑"
    printf '%s\n' "⛔ 自動下單沒跑：算不出今天的收盤時間。沒有送出任何單，收盤線也沒檢查。" "→ 動作：看一下有沒有持股跌破你設的線，再開 session 修。" \
      | python3 "$SCRIPT_DIR/tg_send.py" - >> "$LOG" 2>&1 || log "tg_send failed"
  fi
  exit 0
fi
if [[ "$FORCE_RUN" != "1" ]]; then
  if (( 10#$ET_HM < 10#$WIN_LO || 10#$ET_HM > 10#$WIN_HI )); then exit 0; fi
fi

# ── 用戶跳過閘（2026-11-05，用戶「我不能在手機指導 mac 弄 launchctl」）：Telegram「⏸ 今天不要跑」按鈕
#    （tools/tg_flag_decisions.py 的 ax 按鈕）寫 cache/auto-exec-skip-<美東日期>；檔案在 → 當天收盤前、收盤後兩輪都不跑。
#    不寫 .done marker：用戶在時窗內按「恢復」（檔案被刪）下一個 tick 就照跑。只擋當天，隔天自動恢復。
#    EVENING_PASS_FORCE=1 手動強跑不受此限。
SKIP_FILE="$LOG_DIR/cache/auto-exec-skip-${ET_DATE}"
if [[ -f "$SKIP_FILE" && "$FORCE_RUN" != "1" ]]; then
  SKIP_LOGGED="$LOG_DIR/cache/evening-pass-${PASS}-${ET_DATE}.skipped"
  if [[ ! -f "$SKIP_LOGGED" ]]; then
    log "user skip（Telegram 按鈕，$SKIP_FILE）→ 今天不跑；時窗內按「恢復」可改回"
    touch "$SKIP_LOGGED"
  fi
  exit 0
fi

mkdir -p "$LOG_DIR/cache"
RUNNING="$LOG_DIR/cache/evening-pass-${PASS}-${ET_DATE}.running"     # Telegram 按暫停時用來說「這一輪正在跑」
touch "$RUNNING"; trap 'rm -f "$RUNNING"' EXIT

# 2026-12-17：兩輪都先抓委託簿（原本只有收盤後抓，收盤前用早上的；下午在手機掛的單看不到）。失敗 → auto_exec 會因資料過舊拒絕執行（rc=5）
log "snapshot orders + ingest today's fills（讓 guard 看到今天的成交 → R23 峰值重置）"
python3 "$SCRIPT_DIR/trade_ledger.py" snapshot-orders >> "$LOG" 2>&1 || log "snapshot failed → auto_exec 會拒絕執行"
python3 "$SCRIPT_DIR/trade_ledger.py" ingest --range 1w >> "$LOG" 2>&1 || log "ingest failed (continuing)"
# 防守賣單對帳：券商確認成交才記減碼、才撤收盤線；沒成交的線留著
RECON=$(python3 "$SCRIPT_DIR/auto_exec.py" --reconcile 2>> "$LOG") || log "reconcile failed (continuing)"
[[ -n "$RECON" ]] && log "reconcile: $RECON"

log "guard --sync-alerts"
perl -e 'alarm shift; exec @ARGV' 600 uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/position_guard.py" --sync-alerts --render-plan >> "$LOG" 2>&1 || log "guard exit $?（2 = 有缺口，正常；其他 = 沒跑完，auto_exec 會因持倉資料過舊拒絕執行）"

FLAG=""; [[ "$PASS" == "preclose" ]] && FLAG="--preclose"
# 2026-12-29：journal 成交段用剛 ingest 的成交重寫
python3 "$SCRIPT_DIR/journal_stub.py" "$ET_DATE" --refresh >> "$LOG" 2>&1 || log "journal_stub failed (non-fatal)"

log "auto_exec --execute $FLAG"
LAST=0; (( 10#$(date +%H%M) >= 10#$LAST_CALL )) && LAST=1
AUTO_EXEC_LAST_CALL=$LAST AUTO_EXEC_LIVE=1 uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/auto_exec.py" --execute $FLAG >> "$LOG" 2>&1
RC=$?
log "auto_exec rc=${RC}（5 = 資料不是這一輪的，沒下單；6 = 用戶按暫停）｜ET ${ET_DATE} ${ET_HM}"
# 2026-12-29：你自己在 App 下的個股買單對 R40／旗標／買方鎖／緩衝（擋不了，只能當天講）。放在機械單之後：收盤前那輪不佔下單時間
perl -e 'alarm shift; exec @ARGV' 120 uv run --directory "$SCRIPT_DIR" python3 "$SCRIPT_DIR/manual_check.py" scan >> "$LOG" 2>&1 \
  || log "manual_check rc=$?（2 = 有手動單超出規則，已發 Telegram；其他 = 沒跑完，non-fatal）"
# 2026-10-23（10/22 close pass 案）：資料不可用時不寫 marker，下一個 5 分鐘 tick 重試；過了最後重試時間才放棄並通知。
if [[ "$RC" == "5" && "$LAST" == "0" && "$FORCE_RUN" != "1" ]]; then
  log "資料不可用，未到最後重試（${LAST_CALL}）→ 不寫 marker，下個 tick 重試"
  [[ -n "$RECON" ]] && { printf '%s\n' "$RECON" | python3 "$SCRIPT_DIR/tg_send.py" - >> "$LOG" 2>&1 || log "tg_send failed"; }
  exit 0
fi
[[ "$RC" == "6" ]] || touch "$MARK"     # 暫停不寫 marker：時窗內按「恢復」會再跑

# 2026-12-17：0／4／5／6 以外 = auto_exec 中途當掉，plan 檔可能是上一輪的 → 不能拿來組訊息（會重發「已賣」或靜默）。
# 只通知、不自動重跑：不確定單子送出幾張，重跑有重複下單的風險。
if [[ "$RC" != "0" && "$RC" != "4" && "$RC" != "5" && "$RC" != "6" ]]; then
  log "auto_exec 異常結束 rc=${RC} → 發失敗通知，不讀舊 plan"
  printf '%s\n' "⛔ $([[ "$PASS" == "preclose" ]] && echo 收盤前 || echo 收盤後)機械執行中途當掉（rc=${RC}）" \
    "→ 動作：先到 Firstrade 看今天有沒有新單，再開 session 處理；這一輪不會自動重跑。" \
    | python3 "$SCRIPT_DIR/tg_send.py" - >> "$LOG" 2>&1 || log "tg_send failed"
  RC_CRASHED=1
fi

# Telegram 一則摘要（只在有動作 / 有錯 / 被拒時發）
MSG=""
[[ -n "${RC_CRASHED:-}" ]] || MSG=$(RECON="$RECON" python3 - "$RC" "$PASS" <<'PY'

import json, os, sys
rc, pas = sys.argv[1], sys.argv[2]
d = json.load(open("briefing-out/cache/auto-exec-plan.json"))
recon = [x for x in os.environ.get("RECON", "").splitlines() if x.strip()]
if d.get("mode") == "aborted":
    if recon:
        print("\n".join(recon))
    if pas == "preclose":
        print(f"⛔ 收盤前自動下單沒跑：{d.get('reason')}。沒有送出任何單。\n→ 動作：不用處理，收盤後那一輪會用正式收盤價補做")
    else:
        print(f"⛔ 今晚自動下單沒跑：{d.get('reason')}。沒有送出任何單，收盤線也沒檢查。\n→ 動作：看一下有沒有持股跌破你設的線；券商連線問題就開 session 跑 /mcp-health")
    sys.exit(0)
ex = d.get("executed") or []
placed = [e for e in ex if e.get("status") == "placed"]
cancelled = [e for e in ex if e.get("status") in ("cancelled", "alert_removed")]
errors = [e for e in ex if e.get("status") in ("error", "cancel_failed")]
manual = [p for p in d.get("plan", []) if p.get("action") == "CLOSE_SPREAD"]
# 收盤線遇殺盤日順延（2026-11-11）：只在收盤後那一輪報（收盤前那輪用盤中價，基準跌幅還會變），一檔一行
deferred = [s for s in d.get("skipped", []) if s.get("washout")] if pas != "preclose" else []
expired = [s for s in d.get("skipped", []) if s.get("expired")] if pas != "preclose" else []
unsure = [s for s in d.get("skipped", []) if s.get("unsure")]
no_price = [s for s in d.get("skipped", []) if s.get("no_price")] if pas != "preclose" else []
paused = [e for e in ex if e.get("status") == "user_skip"]
if not (placed or cancelled or errors or manual or deferred or expired or no_price or unsure or paused or recon):
    sys.exit(0)  # 無事不發
# 口吻：講人話。一行一件事，寫「做了什麼、為什麼、你要不要動」，不寫規則代號和內部欄位（用戶 9/16：「很難懂，簡潔直白一點」）
WHY = {"R23": "跌破自峰回撤線，減碼", "user": "跌破你定的收盤線，減碼", "R25": "Fed 升息，避險部位補到 8%",
       "R30": "強勢股回檔，加碼", "R24": "現金停泊", "R8": "梯級停利", "options": "選擇權管理線"}
def why(rule):
    return WHY.get((rule or "").split("-")[0], rule)
act_zh = {"BUY": "買", "SELL": "賣"}
when = "收盤前" if pas == "preclose" else "收盤後"
lines = [f"{when}自動下單（{d.get('asof')}）" if (placed or cancelled or errors or manual) else f"{when}機械判定（{d.get('asof')}）"]
lines += recon
for e in placed:
    if e.get("stage") == "bounce":
        # R23 v3 兩段式（2026-10-27）：這張是反彈限價單，不是貼盤賣；失守線由 close_confirm 警報看守
        verb = "已校正" if e.get("refresh") else "已掛"
        lines.append(f"{verb} {e['symbol']} {e.get('qty')} 股反彈限價 @{e.get('limit')}（跌破自峰回撤線，兩段式：反彈到 10 日線才賣；收盤跌破 {e.get('failsafe')} 失守線才貼盤賣）。單號 {e.get('order_id')}")
        continue
    kind = "今天收盤前有效" if e.get("duration") == "day" else "明天開盤生效"
    if e["action"] == "SELL" and (e["rule"] or "").split("-")[0] in ("R23", "user"):
        kind += "；成交後才撤線，沒成交會再掛"
    lines.append(f"已掛{act_zh.get(e['action'], e['action'])} {e['symbol']} {e.get('qty')} 股 @{e.get('limit')}，{why(e['rule'])}，{kind}。單號 {e.get('order_id')}")
for e in cancelled:
    if e.get("status") == "alert_removed":
        lines.append(f"已撤 {e['symbol']} 的失守線警報（反彈單已成交或已不在掛）。")
    else:
        lines.append(f"已撤 {e['symbol']} 的舊單，{why(e['rule'])}條件已變。")
for e in errors:
    if e.get("status") == "cancel_failed":
        lines.append(f"撤單失敗：{e['symbol']} 的舊單還在掛，請到券商 App 看一下。")
        continue
    lines.append(f"失敗：{e['symbol']} {act_zh.get(e['action'], e['action'])} {e.get('qty')} 股（{why(e['rule'])}）沒送出。原因：{(e.get('error') or str(e.get('broker') or ''))[:80]}。")
for p in manual:
    lines.append(f"要你手動掛：{p['symbol']} 複式單，{p.get('basis','')[:60]}")
for s in deferred:
    lines.append(f"沒賣 {s['symbol']}：收盤 {s.get('close')} 跌破收盤線 {s.get('level')}，但今天大盤殺盤（{s.get('bench')} {s.get('bench_move', 0):+.1%}），等下一個正常收盤還破才賣。")
for s in expired:
    lines.append(f"沒賣 {s['symbol']}：收盤 {s.get('close')} 低於 {s.get('level')}，但這條收盤線已過期。還要這條線就重設。")
for s in no_price:
    lines.append(f"沒檢查 {s['symbol']}：今天抓不到收盤價，收盤線 {s.get('level')} 請自己看一下。")
for s in unsure:
    lines.append(f"沒賣 {s['symbol']}：價格 {s.get('close')} 跌破收盤線 {s.get('level')}，但{s['why'].split(' → ')[0]}，怕重複賣。請到券商 App 看一下還剩幾股、要不要自己賣。")
if paused:
    lines.append(f"你按了「今天不要跑」，還有 {len(paused)} 個動作沒做。")
failed = [e for e in errors if e.get("status") == "error"]
need = [t for t, x in (("撤單失敗的看一下", len(errors) > len(failed)), ("沒送出的留意下一輪", failed), ("要你手動掛的", manual),
                       ("沒賣的收盤線", unsure), ("過期的收盤線", expired), ("沒檢查的收盤線", no_price)) if x]
lines.append("你不用做任何事。" if not need else "需要你：" + "、".join(need) + "。")
print("\n".join(lines))
PY
)
# 無事不發：空訊息不呼叫 tg_send（原本每晚記一行 tg_send failed / empty text）
if [[ -n "$MSG" ]]; then printf '%s\n' "$MSG" | python3 "$SCRIPT_DIR/tg_send.py" - >> "$LOG" 2>&1 || log "tg_send failed"; fi

# 撿回名單評估（2026-11-12 用戶「這環節能否自動化，我看數據決定即可」）：收盤後那一輪結尾同步跑——
# 閘門判定 → 缺 EV 的跑 /stock-analysis（每天最多 2 檔，允許清單模式）→ 過門檻的送 Telegram 決定卡。
# 同步而非背景：launchd 在本腳本結束時會收掉子行程。自己有當日 marker，失敗不影響上面的機械單。
if [[ "$PASS" == "close" ]]; then
  log "reentry_ev_runner"
  bash "$SCRIPT_DIR/reentry_ev_runner.sh" >> "$LOG" 2>&1 || log "reentry_ev_runner rc=$? (non-fatal)"
fi
exit 0
