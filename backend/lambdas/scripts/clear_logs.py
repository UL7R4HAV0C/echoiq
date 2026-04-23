"""
Clear CloudWatch Log Groups
============================
Deletes CloudWatch log groups for selected pipeline Lambdas.
Lambda recreates the log group fresh on next invocation.

Run from project root:
    python scripts/clear_logs.py
"""

import sys
import boto3
from botocore.exceptions import ClientError

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

REGION = "ap-south-1"

LAMBDAS = [
    ("L1",  "start-transcription-fraud-analysis"),
    ("L2",  "enhance-and-save-fraud-analysis"),
    ("L2b", "gemini-transcription-fraud-analysis"),
    ("L3",  "receive-and-upload-fraud-analysis"),
    ("L4",  "get-results-fraud-analysis"),
    ("L5",  "call-analysis-fraud-analysis"),
    ("L6",  "compliance-check-fraud-analysis"),
    ("L7",  "regional-analysis-fraud-analysis"),
    ("L8",  "generate-presigned-url-fraud-analysis"),
    ("L9",  "get-full-fraud-analysis"),
    ("L10", "get-list-fraud-analysis"),
]

logs_client = boto3.client("logs", region_name=REGION)


def main():
    print("=" * 55)
    print("  Clear CloudWatch Log Groups")
    print("=" * 55)
    print()
    print("  Available Lambdas:")
    for i, (label, fn) in enumerate(LAMBDAS, 1):
        print(f"    {i:2}. [{label:<4}] /aws/lambda/{fn}")
    print()
    print("  Options:")
    print("    a          — clear all log groups")
    print("    1,3,5      — clear specific (comma-separated numbers)")
    print("    L2,L5,L6   — clear specific (comma-separated labels)")
    print("    q          — quit")
    print()

    choice = input("  Select: ").strip()
    if choice.lower() == "q":
        print("  Exiting.")
        return

    if choice.lower() == "a":
        selected = list(LAMBDAS)
    else:
        selected = []
        label_map = {label.upper(): (label, fn) for label, fn in LAMBDAS}

        for part in choice.split(","):
            part = part.strip()
            if part.isdigit():
                idx = int(part) - 1
                if 0 <= idx < len(LAMBDAS):
                    selected.append(LAMBDAS[idx])
                else:
                    print(f"  Skipping {part} — out of range.")
            else:
                key = part.upper()
                if key == "L2B":
                    key = "L2b".upper()
                if key in label_map:
                    selected.append(label_map[key])
                else:
                    print(f"  Unknown: '{part}' — valid labels: {', '.join(l for l, _ in LAMBDAS)}")

    if not selected:
        print("  Nothing selected. Exiting.")
        return

    print(f"\n  {len(selected)} log group(s) will be deleted:\n")
    for label, fn in selected:
        print(f"    [{label:<4}] /aws/lambda/{fn}")

    print()
    confirm = input("  Proceed? (y/n): ").strip().lower()
    if confirm != "y":
        print("  Cancelled.")
        return

    print()
    deleted = 0
    skipped = 0
    failed = 0

    for label, fn in selected:
        log_group = f"/aws/lambda/{fn}"
        try:
            logs_client.delete_log_group(logGroupName=log_group)
            print(f"  \u2713 Deleted: [{label}] {log_group}")
            deleted += 1
        except ClientError as e:
            code = e.response["Error"]["Code"]
            if code == "ResourceNotFoundException":
                print(f"  - Skipped (does not exist): [{label}] {log_group}")
                skipped += 1
            else:
                print(f"  \u2717 Failed ({code}): [{label}] {log_group}")
                failed += 1

    print(f"\n{'=' * 55}")
    print(f"  Done.  Deleted: {deleted}  Skipped: {skipped}  Failed: {failed}")
    print("=" * 55)

    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
