# Linux-Based Trading System Monitoring & Log Analysis

A small educational project that simulates a continuously running trading process on Linux and builds an **independent monitoring layer** around it: process checks, CPU/memory monitoring, log analysis, stale-log detection, alerting and health reports.

> **Simulation only.** No broker, exchange, market data feed or real account is involved. All prices and orders are random numbers. This project demonstrates operational monitoring basics, not trading or low-latency engineering.

## What it demonstrates

- Starting, stopping and inspecting Linux processes (`ps`, `kill`, `top`, `nohup`, PID files)
- Reading CPU and memory directly from `/proc`
- Structured, timestamped logging with INFO / WARNING / ERROR / CRITICAL levels
- Log parsing and error detection in Python (standard library only)
- Detecting three distinct failure types: crash, hang (alive but silent), resource exhaustion
- Bash scripts that wrap and orchestrate Python programs
- Writing alerts to the terminal and to a separate alert log

## Architecture

```
 trading_app/trading_simulator.py  (background process)
        │ writes
        ▼
 trading_app/logs/  simulator.log   timestamped operational log
                    simulator.pid   process ID of the running simulator
                    status.json     last known state, tick/order counters
        │ read-only
        ▼
 monitoring/monitor.py        separate process: checks + alerts
 monitoring/log_analyser.py   parses logs, finds ERROR/CRITICAL
 monitoring/health_report.py  one-off health summary
        │ writes
        ▼
 alerts/alerts.log   reports/health_report_<timestamp>.txt
```

**Design rule:** the monitor never runs inside the simulator and never imports it. It observes from outside (PID file, `/proc`, file timestamps, log contents), so it keeps working when the simulator dies.

### How each check works

| Check | Method | Default threshold |
|---|---|---|
| Process status | Read PID file, confirm `/proc/<pid>` exists, is not a zombie, and its command line contains `trading_simulator` (guards against PID reuse) | n/a |
| Crash vs clean stop | PID file left behind + dead process = **crash**. A clean stop (SIGTERM) removes the PID file and sets `status.json` to `stopped` | n/a |
| CPU | Sample `utime+stime` from `/proc/<pid>/stat` over 1 second. Reported as % of **one core** (100% = one full core, like `top`) | WARNING 70%, CRITICAL 90% |
| Memory | `VmRSS` (resident RAM) from `/proc/<pid>/status` | WARNING 200 MB, CRITICAL 400 MB |
| Log freshness | Age of `simulator.log` modification time, only evaluated if the process is alive | CRITICAL after 30 s |
| Log errors | `log_analyser` reads only new lines since the last cycle; ERROR and CRITICAL lines within the last 5 minutes raise alerts | any occurrence |

Alerts for ongoing conditions (CPU, memory, stale logs, process down) fire **once** when the condition starts and log `RESOLVED` when it clears, to avoid flooding. All thresholds are command-line options (`--help`).

## Requirements

- Ubuntu Linux (tested approach: Ubuntu on WSL2), Python 3.8+
- No third-party packages. Keep the project inside the Linux filesystem (e.g. `~/projects/`), not `/mnt/c/...`

```bash
git clone <your-repo-url> trading-system-monitor
cd trading-system-monitor
chmod +x scripts/*.sh
```

## Quick start

```bash
./scripts/start_trading.sh normal      # start simulator in background
./scripts/monitor_trading.sh           # continuous monitor (Ctrl+C to stop)
./scripts/monitor_trading.sh once      # single check (exit code 0 ok / 1 warning / 2 critical)
./scripts/monitor_trading.sh quick     # manual snapshot with ps, free, df, tail, grep
./scripts/monitor_trading.sh report    # write reports/health_report_*.txt
python3 monitoring/log_analyser.py     # log summary
./scripts/stop_trading.sh              # clean stop (SIGTERM)
./scripts/reset_demo.sh                # stop and clear logs/alerts/reports
```

## Demonstration scenarios

Run each from the project root. Use **two terminals** for A, D and E: simulator commands in terminal 1, monitor in terminal 2.

### Scenario A: Normal operation

```bash
./scripts/reset_demo.sh
./scripts/start_trading.sh normal
./scripts/monitor_trading.sh            # terminal 2: shows RUNNING, low CPU, small memory, fresh logs
python3 monitoring/health_report.py     # OVERALL STATUS: HEALTHY
```

### Scenario B: High CPU usage

```bash
./scripts/reset_demo.sh
./scripts/start_trading.sh high-cpu
./scripts/monitor_trading.sh --interval 3     # CPU ~100% -> CRITICAL CPU_HIGH alert
top -p $(cat trading_app/logs/simulator.pid)  # confirm manually (press q to quit)
```

Optional memory variant: `./scripts/start_trading.sh leak --interval 0.5` raises `MEM_HIGH` WARNING then CRITICAL.

### Scenario C: Application error

```bash
./scripts/reset_demo.sh
./scripts/start_trading.sh errors
sleep 10
python3 monitoring/log_analyser.py            # level counts, frequent patterns, latest errors
./scripts/monitor_trading.sh once             # LOG_ERROR / LOG_CRITICAL alerts
grep -E '\| (ERROR|CRITICAL) \|' trading_app/logs/simulator.log | tail   # manual check
```

### Scenario D: Process termination

```bash
./scripts/reset_demo.sh
./scripts/start_trading.sh normal
./scripts/monitor_trading.sh                  # terminal 2
# terminal 1: simulate a crash
./scripts/stop_trading.sh --crash             # same as: kill -9 $(cat trading_app/logs/simulator.pid)
```

Expected: monitor changes to `CRASHED` and raises `CRITICAL PROCESS_DOWN`. Compare with `./scripts/stop_trading.sh` (clean stop), which raises only a `STOPPED` warning.

### Scenario E: Stale logs

```bash
./scripts/reset_demo.sh
./scripts/start_trading.sh stall              # logs for 5 ticks, then goes silent, still alive
./scripts/monitor_trading.sh --stale-after 10 # terminal 2
ps -p $(cat trading_app/logs/simulator.pid) -o pid,stat,etime,cmd   # still running
tail -f trading_app/logs/simulator.log        # nothing new appears
```

Expected: process stays `RUNNING` but `CRITICAL STALE_LOGS` fires once log age exceeds the limit.

> Note: `health_report.py` also accepts `--stale-after`. With the default 30 s it reports HEALTHY until the log is 30 s old.

## Manual inspection cheat sheet

```bash
cat trading_app/logs/simulator.pid
ps -p <PID> -o pid,ppid,stat,%cpu,%mem,rss,etime,cmd
ps aux | grep [t]rading_simulator
top -p <PID>
free -h ; df -h
tail -f trading_app/logs/simulator.log
grep -c ERROR trading_app/logs/simulator.log
cat trading_app/logs/status.json
cat alerts/alerts.log
ls -l --time=mtime trading_app/logs/        # modification times
kill -TERM <PID>   # polite stop      kill -9 <PID>   # crash
```

Note: `ps %cpu` is a lifetime average, which is why the monitor samples `/proc` over a short window instead.

## Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| `Permission denied` running a script | `chmod +x scripts/*.sh` |
| `Simulator failed to start` | Read `trading_app/logs/stdout.log` for the Python error |
| Monitor shows `NOT_RUNNING` | Simulator never started; run `start_trading.sh` |
| `already running` | `./scripts/stop_trading.sh`, or `reset_demo.sh` |
| Stale-log timing looks wrong on WSL | Move project from `/mnt/c/...` into `~/` |
| Process stops when WSL closes | WSL shuts down idle distros; keep a terminal open during demos |

## Limitations compared with real trading infrastructure

- The simulator only imitates activity; there is no matching engine, order book, FIX connection or strategy logic.
- Polling every few seconds is far too coarse for HFT, where latency is measured in microseconds and tooling uses kernel-level tracing, hardware timestamps and dedicated metrics pipelines.
- Single process and single machine: no multi-host monitoring, no network or exchange-connectivity checks, no CPU pinning, NUMA or kernel tuning.
- Alerts go to a terminal and a file only; real systems page on-call staff through alerting platforms with escalation rules.
- Plain-text logs are scanned by file offset; production systems use log rotation, centralised logging and structured formats.
- `/proc` parsing is Linux-specific by design. `journalctl` is not used because the simulator writes its own log file.
- Thresholds are illustrative defaults, not tuned from real data.

## Possible extensions

Log rotation handling, require N consecutive breaches before alerting, a systemd service unit for the simulator, JSON-formatted logs, email/webhook alerts, unit tests with `unittest`.

## Project structure

```
trading-system-monitor/
├── trading_app/   trading_simulator.py, logs/
├── monitoring/    monitor.py, log_analyser.py, health_report.py
├── scripts/       start_trading.sh, stop_trading.sh, monitor_trading.sh, reset_demo.sh
├── alerts/        alerts.log (generated)
├── reports/       health reports (generated)
├── README.md  requirements.txt  .gitignore
```

## Demo output

<img width="815" height="165" alt="Screenshot 2026-12-01 135240" src="https://github.com/user-attachments/assets/9ff3e358-f251-4745-ae81-d32057aa27ae" />


