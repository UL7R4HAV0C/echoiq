"""Deploy the Next.js frontend to S3 + CloudFront.

Flow:
    1. Run `pnpm build` in frontend/ (produces frontend/out/)
    2. Sync frontend/out/ to the S3 bucket
    3. Invalidate the CloudFront distribution

Run from PowerShell at project root:
    python infrastructure/deploy_frontend.py
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import subprocess
import sys
import time
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = Path(__file__).resolve().parent / "aws_config.json"
FRONTEND_DIR = ROOT / "frontend"
OUT_DIR = FRONTEND_DIR / "out"


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        sys.exit(
            f"ERROR: {CONFIG_PATH} not found.\n"
            f"Copy aws_config.example.json to aws_config.json and fill in values."
        )
    return json.loads(CONFIG_PATH.read_text())


def build_frontend() -> None:
    if not (FRONTEND_DIR / "package.json").exists():
        sys.exit(f"ERROR: {FRONTEND_DIR}/package.json not found. Did you scaffold the frontend?")
    print("Building frontend with pnpm...")
    subprocess.run(["pnpm", "build"], cwd=FRONTEND_DIR, check=True, shell=True)


def content_type_for(path: Path) -> str:
    guess, _ = mimetypes.guess_type(path.name)
    return guess or "application/octet-stream"


def sync_to_s3(bucket: str, region: str) -> None:
    if not OUT_DIR.exists():
        sys.exit(f"ERROR: {OUT_DIR} not found. Did the build succeed?")

    s3 = boto3.client("s3", region_name=region)
    print(f"Uploading {OUT_DIR} to s3://{bucket}/ ...")
    count = 0
    for path in OUT_DIR.rglob("*"):
        if not path.is_file():
            continue
        key = path.relative_to(OUT_DIR).as_posix()
        s3.upload_file(
            str(path),
            bucket,
            key,
            ExtraArgs={
                "ContentType": content_type_for(path),
                "CacheControl": "public, max-age=3600",
            },
        )
        count += 1
    print(f"Uploaded {count} files.")


def invalidate_cloudfront(distribution_id: str) -> None:
    cf = boto3.client("cloudfront")
    print(f"Invalidating CloudFront distribution {distribution_id}...")
    cf.create_invalidation(
        DistributionId=distribution_id,
        InvalidationBatch={
            "Paths": {"Quantity": 1, "Items": ["/*"]},
            "CallerReference": str(int(time.time())),
        },
    )
    print("Invalidation requested (propagates in ~1-5 min).")


def teardown(cfg: dict) -> None:
    s3 = boto3.client("s3", region_name=cfg["region"])
    bucket = cfg["s3_frontend_bucket"]
    print(f"Emptying s3://{bucket} ...")
    resp = s3.list_objects_v2(Bucket=bucket)
    keys = [{"Key": o["Key"]} for o in resp.get("Contents", [])]
    if keys:
        s3.delete_objects(Bucket=bucket, Delete={"Objects": keys})
    print(f"Deleted {len(keys)} objects. Bucket itself kept (delete manually if needed).")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-build", action="store_true", help="Skip pnpm build, reuse existing out/")
    parser.add_argument("--teardown", action="store_true", help="Empty the S3 bucket")
    args = parser.parse_args()

    cfg = load_config()

    if args.teardown:
        teardown(cfg)
        return

    if not args.skip_build:
        build_frontend()

    sync_to_s3(cfg["s3_frontend_bucket"], cfg["region"])

    if cfg.get("cloudfront_distribution_id"):
        invalidate_cloudfront(cfg["cloudfront_distribution_id"])


if __name__ == "__main__":
    main()
