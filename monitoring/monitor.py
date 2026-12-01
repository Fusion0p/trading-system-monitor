#!/usr/bin/env python3
"""
Independent monitor for the simulated trading process.

It runs as its OWN process and only observes from outside:
  * PID file + /proc            -> is the process alive?
  * /proc/<pid>/stat and status -> CPU and memory
  * simulator.log mtime         -> are logs still being written?
  * log_analyser                -> new ERROR / CRITICAL lines
It never imports or calls the simulator, so it keeps working when the simulator dies.

Exit code with --once: 0 healthy, 1 warning/error, 2 critical.
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from log_analyser import analyse_file

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CLK_TCK = os.sysconf("SC_CLK_TCK")  # kernel "ticks" per second, used to convert CPU time
RANK = {"INFO": 0, "WARNING": 1, "ERROR": 2, "CRITICAL": 3}
COLOURS = {"INFO": "\033[32m", "WARNING": "\033[33m", "ERROR": "\033[31m", "CRITICAL": "\033[1;41m"}
RESET = "\033[0m"


# ----------------------------------------------------------------- configuration
def parse_config(argv=None, description="Monitor the simulated trading process."):
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--log-dir", type=Path, default=PROJECT_ROOT / "trading_app/logs")
    p.add_argument("--alert-dir", type=Path, default=PROJECT_ROOT / "alerts")
    p.add_argument("--report-dir", type=Path, default=PROJECT_ROOT / "reports")
    p.add_argument("--interval", type=float, default=5.0, help="seconds between checks (default 5)")
    p.add_argument("--cpu-warn", type=float, default=70.0, help="CPU %% of one core: WARNING")
    p.add_argument("--cpu-crit", type=float, default=90.0, help="CPU %% of one core: CRITICAL")
    p.add_argument("--mem-warn-mb", type=float, default=200.0)
    p.add_argument("--mem-crit-mb", type=float, default=400.0)
    p.add_argument("--stale-after", type=float, default=30.0, help="seconds without log writes = stale")
    p.add_argument("--error-window", type=float, default=300.0, help="only count log errors newer than this (s)")
    p.add_argument("--once", action="store_true", help="check once and exit")
    cfg = p.parse_args(argv)
    cfg.pid_file = cfg.log_dir / "simulator.pid"
    cfg.status_file = cfg.log_dir / "status.json"
    cfg.log_file = cfg.log_dir / "simulator.log"
    cfg.alert_file = cfg.alert_dir / "alerts.log"
    return cfg


# ----------------------------------------------------------------- process checks
def read_pid(pid_file):
    try:
        return int(Path(pid_file).read_text().strip())
    except (FileNotFoundError, ValueError):
        return None


def read_status_file(status_file):
    try:
        return json.loads(Path(status_file).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def process_is_ours(pid):
    """Alive, not a zombie, and really the simulator (guards against PID reuse)."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        return False
    state = stat.rsplit(")", 1)[1].split()[0]
    return state != "Z" and "trading_simulator" in cmdline


def check_process(pid_file, status_file):
    pid = read_pid(pid_file)
    if pid is None:
        st = read_status_file(status_file)
        if st and st.get("state") == "stopped":
            return {"state": "stopped", "pid": None}
        return {"state": "not_running", "pid": None}
    if process_is_ours(pid):
        return {"state": "running", "pid": pid}
    return {"state": "crashed", "pid": pid}  # PID file left behind but process is gone


def read_cpu_ticks(pid):
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return int(fields[11]) + int(fields[12])  # utime + stime


def measure_cpu_percent(pid, window=1.0):
    """CPU used over `window` seconds, as % of ONE core (like top: 100 = one full core)."""
    try:
        t1, w1 = read_cpu_ticks(pid), time.monotonic()
        time.sleep(window)
        t2, w2 = read_cpu_ticks(pid), time.monotonic()
    except (FileNotFoundError, ProcessLookupError):
        return None
    return (t2 - t1) / CLK_TCK / (w2 - w1) * 100.0


def read_memory_mb(pid):
    """Resident memory (VmRSS) in MB: RAM actually used by the process."""
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024.0
    except (FileNotFoundError, ProcessLookupError):
        pass
    return None


def check_log_freshness(log_file, stale_after):
    try:
        age = time.time() - Path(log_file).stat().st_mtime
    except FileNotFoundError:
        return {"exists": False, "age": None, "stale": True}
    return {"exists": True, "age": age, "stale": age > stale_after}


# ----------------------------------------------------------------- snapshot + rules
def take_snapshot(cfg, offset=0):
    now = datetime.now()
    proc = check_process(cfg.pid_file, cfg.status_file)
    cpu = mem = None
    if proc["state"] == "running":
        cpu = measure_cpu_percent(proc["pid"])
        mem = read_memory_mb(proc["pid"])
    analysis = analyse_file(cfg.log_file, offset)
    cutoff = now - timedelta(seconds=cfg.error_window)
    analysis["recent_events"] = [e for e in analysis["events"] if e["time"] >= cutoff]
    return {"time": now, "process": proc, "cpu": cpu, "mem": mem,
            "freshness": check_log_freshness(cfg.log_file, cfg.stale_after),
            "log": analysis, "status": read_status_file(cfg.status_file)}


def evaluate(snap, cfg):
    """Turn a snapshot into the list of CURRENT problem conditions: (severity, code, message)."""
    out, proc = [], snap["process"]
    if proc["state"] == "crashed":
        out.append(("CRITICAL", "PROCESS_DOWN",
                    f"Simulator PID {proc['pid']} is gone but its PID file remains: unexpected termination"))
    elif proc["state"] == "not_running":
        out.append(("WARNING", "NOT_RUNNING", "No simulator process found (never started?)"))
    elif proc["state"] == "stopped":
        out.append(("WARNING", "STOPPED", "Simulator stopped cleanly. Confirm this was intentional"))
    else:
        cpu, mem, fr = snap["cpu"], snap["mem"], snap["freshness"]
        if cpu is not None and cpu >= cfg.cpu_crit:
            out.append(("CRITICAL", "CPU_HIGH", f"CPU {cpu:.1f}% >= {cfg.cpu_crit:.0f}%"))
        elif cpu is not None and cpu >= cfg.cpu_warn:
            out.append(("WARNING", "CPU_HIGH", f"CPU {cpu:.1f}% >= {cfg.cpu_warn:.0f}%"))
        if mem is not None and mem >= cfg.mem_crit_mb:
            out.append(("CRITICAL", "MEM_HIGH", f"Memory {mem:.0f} MB >= {cfg.mem_crit_mb:.0f} MB"))
        elif mem is not None and mem >= cfg.mem_warn_mb:
            out.append(("WARNING", "MEM_HIGH", f"Memory {mem:.0f} MB >= {cfg.mem_warn_mb:.0f} MB"))
        if fr["stale"]:
            age = "missing" if fr["age"] is None else f"{fr['age']:.0f}s old"
            out.append(("CRITICAL", "STALE_LOGS",
                        f"Process alive but log is {age} (limit {cfg.stale_after:.0f}s): possible hang"))
    return out


def worst_severity(conditions, recent_events):
    ranks = [RANK[c[0]] for c in conditions] + [RANK[e["level"]] for e in recent_events]
    return max(ranks, default=0)


# ----------------------------------------------------------------- alerting
class AlertManager:
    """Prints alerts and appends them to alerts.log. Conditions alert once, then say RESOLVED."""

    def __init__(self, alert_file):
        self.alert_file = Path(alert_file)
        self.alert_file.parent.mkdir(parents=True, exist_ok=True)
        self.active = {}  # code -> severity currently alerting

    def emit(self, severity, code, message):
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(self.alert_file, "a", encoding="utf-8") as f:
            f.write(f"{ts} | {severity} | {code} | {message}\n")
        colour, reset = (COLOURS[severity], RESET) if sys.stdout.isatty() else ("", "")
        print(f"  {colour}[ALERT] {severity:<8} {code}{reset} - {message}")

    def update_conditions(self, conditions):
        current = {code: sev for sev, code, _ in conditions}
        for sev, code, msg in conditions:
            if self.active.get(code) != sev:  # new, or severity changed
                self.emit(sev, code, msg)
        for code in list(self.active):
            if code not in current:
                self.emit("INFO", code, "RESOLVED: condition cleared")
        self.active = current

    def log_events(self, events):
        crit = [e for e in events if e["level"] == "CRITICAL"]
        err = [e for e in events if e["level"] == "ERROR"]
        if crit:
            self.emit("CRITICAL", "LOG_CRITICAL", f"{len(crit)} new CRITICAL log line(s); latest: {crit[-1]['message']}")
        if err:
            self.emit("ERROR", "LOG_ERROR", f"{len(err)} new ERROR log line(s); latest: {err[-1]['message']}")


# ----------------------------------------------------------------- main loop
def status_line(snap):
    p, fr = snap["process"], snap["freshness"]
    pid = p["pid"] if p["pid"] else "-"
    cpu = f"{snap['cpu']:.1f}%" if snap["cpu"] is not None else "n/a"
    mem = f"{snap['mem']:.1f} MB" if snap["mem"] is not None else "n/a"
    age = f"{fr['age']:.0f}s" if fr["age"] is not None else "n/a"
    c = snap["log"]["counts"]
    return (f"[{snap['time']:%H:%M:%S}] {p['state'].upper():<11} PID {pid!s:<6} CPU {cpu:<7} "
            f"MEM {mem:<10} log-age {age:<5} new: ERR={c['ERROR']} CRIT={c['CRITICAL']}")


def run(cfg):
    alerts = AlertManager(cfg.alert_file)
    offset = 0
    print(f"Monitoring (every {cfg.interval:g}s). Alerts -> {cfg.alert_file}. Ctrl+C to stop.")
    while True:
        snap = take_snapshot(cfg, offset)
        offset = snap["log"]["end_offset"]
        conditions = evaluate(snap, cfg)
        print(status_line(snap))
        alerts.update_conditions(conditions)
        alerts.log_events(snap["log"]["recent_events"])
        if cfg.once:
            return worst_severity(conditions, snap["log"]["recent_events"])
        time.sleep(max(0.0, cfg.interval - 1.0))  # CPU sampling already took ~1s


def main():
    cfg = parse_config()
    try:
        result = run(cfg)
        return {0: 0, 1: 1, 2: 1, 3: 2}[result] if cfg.once else 0
    except KeyboardInterrupt:
        print("\nMonitor stopped.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
