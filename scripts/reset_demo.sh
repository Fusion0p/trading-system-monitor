#!/usr/bin/env bash
# Stop the simulator and clear logs, alerts and reports so each demo starts clean.
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
"$PROJECT_ROOT/scripts/stop_trading.sh" || true
rm -f "$PROJECT_ROOT"/trading_app/logs/*.log "$PROJECT_ROOT"/trading_app/logs/*.pid \
      "$PROJECT_ROOT"/trading_app/logs/*.json "$PROJECT_ROOT"/trading_app/logs/*.tmp \
      "$PROJECT_ROOT"/alerts/*.log "$PROJECT_ROOT"/reports/*.txt
echo "Demo state cleared."
