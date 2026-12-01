#!/usr/bin/env python3
"""
Health report: one snapshot of the whole system, printed and saved to reports/.
Run:  python3 monitoring/health_report.py
Uses the same checks and thresholds as monitor.py (shared via import).
Exit code: 0 HEALTHY, 1 DEGRADED, 2 CRITICAL.
"""
import sys
from datetime import datetime

from log_analyser import LEVELS
from monitor import evaluate, parse_config, take_snapshot, worst_severity

OVERALL = {0: "HEALTHY", 1: "DEGRADED", 2: "DEGRADED", 3: "CRITICAL"}


def tail_lines(path, n):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return [line.rstrip() for line in f.readlines()[-n:]]
    except FileNotFoundError:
        return []


def build_report(cfg):
    snap = take_snapshot(cfg, 0)  # analyse the whole log
    conditions = evaluate(snap, cfg)
    recent = snap["log"]["recent_events"]
    overall = OVERALL[worst_severity(conditions, recent)]
    p, fr, st, counts = snap["process"], snap["freshness"], snap["status"] or {}, snap["log"]["counts"]

    cpu = (f"{snap['cpu']:.1f} %  (warn {cfg.cpu_warn:.0f} / crit {cfg.cpu_crit:.0f})"
           if snap["cpu"] is not None else "n/a (process not running)")
    mem = (f"{snap['mem']:.1f} MB  (warn {cfg.mem_warn_mb:.0f} / crit {cfg.mem_crit_mb:.0f})"
           if snap["mem"] is not None else "n/a (process not running)")
    age = (f"{fr['age']:.0f} s ago  (stale after {cfg.stale_after:.0f} s)"
           if fr["age"] is not None else "log file missing")

    lines = ["=" * 62, " TRADING SYSTEM HEALTH REPORT (simulation)",
             f" Generated: {snap['time']:%Y-%m-%d %H:%M:%S}", "=" * 62,
             f"OVERALL STATUS   : {overall}", "",
             f"Process          : {p['state'].upper()}" + (f" (PID {p['pid']})" if p["pid"] else ""),
             f"Simulator mode   : {st.get('mode', 'unknown')}",
             f"CPU usage        : {cpu}",
             f"Memory (RSS)     : {mem}",
             f"Last log write   : {age}",
             f"Ticks / orders   : {st.get('ticks', 'n/a')} / {st.get('orders', 'n/a')}",
             f"Status file time : {st.get('updated_at', 'n/a')}", "",
             "Log level counts (whole file): " + ", ".join(f"{l}={counts[l]}" for l in LEVELS),
             f"ERROR/CRITICAL in last {cfg.error_window / 60:.0f} min: {len(recent)}"]
    for e in recent[-5:]:
        lines.append(f"    {e['time']}  {e['level']:<9}{e['message']}")
    lines += ["", "Active conditions:"]
    lines += [f"    {s:<9}{c:<13}{m}" for s, c, m in conditions] or ["    none"]
    lines += ["", "Last 5 alerts (alerts.log):"]
    lines += [f"    {a}" for a in tail_lines(cfg.alert_file, 5)] or ["    none"]
    lines.append("=" * 62)
    return "\n".join(lines), overall


def main():
    cfg = parse_config(description="Generate a system health report.")
    text, overall = build_report(cfg)
    print(text)
    cfg.report_dir.mkdir(parents=True, exist_ok=True)
    out = cfg.report_dir / f"health_report_{datetime.now():%Y%m%d_%H%M%S}.txt"
    out.write_text(text + "\n", encoding="utf-8")
    print(f"\nSaved to {out}")
    return {"HEALTHY": 0, "DEGRADED": 1, "CRITICAL": 2}[overall]


if __name__ == "__main__":
    sys.exit(main())
