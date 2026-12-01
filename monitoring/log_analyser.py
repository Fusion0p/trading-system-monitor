#!/usr/bin/env python3
"""
Log analyser: parses simulator.log, counts levels, extracts ERROR/CRITICAL events.

Used two ways:
  * imported by monitor.py / health_report.py  -> analyse_file()
  * run directly for a manual summary:  python3 monitoring/log_analyser.py
Exit code: 0 = no errors, 1 = ERROR found, 2 = CRITICAL found.
"""
import argparse
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LEVELS = ["INFO", "WARNING", "ERROR", "CRITICAL"]
LINE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) \| (INFO|WARNING|ERROR|CRITICAL) \| (.*)$")


def parse_line(line):
    """Return (datetime, level, message) or None if the line is not a normal log line."""
    m = LINE_RE.match(line.rstrip("\n"))
    if not m:
        return None
    return datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"), m.group(2), m.group(3)


def analyse_file(path, start_offset=0):
    """
    Read the log from byte `start_offset`. Returns a dict with level counts, the
    ERROR/CRITICAL events, and `end_offset` so a caller can continue where it stopped
    (this is how the monitor reads only NEW lines, like `tail -f`).
    """
    path = Path(path)
    result = {"exists": path.exists(), "counts": {lvl: 0 for lvl in LEVELS},
              "events": [], "unparsed": 0, "end_offset": 0, "last_time": None}
    if not path.exists():
        return result
    if start_offset > path.stat().st_size:  # file was truncated/rotated: start over
        start_offset = 0
    offset = start_offset
    with open(path, "rb") as f:
        f.seek(start_offset)
        for raw in f:
            if not raw.endswith(b"\n"):  # half-written last line: pick it up next time
                break
            offset += len(raw)
            parsed = parse_line(raw.decode("utf-8", "replace"))
            if parsed is None:
                result["unparsed"] += 1
                continue
            ts, level, msg = parsed
            result["counts"][level] += 1
            result["last_time"] = ts
            if level in ("ERROR", "CRITICAL"):
                result["events"].append({"time": ts, "level": level, "message": msg})
    result["end_offset"] = offset
    return result


def pattern_of(message):
    """Replace numbers so 'ORDER_REJECTED id=12' and 'id=57' count as the same problem."""
    return re.sub(r"\d+(\.\d+)?", "N", message)


def main():
    p = argparse.ArgumentParser(description="Summarise a simulator log file.")
    p.add_argument("logfile", nargs="?", type=Path, default=PROJECT_ROOT / "trading_app/logs/simulator.log")
    p.add_argument("--show", type=int, default=10, help="how many recent ERROR/CRITICAL lines to show")
    args = p.parse_args()

    r = analyse_file(args.logfile)
    if not r["exists"]:
        print(f"Log file not found: {args.logfile}")
        return 2
    total = sum(r["counts"].values())
    bad = r["counts"]["ERROR"] + r["counts"]["CRITICAL"]

    print(f"Log file : {args.logfile}")
    print(f"Lines    : {total} parsed, {r['unparsed']} unparsed (e.g. traceback lines)")
    print(f"Last log : {r['last_time']}")
    print("\nLevel counts")
    for lvl in LEVELS:
        print(f"  {lvl:<9}{r['counts'][lvl]:>7}")
    if total:
        print(f"  ERROR+CRITICAL rate: {100 * bad / total:.2f}% of lines")

    if r["events"]:
        print("\nMost frequent ERROR/CRITICAL patterns")
        common = Counter((e["level"], pattern_of(e["message"])) for e in r["events"]).most_common(5)
        for (lvl, pat), n in common:
            print(f"  {n:>4}x  {lvl:<9}{pat}")
        print(f"\nLast {min(args.show, len(r['events']))} ERROR/CRITICAL events")
        for e in r["events"][-args.show:]:
            print(f"  {e['time']}  {e['level']:<9}{e['message']}")
    else:
        print("\nNo ERROR or CRITICAL events found.")

    if r["counts"]["CRITICAL"]:
        return 2
    return 1 if r["counts"]["ERROR"] else 0


if __name__ == "__main__":
    sys.exit(main())
