#!/usr/bin/env bash
# Stop the simulator.
# Usage: ./scripts/stop_trading.sh           polite stop (SIGTERM), clean shutdown
#        ./scripts/stop_trading.sh --crash   kill -9 (SIGKILL): simulates a crash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_FILE="$PROJECT_ROOT/trading_app/logs/simulator.pid"

if [[ ! -f "$PID_FILE" ]]; then
  echo "No PID file: simulator is not running."
  exit 0
fi
PID="$(cat "$PID_FILE")"

if ! kill -0 "$PID" 2>/dev/null; then
  echo "PID $PID is not running (stale PID file left from a crash)."
  exit 0
fi

if [[ "${1:-}" == "--crash" ]]; then
  kill -9 "$PID"
  echo "Sent SIGKILL to PID $PID (simulated crash: no cleanup, PID file left behind)."
  exit 0
fi

kill -TERM "$PID"
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if ! kill -0 "$PID" 2>/dev/null; then
    echo "Simulator (PID $PID) stopped cleanly."
    exit 0
  fi
  sleep 0.5
done
echo "Still running after 5s, forcing with SIGKILL."
kill -9 "$PID"
