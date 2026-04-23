"""
Fraud Analytics Pipeline — Log Viewer
======================================
Shows the latest CloudWatch logs for pipeline Lambdas.

Usage:
    python logs.py              # interactive — pick lambdas and time range
    python logs.py L2           # logs from Lambda 2 only (default: past 1 hour)
    python logs.py L2 L5        # logs from Lambda 2 and 5
    python logs.py --hours 4    # override time window (default: 1)
"""

import argparse
import subprocess
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

REGION = "ap-south-1"

LAMBDAS = {
    "L1":  "start-transcription-fraud-analysis",
    "L2":  "enhance-and-save-fraud-analysis",
    "L2b": "gemini-transcription-fraud-analysis",
    "L3":  "receive-and-upload-fraud-analysis",
    "L4":  "get-results-fraud-analysis",
    "L5":  "call-analysis-fraud-analysis",
    "L6":  "compliance-check-fraud-analysis",
    "L7":  "regional-analysis-fraud-analysis",
    "L8":  "generate-presigned-url-fraud-analysis",
    "L9":  "get-full-fraud-analysis",
    "L10": "get-list-fraud-analysis",
}


def get_logs(lambda_key, lambda_name, hours):
    log_group = f"/aws/lambda/{lambda_name}"
    start_time = int(time.time() * 1000) - (hours * 60 * 60 * 1000)

    print(f"\n{'=' * 70}")
    print(f"  {lambda_key}: {lambda_name}")
    print(f"  Log group: {log_group}")
    print(f"{'=' * 70}")

    cmd = (
        'aws logs filter-log-events '
        f'--log-group-name "{log_group}" '
        f'--start-time {start_time} '
        f'--region {REGION} '
        '--query "events[].message" '
        '--output text'
    )

    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

    if result.returncode != 0:
        error = result.stderr.strip()
        if "ResourceNotFoundException" in error:
            print("  No log group found (Lambda may not have been invoked yet)")
        else:
            print(f"  Error: {error[:200]}")
        return

    logs = result.stdout.strip()
    if not logs:
        print(f"  No logs in the past {hours} hour(s)")
    else:
        print(logs)


def interactive_select():
    """Interactive menu when no CLI args are given."""
    print("=" * 55)
    print("  Fraud Analytics — Log Viewer")
    print("=" * 55)
    print()
    print("  Available Lambdas:")
    for key in LAMBDAS:
        print(f"    {key:<5} {LAMBDAS[key]}")
    print()
    print("  Options:")
    print("    a             — all lambdas")
    print("    L2,L5,L6      — specific (comma-separated)")
    print("    q             — quit")
    print()

    choice = input("  Select: ").strip()
    if choice.lower() == "q":
        return None

    if choice.lower() == "a":
        return dict(LAMBDAS)

    targets = {}
    for part in choice.split(","):
        key = part.strip().upper()
        if key == "L2B":
            key = "L2b"
        if key in LAMBDAS:
            targets[key] = LAMBDAS[key]
        else:
            print(f"  Unknown: {part.strip()}")
            print(f"  Valid keys: {', '.join(LAMBDAS.keys())}")
            return None

    return targets if targets else None


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("labels", nargs="*", default=[])
    parser.add_argument("--hours", type=float, default=1)
    args = parser.parse_args()

    hours = args.hours

    if args.labels:
        targets = {}
        for key in args.labels:
            key_upper = key.upper()
            if key_upper == "L2B":
                key_upper = "L2b"
            if key_upper in LAMBDAS:
                targets[key_upper] = LAMBDAS[key_upper]
            else:
                print(f"  Unknown lambda key: {key}")
                print(f"  Valid keys: {', '.join(LAMBDAS.keys())}")
                return
    else:
        # Interactive mode
        targets = interactive_select()
        if targets is None:
            print("  Exiting.")
            return

        # Ask for time range
        raw = input("\n  Hours to look back [1]: ").strip()
        if raw:
            try:
                hours = float(raw)
            except ValueError:
                print("  Invalid number, using default (1 hour).")
                hours = 1

    print(f"\n  Fetching CloudWatch logs (past {hours}h) — {REGION}")
    print(f"  Lambdas: {', '.join(targets.keys())}")

    for key, name in targets.items():
        get_logs(key, name, hours)

    print(f"\n{'=' * 70}")
    print("  Done")
    print(f"{'=' * 70}")


if __name__ == "__main__":
    main()
