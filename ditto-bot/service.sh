#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────
# Ditto Bot (百变怪) — service manager
# Safe for shared machines: only touches THIS bot's process.
# ──────────────────────────────────────────────────────────
set -euo pipefail

BOT_NAME="ditto-bot"
BOT_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV="$BOT_DIR/../venv"
PID_FILE="$BOT_DIR/.ditto-bot.pid"
LOG_FILE="$BOT_DIR/ditto-bot.log"
BOT_SCRIPT="$BOT_DIR/ditto_bot.py"

# ── Helpers ──────────────────────────────────────────────

_pid_alive() {
    local pid=$1
    kill -0 "$pid" 2>/dev/null
}

_read_pid() {
    if [[ -f "$PID_FILE" ]]; then
        cat "$PID_FILE"
    else
        echo ""
    fi
}

_stop_bot() {
    local pid
    pid=$(_read_pid)
    if [[ -z "$pid" ]]; then
        echo "⚠️  No PID file found — $BOT_NAME may not be running."
        return 1
    fi
    if _pid_alive "$pid"; then
        echo "Stopping $BOT_NAME (PID $pid)..."
        kill "$pid"
        for i in $(seq 1 10); do
            if ! _pid_alive "$pid"; then
                echo "✅ $BOT_NAME stopped."
                rm -f "$PID_FILE"
                return 0
            fi
            sleep 1
        done
        echo "⚠️  Graceful shutdown timed out, sending SIGKILL..."
        kill -9 "$pid" 2>/dev/null || true
        rm -f "$PID_FILE"
        echo "✅ $BOT_NAME killed."
    else
        echo "⚠️  PID $pid is not running (stale PID file). Cleaning up."
        rm -f "$PID_FILE"
    fi
}

_start_bot() {
    local pid
    pid=$(_read_pid)
    if [[ -n "$pid" ]] && _pid_alive "$pid"; then
        echo "❌ $BOT_NAME is already running (PID $pid). Use 'restart' instead."
        return 1
    fi

    rm -f "$PID_FILE"

    if [[ ! -d "$VENV" ]]; then
        echo "❌ venv not found at $VENV. Run setup first (see SETUP.md)."
        return 1
    fi

    echo "Starting $BOT_NAME..."
    cd "$BOT_DIR"
    nohup "$VENV/bin/python3" "$BOT_SCRIPT" >> "$LOG_FILE" 2>&1 &
    local new_pid=$!
    echo "$new_pid" > "$PID_FILE"

    sleep 2
    if _pid_alive "$new_pid"; then
        echo "✅ $BOT_NAME started (PID $new_pid). Logs → $LOG_FILE"
    else
        echo "❌ $BOT_NAME exited immediately. Check logs:"
        tail -20 "$LOG_FILE"
        rm -f "$PID_FILE"
        return 1
    fi
}

# ── Commands ─────────────────────────────────────────────

cmd_start()   { _start_bot; }
cmd_stop()    { _stop_bot; }
cmd_restart() {
    echo "── Restarting $BOT_NAME ──"
    _stop_bot 2>/dev/null || true
    sleep 1
    _start_bot
}

cmd_health() {
    local pid
    pid=$(_read_pid)
    if [[ -z "$pid" ]]; then
        echo "❌ $BOT_NAME is NOT running (no PID file)."
        return 1
    fi
    if _pid_alive "$pid"; then
        local mem
        mem=$(ps -o rss= -p "$pid" 2>/dev/null | awk '{printf "%.0f", $1/1024}')
        local uptime_info
        uptime_info=$(ps -o etime= -p "$pid" 2>/dev/null | xargs)
        echo "✅ $BOT_NAME is running"
        echo "   PID:    $pid"
        echo "   Memory: ${mem}MB"
        echo "   Uptime: $uptime_info"
        echo "   Log:    $LOG_FILE"
        if [[ -f "$LOG_FILE" ]]; then
            echo "   Last log:"
            tail -3 "$LOG_FILE" | sed 's/^/     /'
        fi
    else
        echo "❌ $BOT_NAME is NOT running (PID $pid is dead). Cleaning up PID file."
        rm -f "$PID_FILE"
        return 1
    fi
}

cmd_logs() {
    if [[ -f "$LOG_FILE" ]]; then
        tail -50 "$LOG_FILE"
    else
        echo "No log file found."
    fi
}

# ── Main ─────────────────────────────────────────────────

case "${1:-help}" in
    start)   cmd_start   ;;
    stop)    cmd_stop    ;;
    restart) cmd_restart ;;
    health)  cmd_health  ;;
    logs)    cmd_logs    ;;
    *)
        echo "Usage: $0 {start|stop|restart|health|logs}"
        echo ""
        echo "  start   — Start $BOT_NAME (background)"
        echo "  stop    — Stop ONLY $BOT_NAME (safe for shared machines)"
        echo "  restart — Stop + start"
        echo "  health  — Check if running, show PID/memory/uptime"
        echo "  logs    — Show last 50 lines of log"
        ;;
esac
