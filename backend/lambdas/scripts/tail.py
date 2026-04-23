"""
Fraud Analytics Pipeline — Live Log Tail
=========================================
Tails CloudWatch logs across all Lambdas in pipeline order.
Optionally filter by alert_id or any keyword.

Usage:
    python tail.py                        # all logs
    python tail.py A-0001                 # filter by alert_id
    python tail.py A-0001 --interval 3   # poll every 3 seconds (default: 5)

Press Ctrl+C to stop.
"""

import subprocess
import sys
import time
import argparse

REGION = "ap-south-1"

# Pipeline order — L7 only fires on regional calls (between L2 and L5)
PIPELINE = [
    ("L1", "start-transcription-fraud-analysis",  "Start Transcription"),
    ("L2", "enhance-and-save-fraud-analysis",      "Enhance & Save"),
    ("L7", "regional-analysis-fraud-analysis",     "Regional Analysis (Gemini)"),
    ("L5", "call-analysis-fraud-analysis",         "Fraud Analysis"),
    ("L6", "compliance-check-fraud-analysis",      "Compliance Check"),
]

# ANSI
RESET  = "\033[0m"
BOLD   = "\033[1m"
DIM    = "\033[2m"

STAGE_COLOURS = {
    "L1": "\033[96m",   # bright cyan
    "L2": "\033[93m",   # bright yellow
    "L7": "\033[94m",   # bright blue
    "L5": "\033[92m",   # bright green
    "L6": "\033[95m",   # bright magenta
}


def fetch_new_events(log_group, since_ms, cw_pattern=None):
    """Fetch log events newer than since_ms. Returns (events, latest_ts)."""
    cmd = (
        'aws logs filter-log-events '
        f'--log-group-name "{log_group}" '
        f'--start-time {since_ms + 1} '
        f'--region {REGION} '
        '--query "events[].[timestamp,message]" '
        '--output text'
    )
    if cw_pattern:
        cmd += f' --filter-pattern "{cw_pattern}"'

    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if result.returncode != 0:
        return [], since_ms

    output = result.stdout.strip()
    if not output:
        return [], since_ms

    events = []
    latest_ts = since_ms
    for line in output.splitlines():
        parts = line.split("\t", 1)
        if len(parts) == 2:
            try:
                ts  = int(parts[0])
                msg = parts[1].rstrip()
                events.append((ts, msg))
                if ts > latest_ts:
                    latest_ts = ts
            except ValueError:
                pass

    events.sort(key=lambda x: x[0])
    return events, latest_ts


def fmt_time(ts_ms):
    return time.strftime("%H:%M:%S", time.localtime(ts_ms / 1000))


def is_noise(msg):
    """Skip AWS boilerplate unless it carries info."""
    return any(msg.startswith(p) for p in ("START RequestId", "END RequestId", "REPORT RequestId"))


def print_stage_header(label, title):
    colour = STAGE_COLOURS.get(label, "")
    bar = "─" * 60
    print(f"\n{colour}{BOLD}┌{bar}┐")
    print(f"│  {label}: {title:<54}│")
    print(f"└{bar}┘{RESET}")


def print_log_line(label, ts_ms, msg):
    colour = STAGE_COLOURS.get(label, "")
    print(f"  {DIM}{fmt_time(ts_ms)}{RESET}  {colour}{msg}{RESET}")


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("filter", nargs="?", default=None)
    parser.add_argument("--interval", type=float, default=5)
    args = parser.parse_args()

    filter_text = args.filter
    interval    = args.interval
    cw_pattern  = f'"{filter_text}"' if filter_text else None

    now_ms = int(time.time() * 1000) - 3000
    since  = {label: now_ms for label, _, _ in PIPELINE}
    # Track which stages have printed their header already this session
    header_printed = {label: False for label, _, _ in PIPELINE}

    print(f"\n{BOLD}  Fraud Analytics Pipeline — Live Tail{RESET}")
    print(f"  Region  : {REGION}")
    if filter_text:
        print(f"  Filter  : {BOLD}{filter_text}{RESET}")
    print(f"  Interval: {interval}s  |  Ctrl+C to stop")
    print(f"\n{DIM}  Pipeline order: L1 → L2 → L7 (regional) → L5 → L6{RESET}")

    # Build ordered map for display — collect all new events then print in pipeline order
    try:
        dots = 0
        while True:
            # 1. Fetch new events from all lambdas
            bucket = {}   # label -> list of (ts, msg)
            for label, name, _ in PIPELINE:
                log_group = f"/aws/lambda/{name}"
                events, latest = fetch_new_events(log_group, since[label], cw_pattern)
                since[label] = latest
                filtered = [
                    (ts, msg) for ts, msg in events
                    if not is_noise(msg)
                    and (not filter_text or filter_text.lower() in msg.lower())
                ]
                if filtered:
                    bucket[label] = filtered

            # 2. Print in pipeline order
            printed_any = False
            for label, _, title in PIPELINE:
                if label not in bucket:
                    continue
                if not header_printed[label]:
                    print_stage_header(label, title)
                    header_printed[label] = True
                for ts, msg in bucket[label]:
                    print_log_line(label, ts, msg)
                printed_any = True

            # 3. Heartbeat dots when idle
            if not printed_any:
                dots += 1
                print(f"{DIM}.{RESET}", end="", flush=True)
                # Reset headers after 60s of silence — ready for next file
                if dots >= int(60 / interval):
                    dots = 0
                    header_printed = {label: False for label, _, _ in PIPELINE}
                    print()  # newline after dots
            else:
                dots = 0

            time.sleep(interval)

    except KeyboardInterrupt:
        print(f"\n\n{DIM}  Stopped.{RESET}\n")


if __name__ == "__main__":
    main()
