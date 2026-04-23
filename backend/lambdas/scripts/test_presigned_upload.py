"""
Test Presigned URL Upload (Interactive)
========================================
Tests the full presigned URL flow:
  1. GET /presigned-url → receives presigned S3 PUT URL
  2. PUT raw file bytes to that URL → file lands in S3
  3. Pipeline starts automatically (L1 → L2 → L5/L6)

Usage:  python scripts/test_presigned_upload.py
"""

import os
import sys
import json
import glob
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

# Fix Windows console encoding
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

# ============================================================
# CONFIGURATION
# ============================================================
API_BASE = "https://abcde12345.execute-api.ap-south-1.amazonaws.com/prod"
API_KEY = "REDACTED_API_GATEWAY_KEY"
SUPPORTED_EXTENSIONS = (".mp3", ".mp4", ".m4a", ".wav", ".flac")

RECORDINGS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data", "recordings",
)


# ============================================================
# HELPERS
# ============================================================

def discover_files(base_dir):
    """Recursively find all audio files under the recordings directory."""
    files = []
    for root, _, filenames in os.walk(base_dir):
        for f in filenames:
            if f.lower().endswith(SUPPORTED_EXTENSIONS):
                full = os.path.join(root, f)
                rel = os.path.relpath(full, base_dir)
                files.append((rel, full))
    files.sort()
    return files


def get_presigned_url(alert_id, filename):
    """Step 1: Get a presigned S3 PUT URL from the API."""
    url = f"{API_BASE}/presigned-url?alert_id={alert_id}&filename={filename}"
    print(f"    Request:  GET {url}")

    req = Request(url, headers={"x-api-key": API_KEY}, method="GET")

    try:
        with urlopen(req, timeout=30) as resp:
            status = resp.status
            body = resp.read().decode("utf-8")

        data = json.loads(body)
        print(f"    Response: HTTP {status}")
        print(f"    Body:     {json.dumps(data, indent=14)}")

        if not data.get("success"):
            print(f"\n    RESULT: FAILED — {data.get('error_code')}: {data.get('error_message')}")
            return None

        return data

    except HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        print(f"    Response: HTTP {e.code}")
        try:
            data = json.loads(body)
            print(f"    Body:     {json.dumps(data, indent=14)}")
        except json.JSONDecodeError:
            print(f"    Body:     {body[:500]}")
        return None

    except URLError as e:
        print(f"    Response: CONNECTION ERROR — {str(e)}")
        return None


def upload_to_presigned_url(presigned_url, content_type, file_path):
    """Step 2: PUT raw file bytes directly to S3 using the presigned URL."""
    file_size = os.path.getsize(file_path)
    print(f"    File:     {file_path}")
    print(f"    Size:     {file_size / (1024*1024):.2f} MB ({file_size:,} bytes)")
    print(f"    Request:  PUT {presigned_url[:80]}...")
    print(f"    Headers:  Content-Type: {content_type}")

    with open(file_path, "rb") as f:
        file_bytes = f.read()

    req = Request(
        presigned_url,
        data=file_bytes,
        headers={"Content-Type": content_type},
        method="PUT"
    )

    try:
        with urlopen(req, timeout=300) as resp:
            status = resp.status
            headers = dict(resp.headers)
            body = resp.read().decode("utf-8", errors="replace")

        print(f"    Response: HTTP {status}")
        print(f"    ETag:     {headers.get('ETag', 'N/A')}")
        print(f"    x-amz-id: {headers.get('x-amz-request-id', 'N/A')}")
        if body.strip():
            print(f"    Body:     {body[:300]}")

        return status == 200

    except HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        print(f"    Response: HTTP {e.code}")
        print(f"    Body:     {body[:500]}")
        if e.code == 403:
            print("\n    HINT: 403 = presigned URL expired, Content-Type mismatch, or missing s3:PutObject")
        return False

    except URLError as e:
        print(f"    Response: CONNECTION ERROR — {str(e)}")
        return False


def upload_one(file_rel, file_full, alert_id):
    """Upload a single file using the presigned URL flow."""
    filename = os.path.basename(file_rel)

    print(f"\n{'─' * 60}")
    print(f"  [{alert_id}] {filename}")
    print(f"{'─' * 60}")

    # Step 1
    print("\n  Step 1: Get presigned URL")
    print(f"  {'.' * 40}")
    data = get_presigned_url(alert_id, filename)
    if not data:
        return False

    presigned_url = data["presigned_url"]
    content_type = data["content_type"]
    s3_key = data["s3_key"]
    expires_in = data["expires_in"]

    print(f"\n    S3 key:      {s3_key}")
    print(f"    Content-Type: {content_type}")
    print(f"    Expires in:   {expires_in}s")

    # Step 2
    print("\n  Step 2: Upload file to S3")
    print(f"  {'.' * 40}")
    ok = upload_to_presigned_url(presigned_url, content_type, file_full)

    if ok:
        print("\n  RESULT: SUCCESS — pipeline will start automatically")
    else:
        print("\n  RESULT: FAILED")

    return ok


# ============================================================
# INTERACTIVE MENU
# ============================================================

def main():
    files = discover_files(RECORDINGS_DIR)

    if not files:
        print(f"  No audio files found in: {RECORDINGS_DIR}")
        return

    print("=" * 60)
    print("  Presigned URL Upload — Select Files")
    print("=" * 60)
    print()

    for i, (rel, full) in enumerate(files, 1):
        size_mb = os.path.getsize(full) / (1024 * 1024)
        print(f"  {i:2d}. {rel}  ({size_mb:.1f} MB)")

    print()
    print("  Options:")
    print("    a        — upload all")
    print("    1,3,5    — upload specific numbers (comma-separated)")
    print("    q        — quit")
    print()

    choice = input("  Select files: ").strip().lower()

    if choice == "q":
        print("  Exiting.")
        return

    if choice == "a":
        selected = list(range(len(files)))
    else:
        selected = []
        for part in choice.split(","):
            part = part.strip()
            if part.isdigit():
                idx = int(part) - 1
                if 0 <= idx < len(files):
                    selected.append(idx)
                else:
                    print(f"  Invalid number: {part} (must be 1-{len(files)})")
                    return

    if not selected:
        print("  Nothing selected. Exiting.")
        return

    # Collect alert IDs for each selected file
    uploads = []
    print()
    for idx in selected:
        rel, full = files[idx]
        filename = os.path.basename(rel)
        default_id = os.path.splitext(filename)[0]
        alert_id = input(f"  Alert ID for {filename} [{default_id}]: ").strip()
        if not alert_id:
            alert_id = default_id
        uploads.append((rel, full, alert_id))

    # Confirm
    print()
    print("  Will upload:")
    for rel, _, alert_id in uploads:
        print(f"    [{alert_id}] {rel}")
    print()
    confirm = input("  Proceed? (y/n): ").strip().lower()
    if confirm != "y":
        print("  Cancelled.")
        return

    # Upload
    passed = 0
    failed = 0

    for rel, full, alert_id in uploads:
        ok = upload_one(rel, full, alert_id)
        if ok:
            passed += 1
        else:
            failed += 1

    print(f"\n{'=' * 60}")
    print(f"  Summary: {passed} passed, {failed} failed")
    print(f"{'=' * 60}")

    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
