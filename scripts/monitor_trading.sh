#!/usr/bin/env bash
# Usage: ./scripts/monitor_trading.sh            continuous Python monitor (Ctrl+C to stop)
#        ./scripts/monitor_trading.sh once       single check, then exit
#        ./scripts/monitor_trading.sh quick      manual snapshot using ps / free / df / tail / grep
#        ./scripts/monitor_trading.sh report     write a health report
# Extra options are passed to Python, e.g. ./scripts/monitor_trading.sh --stale-after 10
set -uo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="$PROJECT_ROOT/trading_app/logs"
PID_FILE="$LOG_DIR/simulator.pid"

case "${1:-loop}" in
  once)   shift; exec python3 "$PROJECT_ROOT/monitoring/monitor.py" --once "$@" ;;
  report) shift; exec python3 "$PROJECT_ROOT/monitoring/health_report.py" "$@" ;;
  quick)
    echo "== Process =="
    if [[ -f "$PID_FILE" ]] && ps -p "$(cat "$PID_FILE")" -o pid,ppid,stat,%cpu,%mem,rss,etime,cmd; then :; else
      echo "Simulator process not found."
    fi
    echo; echo "== Memory (free -h) =="; free -h
    echo; echo "== Disk (df -h) =="; df -h "$PROJECT_ROOT"
    echo; echo "== Last 5 log lines =="; tail -n 5 "$LOG_DIR/simulator.log" 2>/dev/null || echo "no log yet"
    echo; echo "== Last 5 ERROR/CRITICAL lines =="
    grep -E '\| (ERROR|CRITICAL) \|' "$LOG_DIR/simulator.log" 2>/dev/null | tail -n 5 || true
    ;;
  loop)   shift || true; exec python3 "$PROJECT_ROOT/monitoring/monitor.py" "$@" ;;
  *)      exec python3 "$PROJECT_ROOT/monitoring/monitor.py" "$@" ;;
esac
