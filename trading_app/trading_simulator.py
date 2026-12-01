#!/usr/bin/env python3
"""
Simulated trading process (EDUCATIONAL ONLY - no broker, no exchange, no real data).

It behaves like a long-running trading application:
  * writes its own PID to logs/simulator.pid
  * generates fake market data and fake orders every tick
  * writes timestamped logs (INFO / WARNING / ERROR / CRITICAL) to logs/simulator.log
  * keeps a small status record in logs/status.json

Modes let us reproduce the failure scenarios on demand:
  normal    healthy operation, occasional WARNING, rare ERROR
  high-cpu  busy-loops so CPU stays near 100% of one core
  errors    frequent ERROR and CRITICAL log lines
  stall     process stays alive but stops logging after --stall-after ticks
  leak      memory grows every tick (simulated memory leak, capped)
"""
import argparse
import json
import logging
import os
import random
import signal
import sys
import time
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
MODES = ["normal", "high-cpu", "errors", "stall", "leak"]

# Starting prices are made up.
START_PRICES = {"AAPL": 190.0, "MSFT": 410.0, "EURUSD": 1.08, "ES_FUT": 5200.0}

# Probability per tick of each kind of event.
MODE_RATES = {
    "normal":   {"warning": 0.05, "error": 0.003, "critical": 0.0},
    "high-cpu": {"warning": 0.05, "error": 0.003, "critical": 0.0},
    "stall":    {"warning": 0.05, "error": 0.0,   "critical": 0.0},
    "leak":     {"warning": 0.05, "error": 0.003, "critical": 0.0},
    "errors":   {"warning": 0.20, "error": 0.35,  "critical": 0.10},
}

keep_running = True


def handle_stop_signal(signum, frame):
    """SIGTERM / SIGINT (Ctrl+C) ask us to stop politely. SIGKILL cannot be caught."""
    global keep_running
    keep_running = False


def setup_logging(log_file: Path) -> logging.Logger:
    logger = logging.getLogger("trading_sim")
    logger.setLevel(logging.INFO)
    handler = logging.FileHandler(log_file, encoding="utf-8")  # append mode
    handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)s | %(message)s", "%Y-%m-%d %H:%M:%S")
    )
    logger.addHandler(handler)
    return logger


def write_status(status_file: Path, **fields):
    """Write status.json atomically (write temp file, then rename) so readers never see half a file."""
    fields["updated_at"] = datetime.now().isoformat(timespec="seconds")
    tmp = status_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(fields, indent=2))
    os.replace(tmp, status_file)


def simulate_tick(log, prices, state, rates):
    """One cycle: new market data, maybe an order, maybe a problem."""
    state["ticks"] += 1
    for sym in prices:
        prices[sym] *= 1 + random.gauss(0, 0.0005)
    sym = random.choice(list(prices))
    state["last_price"] = round(prices[sym], 4)
    log.info("MARKET_DATA symbol=%s price=%.4f", sym, prices[sym])

    if random.random() < 0.5:
        state["orders"] += 1
        side, qty = random.choice(["BUY", "SELL"]), random.choice([1, 5, 10, 100])
        latency_ms = random.lognormvariate(1.5, 0.6)  # simulated, nothing is sent anywhere
        log.info("ORDER_SENT id=%d symbol=%s side=%s qty=%d", state["orders"], sym, side, qty)
        if latency_ms > 20:
            log.warning("HIGH_LATENCY id=%d latency_ms=%.1f", state["orders"], latency_ms)

    r = random.random()
    if r < rates["critical"]:
        log.critical(random.choice([
            "FEED_DISCONNECTED primary market data feed lost",
            "RISK_ENGINE_UNRESPONSIVE no heartbeat for %d ms" % random.randint(2000, 9000),
        ]))
    elif r < rates["critical"] + rates["error"]:
        log.error(random.choice([
            "ORDER_REJECTED id=%d reason=EXCHANGE_TIMEOUT" % state["orders"],
            "MARKET_DATA_GAP symbol=%s gap_ms=%d" % (sym, random.randint(200, 3000)),
            "RISK_CHECK_FAILED id=%d reason=POSITION_LIMIT" % state["orders"],
        ]))
    elif r < rates["critical"] + rates["error"] + rates["warning"]:
        log.warning("SLOW_TICK processing_ms=%d" % random.randint(30, 120))


def parse_args():
    p = argparse.ArgumentParser(description="Simulated trading process (educational).")
    p.add_argument("--mode", choices=MODES, default="normal")
    p.add_argument("--interval", type=float, default=1.0, help="seconds per tick (default 1)")
    p.add_argument("--log-dir", type=Path, default=BASE_DIR / "logs")
    p.add_argument("--stall-after", type=int, default=5, help="stall mode: ticks before going silent")
    p.add_argument("--leak-mb-per-tick", type=int, default=20)
    p.add_argument("--leak-cap-mb", type=int, default=500)
    return p.parse_args()


def main():
    args = parse_args()
    args.log_dir.mkdir(parents=True, exist_ok=True)
    pid_file = args.log_dir / "simulator.pid"
    status_file = args.log_dir / "status.json"
    log = setup_logging(args.log_dir / "simulator.log")

    signal.signal(signal.SIGTERM, handle_stop_signal)
    signal.signal(signal.SIGINT, handle_stop_signal)

    pid_file.write_text(str(os.getpid()))
    prices = dict(START_PRICES)
    state = {"ticks": 0, "orders": 0, "last_price": None}
    rates = MODE_RATES[args.mode]
    leak_store = []

    log.info("STARTUP pid=%d mode=%s interval=%.1fs", os.getpid(), args.mode, args.interval)

    def status(s):
        write_status(status_file, pid=os.getpid(), mode=args.mode, state=s, **state)

    status("running")

    try:
        while keep_running:
            tick_start = time.time()

            if args.mode == "stall" and state["ticks"] >= args.stall_after:
                # Alive but silent: no logs, no status updates. The dangerous case.
                while keep_running:
                    time.sleep(1)
                break

            simulate_tick(log, prices, state, rates)

            if args.mode == "leak":
                if len(leak_store) * args.leak_mb_per_tick < args.leak_cap_mb:
                    leak_store.append(bytearray(b"\x01") * (args.leak_mb_per_tick * 1024 * 1024))
                    log.warning("MEMORY_GROWTH held_mb=%d", len(leak_store) * args.leak_mb_per_tick)

            status("running")

            if args.mode == "high-cpu":
                while time.time() - tick_start < args.interval:  # busy-wait: burns one core
                    pass
            else:
                time.sleep(max(0.0, args.interval - (time.time() - tick_start)))
    except Exception:
        log.critical("UNHANDLED_EXCEPTION, process terminating", exc_info=True)
        raise  # leave pid file behind: this is an unexpected termination

    log.info("SHUTDOWN requested, stopping cleanly")
    status("stopped")
    pid_file.unlink(missing_ok=True)  # clean stop removes the PID file; a crash (kill -9) cannot


if __name__ == "__main__":
    sys.exit(main())
