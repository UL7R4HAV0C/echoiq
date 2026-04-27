"""
Batch Upload Recordings
=======================
Reads all audio files from recordings/ and metadata from docs/alert_json/,
checks every recording has an alert_id, then uploads via presigned URL.

Run from project root:
    python scripts/batch_upload.py

Flow per file:
  1. GET /presigned-url  → presigned S3 PUT URL
  2. PUT audio bytes     → file lands in audio/ prefix, pipeline starts
  3. boto3 put_object    → metadata JSON saved to metadata/ prefix
"""

import json
import os
import sys
import time
import boto3
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

# ── Config ────────────────────────────────────────────────────────────────────
UPLOAD_API_BASE = "https://abcde12345.execute-api.ap-south-1.amazonaws.com/prod"
UPLOAD_API_KEY  = "REDACTED_API_GATEWAY_KEY"
S3_BUCKET       = "cn-fraud-analysis"
REGION          = "ap-south-1"
METADATA_PREFIX = "metadata/"
SUPPORTED_EXT   = (".mp3", ".mp4", ".m4a", ".wav", ".flac")

BATCH_SIZE      = 3
BATCH_WAIT_SECS = 15 * 60   # 15 minutes

BASE_DIR       = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORDINGS_DIR = os.path.join(BASE_DIR, "backend", "data", "recordings")
ALERT_JSON_DIR = os.path.join(BASE_DIR, "backend", "data", "metadata")

s3 = boto3.client("s3", region_name=REGION)

CONTENT_TYPES = {
    "mp3": "audio/mpeg",
    "mp4": "audio/mp4",
    "m4a": "audio/mp4",
    "wav": "audio/wav",
    "flac": "audio/flac",
}


# ── Scan & match ──────────────────────────────────────────────────────────────

def load_metadata_map():
    """Build dict: recording_stem -> metadata fields (including alert_id)."""
    mapping = {}
    if not os.path.isdir(ALERT_JSON_DIR):
        print(f"  WARNING: alert_json folder not found: {ALERT_JSON_DIR}")
        return mapping

    for fname in os.listdir(ALERT_JSON_DIR):
        if not fname.endswith(".json") or "__" not in fname:
            continue
        stem = fname.split("__", 1)[1].rsplit(".json", 1)[0]
        with open(os.path.join(ALERT_JSON_DIR, fname), "r", encoding="utf-8") as f:
            data = json.load(f)
        if "alert_id" not in data:
            print(f"  WARNING: no alert_id in {fname} (skipping)")
            continue
        mapping[stem] = data

    return mapping


def scan_recordings():
    """Return top-level audio files only (skip subfolders)."""
    return sorted(
        f for f in os.listdir(RECORDINGS_DIR)
        if os.path.isfile(os.path.join(RECORDINGS_DIR, f))
        and f.lower().endswith(SUPPORTED_EXT)
    )


# ── Presigned URL upload ──────────────────────────────────────────────────────

def get_presigned_url(alert_id, filename):
    url = f"{UPLOAD_API_BASE}/presigned-url?alert_id={alert_id}&filename={filename}"
    req = Request(url, headers={"x-api-key": UPLOAD_API_KEY}, method="GET")
    try:
        with urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if not data.get("success"):
            print(f"    FAILED: {data.get('error_code')}: {data.get('error_message')}")
            return None
        return data
    except HTTPError as e:
        print(f"    FAILED: HTTP {e.code} — {e.read().decode('utf-8', errors='replace')[:200]}")
        return None
    except URLError as e:
        print(f"    FAILED: {str(e)}")
        return None


def put_to_presigned_url(presigned_url, content_type, file_path):
    with open(file_path, "rb") as f:
        file_bytes = f.read()
    size_mb = len(file_bytes) / (1024 * 1024)
    print(f"    Size: {size_mb:.1f} MB")
    req = Request(
        presigned_url,
        data=file_bytes,
        headers={"Content-Type": content_type},
        method="PUT",
    )
    try:
        with urlopen(req, timeout=300) as resp:
            return resp.status == 200
    except HTTPError as e:
        print(f"    FAILED: HTTP {e.code} — {e.read().decode('utf-8', errors='replace')[:200]}")
        return False
    except URLError as e:
        print(f"    FAILED: {str(e)}")
        return False


# ── Metadata ──────────────────────────────────────────────────────────────────

def save_metadata(alert_id, recording_stem, metadata):
    key = f"{METADATA_PREFIX}{alert_id}__{recording_stem}.json"
    try:
        s3.put_object(
            Bucket=S3_BUCKET,
            Key=key,
            Body=json.dumps(metadata, ensure_ascii=False),
            ContentType="application/json",
        )
        print(f"    Metadata saved: {key}")
    except Exception as e:
        print(f"    WARNING: metadata save failed: {str(e)}")


# ── Upload one file ───────────────────────────────────────────────────────────

def upload_one(filename, metadata):
    alert_id       = metadata["alert_id"]
    recording_stem = os.path.splitext(filename)[0]
    file_path      = os.path.join(RECORDINGS_DIR, filename)
    ext            = filename.rsplit(".", 1)[-1].lower()
    content_type   = CONTENT_TYPES.get(ext, "audio/mpeg")

    print(f"\n  ── [{alert_id}] {filename} ──")

    print("  1. GET presigned-url...")
    data = get_presigned_url(alert_id, filename)
    if not data:
        return False
    print(f"     S3 key: {data['s3_key']}")

    print("  2. PUT audio to S3...")
    if not put_to_presigned_url(data["presigned_url"], content_type, file_path):
        return False
    print("     OK — pipeline started")

    print("  3. Save metadata...")
    save_metadata(alert_id, recording_stem, metadata)

    return True


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("  Batch Upload — Fraud Analytics")
    print("=" * 60)

    recordings   = scan_recordings()
    metadata_map = load_metadata_map()

    if not recordings:
        print(f"\n  No audio files found in: {RECORDINGS_DIR}")
        return

    ready    = [(f, metadata_map[os.path.splitext(f)[0]])
                for f in recordings if os.path.splitext(f)[0] in metadata_map]
    no_match = [f for f in recordings if os.path.splitext(f)[0] not in metadata_map]

    print(f"\n  Recordings found:       {len(recordings)}")
    print(f"  With alert_id (ready):  {len(ready)}")
    print(f"  Missing alert_id:       {len(no_match)}")

    if no_match:
        print("\n  NO ALERT_ID — will be skipped:")
        for f in no_match:
            print(f"    {f}")

    if not ready:
        print("\n  Nothing to upload.")
        return

    # ── File selection ────────────────────────────────────────────────────────
    print("\n  Available files (enter numbers to select, or 'a' for all):\n")
    for i, (fname, meta) in enumerate(ready, 1):
        size_mb = os.path.getsize(os.path.join(RECORDINGS_DIR, fname)) / (1024 * 1024)
        print(f"    {i:2}.  [{meta['alert_id']}]  {fname}  ({size_mb:.1f} MB)")

    print()
    raw = input("  Select (e.g. 1,3,5  or  a): ").strip().lower()

    if raw == "a":
        selected = ready
    else:
        try:
            indices = [int(x.strip()) - 1 for x in raw.split(",")]
            selected = [ready[i] for i in indices if 0 <= i < len(ready)]
        except ValueError:
            print("  Invalid input. Cancelled.")
            return

    if not selected:
        print("  Nothing selected.")
        return

    print(f"\n  Will upload ({len(selected)} file{'s' if len(selected) != 1 else ''}):")
    for fname, meta in selected:
        size_mb = os.path.getsize(os.path.join(RECORDINGS_DIR, fname)) / (1024 * 1024)
        print(f"    [{meta['alert_id']}]  {fname}  ({size_mb:.1f} MB)")

    print()
    if input("  Proceed? (y/n): ").strip().lower() != "y":
        print("  Cancelled.")
        return

    passed, failed = 0, 0
    batches = [selected[i:i + BATCH_SIZE] for i in range(0, len(selected), BATCH_SIZE)]
    total_batches = len(batches)

    for batch_num, batch in enumerate(batches, 1):
        print(f"\n{'=' * 60}")
        print(f"  Batch {batch_num} of {total_batches}  ({len(batch)} files)")
        print(f"{'=' * 60}")

        for fname, metadata in batch:
            if upload_one(fname, metadata):
                passed += 1
            else:
                failed += 1

        if batch_num < total_batches:
            print(f"\n  Batch {batch_num} done. Waiting 15 minutes before next batch...")
            for remaining in range(BATCH_WAIT_SECS, 0, -60):
                mins = remaining // 60
                print(f"    {mins} min remaining...", end="\r")
                time.sleep(60)
            print()

    print(f"\n{'=' * 60}")
    print(f"  Done.  Passed: {passed}  Failed: {failed}  Skipped: {len(no_match)}")
    if no_match:
        print("  Add metadata JSON to docs/alert_json/ for skipped recordings.")
    print("=" * 60)

    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
