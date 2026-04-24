"""
Download / Delete S3 Bucket Contents
======================================
Downloads or deletes objects from cn-fraud-analysis.

Usage:  python download_s3.py

Options:
  a        — download everything
  1,3      — download specific folders (comma-separated)
  f        — find and download all files matching a filename / alert_id
  d        — delete all files matching alert_id(s) across all prefixes
  q        — quit
"""

import os
import sys
import boto3
from botocore.exceptions import ClientError

# Fix Windows console encoding
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

REGION = "ap-south-1"
BUCKET = "echoiq-demo-bucket"

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DOWNLOAD_DIR = os.path.join(PROJECT_ROOT, "s3-download")

# All known S3 prefixes to search when using file mode
ALL_PREFIXES = [
    "audio", "audio_cleaned", "transcriptions", "voice_features",
    "dialect_demographics", "call_analysis", "metadata", "fusion",
]

s3 = boto3.client("s3", region_name=REGION)


def list_prefixes():
    """List top-level prefixes (folders) in the bucket."""
    response = s3.list_objects_v2(Bucket=BUCKET, Delimiter="/")
    prefixes = [cp["Prefix"].rstrip("/") for cp in response.get("CommonPrefixes", [])]
    root_objects = [
        obj["Key"] for obj in response.get("Contents", [])
        if "/" not in obj["Key"]
    ]
    return prefixes, root_objects


def list_all_objects(prefix=None):
    """List all objects in bucket, optionally filtered by prefix."""
    objects = []
    kwargs = {"Bucket": BUCKET}
    if prefix:
        kwargs["Prefix"] = prefix + "/"

    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(**kwargs):
        for obj in page.get("Contents", []):
            objects.append(obj)
    return objects



def download_object(key, download_dir):
    """Download a single S3 object, preserving folder structure."""
    local_path = os.path.join(download_dir, key.replace("/", os.sep))
    os.makedirs(os.path.dirname(local_path), exist_ok=True)

    if os.path.exists(local_path):
        response = s3.head_object(Bucket=BUCKET, Key=key)
        remote_size = response["ContentLength"]
        local_size = os.path.getsize(local_path)
        if local_size == remote_size:
            return "skipped"

    s3.download_file(BUCKET, key, local_path)
    return "downloaded"


def do_download(all_objects, download_dir):
    """Download a list of S3 objects and print progress."""
    total = len(all_objects)
    print()
    print(f"  Downloading {total} object(s) to: {download_dir}")
    print()

    downloaded = skipped = failed = 0

    for i, obj in enumerate(all_objects, 1):
        key = obj["Key"]
        size_mb = obj.get("Size", 0) / (1024 * 1024)
        print(f"  [{i}/{total}] {key} ({size_mb:.2f} MB)", end=" ... ", flush=True)
        try:
            result = download_object(key, download_dir)
            print(result)
            if result == "downloaded":
                downloaded += 1
            else:
                skipped += 1
        except Exception as e:
            print(f"FAILED: {e}")
            failed += 1

    print()
    print("=" * 55)
    print("  Done.")
    print(f"  Downloaded: {downloaded}  Skipped (already exists): {skipped}  Failed: {failed}")
    print(f"  Location:   {download_dir}")
    print("=" * 55)


def pick_folders(prefixes):
    """
    Ask the user which folders to search. Returns a list of prefix strings.
    Uses live S3 folders passed in.
    """
    print()
    print("  Which folders to search?")
    for i, prefix in enumerate(prefixes, 1):
        print(f"    {i}. {prefix}/")
    print("    a. all folders")
    print()
    choice = input("  Select folders (e.g. 1,3 or a): ").strip().lower()

    if choice == "a" or choice == "":
        return prefixes[:]

    selected = []
    for part in choice.split(","):
        part = part.strip()
        if part.isdigit():
            idx = int(part) - 1
            if 0 <= idx < len(prefixes):
                selected.append(prefixes[idx])
            else:
                print(f"  Skipping {part} — out of range.")
        else:
            print(f"  Skipping '{part}' — not a valid number.")

    return selected if selected else prefixes[:]


def find_objects_by_filename_in(filename, prefixes):
    """Search given prefixes for objects whose key contains `filename`."""
    matches = []
    filename_lower = filename.lower()
    for prefix in prefixes:
        for obj in list_all_objects(prefix):
            if filename_lower in obj["Key"].lower():
                matches.append(obj)
    return matches


def file_mode(download_dir, prefixes):
    """
    Search for files by filename / alert_id (comma-separated).
    User picks folders once, then all names are searched together.
    """
    print()
    print("  File mode — enter filename(s) or alert_id(s), comma-separated.")
    print("  Example: EFM-9905-1,EFM-9981-600")
    print()

    raw = input("  Filename(s) / alert_id(s): ").strip()
    if not raw:
        print("  Nothing entered.")
        return

    names = [n.strip() for n in raw.split(",") if n.strip()]
    if not names:
        print("  No valid names entered.")
        return

    folders = pick_folders(prefixes)
    print(f"\n  Searching for {len(names)} name(s) in: {', '.join(f+'/' for f in folders)} ...")
    print()

    all_matches = []
    seen_keys = set()

    for name in names:
        matches = find_objects_by_filename_in(name, folders)
        if not matches:
            print(f"  No files found matching '{name}'.")
            continue

        print(f"  '{name}' — {len(matches)} file(s):")
        for obj in matches:
            size_mb = obj.get("Size", 0) / (1024 * 1024)
            marker = "  (already queued)" if obj["Key"] in seen_keys else ""
            print(f"    {obj['Key']} ({size_mb:.2f} MB){marker}")
            if obj["Key"] not in seen_keys:
                all_matches.append(obj)
                seen_keys.add(obj["Key"])
        print()

    if not all_matches:
        print("  Nothing to download.")
        return

    print(f"  Total files to download: {len(all_matches)}")
    do_download(all_matches, download_dir)


def delete_by_alert_ids():
    """
    Delete all S3 objects matching one or more names across all prefixes.

    Accepts either:
      - alert_id   e.g. DEMO-MOCRMKJX       → matches any file whose basename starts with DEMO-MOCRMKJX__
      - full stem  e.g. DEMO-MOCRMKJX__transcript → matches that exact stem (any extension) in every folder
    Comma-separate for multiple: DEMO-MOCRMKJX__transcript,DEMO-ABC123
    """
    print()
    print("  Delete mode — enter alert_id(s) or full filename stem(s) to delete across all folders.")
    print("  alert_id       e.g. DEMO-MOCRMKJX                  → all files for that alert")
    print("  full stem      e.g. DEMO-MOCRMKJX__transcript       → only that stem in every folder")
    print("  comma-separate for multiple: DEMO-MOCRMKJX__transcript,DEMO-ABC123")
    print()

    raw = input("  Name(s): ").strip()
    if not raw:
        print("  Nothing entered. Exiting.")
        return

    terms = [a.strip() for a in raw.split(",") if a.strip()]
    if not terms:
        print("  No valid names. Exiting.")
        return

    search_prefixes = ALL_PREFIXES

    print(f"\n  Searching for {len(terms)} term(s) across {len(search_prefixes)} prefixes...")

    matches = []
    seen_keys = set()
    for term in terms:
        is_full_stem = "__" in term
        for prefix in search_prefixes:
            for obj in list_all_objects(prefix):
                key = obj["Key"]
                if key in seen_keys:
                    continue
                basename = key.split("/")[-1]
                basename_stem = basename.rsplit(".", 1)[0] if "." in basename else basename
                if is_full_stem:
                    matched = basename_stem == term
                else:
                    matched = basename.startswith(f"{term}__") or basename == f"{term}.json"
                if matched:
                    matches.append(obj)
                    seen_keys.add(key)

    if not matches:
        print("  No files found for the given alert ID(s).")
        return

    print(f"\n  Found {len(matches)} file(s) to delete:\n")
    total_size = 0
    for obj in matches:
        size_mb = obj.get("Size", 0) / (1024 * 1024)
        total_size += obj.get("Size", 0)
        print(f"    {obj['Key']}  ({size_mb:.2f} MB)")

    print(f"\n  Total size: {total_size / (1024 * 1024):.2f} MB")
    print()

    confirm = input("  Type 'DELETE' to confirm: ").strip()
    if confirm != "DELETE":
        print("  Cancelled.")
        return

    print()
    deleted = 0
    failed = 0

    for i, obj in enumerate(matches, 1):
        key = obj["Key"]
        print(f"  [{i}/{len(matches)}] Deleting {key} ...", end=" ", flush=True)
        try:
            s3.delete_object(Bucket=BUCKET, Key=key)
            print("deleted")
            deleted += 1
        except Exception as e:
            print(f"FAILED: {e}")
            failed += 1

    print()
    print("=" * 55)
    print(f"  Done. Deleted: {deleted}  Failed: {failed}")
    print("=" * 55)


def print_menu(prefixes, root_objects):
    print("=" * 55)
    print(f"  Bucket: s3://{BUCKET}")
    print("=" * 55)
    print()
    print("  Available folders/prefixes:")
    for i, prefix in enumerate(prefixes, 1):
        print(f"  {i}. {prefix}/")
    if root_objects:
        print(f"  {len(prefixes) + 1}. (root-level files — no prefix)")
    print()
    print("  Options:")
    print("    a        — download everything")
    print("    1,3      — download specific folders (comma-separated)")
    print("    f        — find & download all files by filename / alert_id")
    print("    d        — delete files by alert_id or full filename stem (across all folders)")
    print("    q        — quit")
    print()


def main():
    print()
    print("  Scanning bucket...")
    try:
        prefixes, root_objects = list_prefixes()
    except ClientError as e:
        print(f"  ERROR: {e}")
        sys.exit(1)

    if not prefixes and not root_objects:
        print("  Bucket appears to be empty.")
        return

    print_menu(prefixes, root_objects)

    choice = input("  Select: ").strip().lower()
    if choice == "q":
        print("  Exiting.")
        return

    # Delete mode — no download dir needed
    if choice == "d":
        delete_by_alert_ids()
        return

    download_dir = input(f"\n  Download to (press Enter for default: {DEFAULT_DOWNLOAD_DIR}): ").strip()
    if not download_dir:
        download_dir = DEFAULT_DOWNLOAD_DIR

    # File search mode
    if choice == "f":
        file_mode(download_dir, prefixes)
        return

    # Resolve selected prefixes
    if choice == "a":
        selected_prefixes = prefixes[:]
        include_root = bool(root_objects)
    else:
        selected_prefixes = []
        include_root = False
        for part in choice.split(","):
            part = part.strip()
            if part.isdigit():
                idx = int(part) - 1
                if 0 <= idx < len(prefixes):
                    selected_prefixes.append(prefixes[idx])
                elif idx == len(prefixes) and root_objects:
                    include_root = True
                else:
                    print(f"  Skipping {part} — out of range.")
            else:
                print(f"  Skipping '{part}' — not a valid number.")

    # Collect all objects to download
    all_objects = []
    for prefix in selected_prefixes:
        all_objects.extend(list_all_objects(prefix))
    if include_root:
        for key in root_objects:
            all_objects.append({"Key": key})

    if not all_objects:
        print("  No objects found for selection.")
        return

    do_download(all_objects, download_dir)


if __name__ == "__main__":
    main()
