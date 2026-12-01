#!/usr/bin/env bash
# Start the simulator in the background.
# Usage: ./scripts/start_trading.sh [normal|high-cpu|errors|stall|leak] [extra simulator args]
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="$PROJECT_ROOT/trading_app/logs"
PID_FILE="$LOG_DIR/simulator.pid"

MODE="${1:-normal}"
shift || true
case "$MODE" in
  normal|high-cpu|errors|stall|leak) ;;
  *) echo "Unknown mode '$MODE'. Use: normal | high-cpu | errors | stall | leak"; exit 1 ;;
esac

mkdir -p "$LOG_DIR"

if [[ -f "$PID_FILE" ]]; then
  OLD_PID="$(cat "$PID_FILE")"
  if kill -0 "$OLD_PID" 2>/dev/null; then
    echo "Simulator already running (PID $OLD_PID). Stop it first: ./scripts/stop_trading.sh"
    exit 1
  fi
  echo "Removing stale PID file (PID $OLD_PID is not running)."
  rm -f "$PID_FILE"
fi

# nohup: keep running if the terminal closes. '&': run in background.
# stdout/stderr go to stdout.log so Python crashes are not lost.
nohup python3 "$PROJECT_ROOT/trading_app/trading_simulator.py" --mode "$MODE" "$@" \
  >> "$LOG_DIR/stdout.log" 2>&1 &

# The simulator writes its own PID file; wait up to ~3 seconds for it.
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if [[ -f "$PID_FILE" ]]; then break; fi
  sleep 0.3
done

if [[ -f "$PID_FILE" ]]; then
  echo "Simulator started in '$MODE' mode, PID $(cat "$PID_FILE")"
  echo "Log: $LOG_DIR/simulator.log"
else
  echo "Simulator failed to start. See $LOG_DIR/stdout.log"
  exit 1
fi
