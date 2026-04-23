"""
Test Upload — Direct S3 Upload
===============================
Uploads audio files directly to S3 with alert_id__filename key format.
S3 event trigger will automatically start the transcription pipeline.

Usage:  python test_upload.py
"""

import os
import boto3

REGION = "ap-south-1"
BUCKET = "cn-fraud-analysis"
S3_PREFIX = "audio/"
RECORDINGS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data", "recordings",
)

UPLOADS = [
    ("OUT-2026-01-27-001.mp3", "EFM-9905-1", None),  # Verify High-Value UPI Transaction - Customer Cooperation
    ("OUT-2026-01-27-009.mp4", "EFM-9906-1", None),  # Suspected Mule Account - Coached Responses
    ("OUT-2026-01-27-003.mp4", "EFM-9909-2", None),  # Impossible Travel Pattern - Advanced Fraud Verification
    ("INC-2026-01-27-007.mp3", "EFM-9915-1", None),  # Elder Scam Victim: Tech Support Fraud Recovery
    ("INC-2026-01-27-006.mp3", "EFM-9913-1", None),  # Aggressive Customer - Suspected Friendly Fraud (Marathi)
]

s3 = boto3.client("s3", region_name=REGION)


def get_content_type(filename):
    ext = filename.lower().rsplit(".", 1)[-1]
    return {
        "mp3": "audio/mpeg",
        "wav": "audio/wav",
        "mp4": "audio/mp4",
        "m4a": "audio/mp4",
        "flac": "audio/flac",
        "aac": "audio/aac",
    }.get(ext, "audio/mpeg")


def upload(source_name, alert_id, target_name=None):
    file_path = os.path.join(RECORDINGS_DIR, source_name)
    if not os.path.isfile(file_path):
        raise FileNotFoundError(f"Recording not found: {file_path}")

    upload_name = target_name or os.path.basename(source_name)
    s3_key = f"{S3_PREFIX}{alert_id}__{upload_name}"
    content_type = get_content_type(upload_name)
    size_mb = os.path.getsize(file_path) / (1024 * 1024)

    print(f"  Source:     {source_name}")
    print(f"  Upload As:  {upload_name}")
    print(f"  Size:       {size_mb:.2f} MB")
    print(f"  Alert ID:   {alert_id}")
    print(f"  S3 Key:     s3://{BUCKET}/{s3_key}")

    s3.upload_file(
        file_path,
        BUCKET,
        s3_key,
        ExtraArgs={"ContentType": content_type},
    )
    print("  Done.")


def print_menu():
    print("=" * 55)
    print("  Available recordings:")
    print("=" * 55)
    for i, (source_name, alert_id, _) in enumerate(UPLOADS, 1):
        exists = os.path.isfile(os.path.join(RECORDINGS_DIR, source_name))
        status = "" if exists else "  [FILE NOT FOUND]"
        print(f"  {i}. [{alert_id}] {source_name}{status}")
    print()
    print("  Options:")
    print("    a        — upload all")
    print("    1,3,5    — upload specific numbers (comma-separated)")
    print("    q        — quit")
    print()


def main():
    print_menu()

    choice = input("  Select: ").strip().lower()

    if choice == "q":
        print("  Exiting.")
        return

    if choice == "a":
        selected = list(range(len(UPLOADS)))
    else:
        selected = []
        for part in choice.split(","):
            part = part.strip()
            if part.isdigit():
                idx = int(part) - 1
                if 0 <= idx < len(UPLOADS):
                    selected.append(idx)
                else:
                    print(f"  Skipping {part} — out of range.")
            else:
                print(f"  Skipping '{part}' — not a valid number.")

    if not selected:
        print("  Nothing selected. Exiting.")
        return

    print()
    print(f"  Uploading {len(selected)} file(s) to s3://{BUCKET}/{S3_PREFIX}")
    print()

    passed = 0
    failed = 0

    for idx in selected:
        source_name, alert_id, target_name = UPLOADS[idx]
        print(f"[{passed + failed + 1}/{len(selected)}] {alert_id}")
        try:
            upload(source_name, alert_id, target_name)
            passed += 1
        except Exception as e:
            print(f"  FAILED: {e}")
            failed += 1
        print()

    print("=" * 55)
    print(f"  Done. Uploaded: {passed}  Failed: {failed}")
    print("=" * 55)


if __name__ == "__main__":
    main()
