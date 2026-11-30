#!/usr/bin/env bash
# tools/mcp_watchdog.sh — FMP MCP container health watchdog
#
# Called every 5 minutes by ~/Library/LaunchAgents/com.fadacai.mcp-watchdog.plist
#
# What it does:
#   1. If Docker daemon is not running → open Docker Desktop and wait
#   2. Check FMP /healthcheck endpoint (stateless probe, no MCP session needed)
#   3. If healthy → silent exit (no log spam on good runs)
#   4. If unhealthy → docker compose restart + log
#
# Log: /Users/supatrick/laptop/project/mcp-servers/fmp-mcp/watchdog.log (auto-rotated at 1MB)

COMPOSE_FILE="/Users/supatrick/laptop/project/mcp-servers/fmp-mcp/compose.yaml"
LOG="/Users/supatrick/laptop/project/mcp-servers/fmp-mcp/watchdog.log"
FMP_HEALTH="http://localhost:8081/healthcheck"
ROTATE_BYTES=1048576  # 1 MB

log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" >> "$LOG"
}

# ── Log rotation ────────────────────────────────────────────────────────────
if [ -f "$LOG" ] && [ "$(wc -c < "$LOG")" -gt "$ROTATE_BYTES" ]; then
    mv "$LOG" "${LOG}.bak"
fi

# launchd 只給 /usr/bin:/bin:/usr/sbin:/sbin，找不到 Homebrew 的 docker。
# 2026-11-30 案：docker 指令找不到（exit 127）被當成「daemon 沒在跑」，
# 每 5 分鐘 open -a Docker 一次，把 Docker Desktop 拉到前景、搶走全螢幕遊戲的焦點。
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

if ! command -v docker >/dev/null 2>&1; then
    log "❌ 找不到 docker 指令（PATH=$PATH）— 不開 Docker Desktop，直接結束"
    exit 1
fi

# ── Check Docker daemon ─────────────────────────────────────────────────────
if ! docker info >/dev/null 2>&1; then
    log "⚠️  Docker daemon not running — opening Docker Desktop"
    # -g：在背景開，不搶前景；-j：不顯示視窗
    open -g -j -a Docker
    log "   Waiting 20s for Docker to start..."
    sleep 20
    if ! docker info >/dev/null 2>&1; then
        log "❌ Docker still not running after 20s — skipping FMP check (will retry in 5 min)"
        exit 1
    fi
    log "✅ Docker daemon now running"
fi

# ── Check FMP health ────────────────────────────────────────────────────────
if curl -fsS --max-time 5 "$FMP_HEALTH" >/dev/null 2>&1; then
    # Healthy — silent success; no log entry to avoid noise
    exit 0
fi

# ── Unhealthy: restart ──────────────────────────────────────────────────────
log "⚠️  FMP healthcheck failed (${FMP_HEALTH}) — restarting container"
if docker compose -f "$COMPOSE_FILE" restart >>"$LOG" 2>&1; then
    log "✅ FMP container restarted successfully"
else
    log "❌ docker compose restart failed (exit $?) — check compose logs"
    exit 1
fi
