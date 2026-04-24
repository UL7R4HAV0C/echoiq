"""
EchoIQ Frontend — Deploy to AWS S3 + CloudFront
------------------------------------------------
First run  : creates S3 bucket + CloudFront distribution, saves frontend_deploy_state.json
Re-deploy  : reuses existing bucket/distribution, uploads new build, invalidates cache

Run from project root in PowerShell:

    python scripts/deploy_frontend.py                  # full deploy
    python scripts/deploy_frontend.py --skip-build     # skip npm build, use existing dist/
    python scripts/deploy_frontend.py --invalidate-only  # clear CloudFront cache only

Bucket   : echoiq-demo-bucket-frontend
Region   : ap-south-1
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

# ── Paths ──────────────────────────────────────────────────────────────────────
SCRIPT_DIR   = Path(__file__).parent
PROJECT_ROOT = SCRIPT_DIR.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"
DIST_DIR     = FRONTEND_DIR / "dist"
STATE_FILE   = SCRIPT_DIR / "frontend_deploy_state.json"

# ── Config ─────────────────────────────────────────────────────────────────────
AWS_REGION   = "ap-south-1"
BUCKET_NAME  = "echoiq-demo-bucket-frontend"
CF_COMMENT   = "EchoIQ Frontend"

UPLOAD_API_URL  = "https://abcde12345.execute-api.ap-south-1.amazonaws.com"
RESULTS_API_URL = "https://abcde12345.execute-api.ap-south-1.amazonaws.com"

CACHE_1YEAR = "public, max-age=31536000, immutable"
CACHE_NONE  = "no-cache, no-store, must-revalidate"

MIME_TYPES = {
    ".html":        "text/html",
    ".css":         "text/css",
    ".js":          "application/javascript",
    ".json":        "application/json",
    ".png":         "image/png",
    ".jpg":         "image/jpeg",
    ".jpeg":        "image/jpeg",
    ".svg":         "image/svg+xml",
    ".ico":         "image/x-icon",
    ".woff":        "font/woff",
    ".woff2":       "font/woff2",
    ".ttf":         "font/ttf",
    ".txt":         "text/plain",
    ".webmanifest": "application/manifest+json",
}


# ── Helpers ────────────────────────────────────────────────────────────────────

def log(msg, level="INFO"):
    icons = {"INFO": "→", "OK": "✓", "WARN": "!", "ERROR": "✗"}
    print(f"  {icons.get(level, '·')} {msg}")

def header(msg):
    width = 60
    print(f"\n{'═' * width}")
    print(f"  {msg}")
    print(f"{'═' * width}")

def run(cmd, cwd=None):
    IS_WINDOWS = sys.platform == "win32"
    if isinstance(cmd, list):
        log(f"Running: {' '.join(cmd)}")
        shell = IS_WINDOWS
    else:
        log(f"Running: {cmd}")
        shell = True
    result = subprocess.run(cmd, cwd=cwd or FRONTEND_DIR, shell=shell, check=True)
    return result.returncode == 0

def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {}

def save_state(state: dict):
    STATE_FILE.write_text(json.dumps(state, indent=2))
    log(f"State saved → {STATE_FILE}", "OK")

def get_account_id(session) -> str:
    return session.client("sts").get_caller_identity()["Account"]

def mime_type(path: Path) -> str:
    return MIME_TYPES.get(path.suffix.lower(), "application/octet-stream")


# ── Step 1: Build ──────────────────────────────────────────────────────────────

def build_frontend():
    header("Step 1 — Build")

    env_file = FRONTEND_DIR / ".env.production"
    env_file.write_text(
        f"VITE_UPLOAD_API_URL={UPLOAD_API_URL}\n"
        f"VITE_RESULTS_API_URL={RESULTS_API_URL}\n"
    )
    log(f"Wrote {env_file.name}", "OK")

    log("Running npm install...")
    run(["npm", "install"])

    # Invoke vite via node directly — avoids .cmd/.sh wrapper issues on Windows
    vite_js = FRONTEND_DIR / "node_modules" / "vite" / "bin" / "vite.js"
    if not vite_js.exists():
        log(f"vite not found at {vite_js} — npm install may have failed.", "ERROR")
        sys.exit(1)
    run(["node", str(vite_js), "build"])

    if not DIST_DIR.exists():
        log("dist/ not found after build!", "ERROR")
        sys.exit(1)

    file_count = sum(1 for f in DIST_DIR.rglob("*") if f.is_file())
    log(f"Build complete — {file_count} files in dist/", "OK")


# ── Step 2: S3 Bucket ──────────────────────────────────────────────────────────

def ensure_bucket(s3) -> str:
    header("Step 2 — S3 Bucket")

    try:
        s3.head_bucket(Bucket=BUCKET_NAME)
        log(f"Bucket exists: {BUCKET_NAME}", "OK")
    except ClientError as e:
        code = e.response["Error"]["Code"]
        if code in ("404", "NoSuchBucket"):
            log(f"Creating bucket: {BUCKET_NAME}")
            s3.create_bucket(
                Bucket=BUCKET_NAME,
                CreateBucketConfiguration={"LocationConstraint": AWS_REGION},
            )
            log(f"Bucket created: {BUCKET_NAME}", "OK")
        else:
            raise

    s3.put_public_access_block(
        Bucket=BUCKET_NAME,
        PublicAccessBlockConfiguration={
            "BlockPublicAcls": True,
            "IgnorePublicAcls": True,
            "BlockPublicPolicy": True,
            "RestrictPublicBuckets": True,
        },
    )
    log("Public access blocked (CloudFront OAC will serve)", "OK")
    return BUCKET_NAME


# ── Step 3: Upload to S3 ───────────────────────────────────────────────────────

def upload_to_s3(s3):
    header("Step 3 — Upload to S3")

    uploaded = 0
    for file_path in DIST_DIR.rglob("*"):
        if not file_path.is_file():
            continue

        key = file_path.relative_to(DIST_DIR).as_posix()
        cache_control = CACHE_NONE if key == "index.html" else CACHE_1YEAR

        s3.upload_file(
            str(file_path),
            BUCKET_NAME,
            key,
            ExtraArgs={
                "ContentType": mime_type(file_path),
                "CacheControl": cache_control,
            },
        )
        uploaded += 1
        if uploaded % 20 == 0:
            log(f"Uploaded {uploaded} files...")

    log(f"Upload complete — {uploaded} files", "OK")


# ── Step 4: OAC ───────────────────────────────────────────────────────────────

def ensure_oac(cf, timestamp: str) -> str:
    state = load_state()
    if "oac_id" in state:
        log(f"Reusing OAC: {state['oac_id']}", "OK")
        return state["oac_id"]

    resp = cf.create_origin_access_control(
        OriginAccessControlConfig={
            "Name": f"echoiq-demo-bucket-oac-{timestamp}",
            "Description": "OAC for EchoIQ Frontend",
            "SigningProtocol": "sigv4",
            "SigningBehavior": "always",
            "OriginAccessControlOriginType": "s3",
        }
    )
    oac_id = resp["OriginAccessControl"]["Id"]
    log(f"OAC created: {oac_id}", "OK")
    return oac_id


# ── Step 5: CloudFront Distribution ───────────────────────────────────────────

def ensure_distribution(cf, oac_id: str, timestamp: str) -> tuple[str, str]:
    header("Step 4 — CloudFront Distribution")

    state = load_state()
    if "distribution_id" in state:
        dist_id = state["distribution_id"]
        dist = cf.get_distribution(Id=dist_id)
        domain = dist["Distribution"]["DomainName"]
        log(f"Reusing distribution: {dist_id}", "OK")
        log(f"URL: https://{domain}", "OK")
        return dist_id, domain

    log("Creating new CloudFront distribution...")

    origin_domain = f"{BUCKET_NAME}.s3.{AWS_REGION}.amazonaws.com"

    dist_config = {
        "CallerReference": f"echoiq-demo-bucket-{timestamp}",
        "Comment": CF_COMMENT,
        "Enabled": True,
        "DefaultRootObject": "index.html",
        "PriceClass": "PriceClass_100",
        "Origins": {
            "Quantity": 1,
            "Items": [{
                "Id": "s3-origin",
                "DomainName": origin_domain,
                "S3OriginConfig": {"OriginAccessIdentity": ""},
                "OriginAccessControlId": oac_id,
            }],
        },
        "DefaultCacheBehavior": {
            "TargetOriginId": "s3-origin",
            "ViewerProtocolPolicy": "redirect-to-https",
            "Compress": True,
            "CachePolicyId": "658327ea-f89d-4fab-a63d-7e88639e58f6",  # CachingOptimized
            "AllowedMethods": {
                "Quantity": 2,
                "Items": ["GET", "HEAD"],
                "CachedMethods": {"Quantity": 2, "Items": ["GET", "HEAD"]},
            },
        },
        # SPA: 403/404 from S3 → index.html → 200
        "CustomErrorResponses": {
            "Quantity": 2,
            "Items": [
                {"ErrorCode": 403, "ResponsePagePath": "/index.html", "ResponseCode": "200", "ErrorCachingMinTTL": 0},
                {"ErrorCode": 404, "ResponsePagePath": "/index.html", "ResponseCode": "200", "ErrorCachingMinTTL": 0},
            ],
        },
    }

    resp = cf.create_distribution(DistributionConfig=dist_config)
    dist_id = resp["Distribution"]["Id"]
    domain  = resp["Distribution"]["DomainName"]
    log(f"Distribution created: {dist_id}", "OK")
    log(f"URL: https://{domain}", "OK")
    return dist_id, domain


# ── Step 6: Bucket Policy ──────────────────────────────────────────────────────

def set_bucket_policy(s3, distribution_id: str, account_id: str):
    policy = {
        "Version": "2012-10-17",
        "Statement": [{
            "Effect": "Allow",
            "Principal": {"Service": "cloudfront.amazonaws.com"},
            "Action": "s3:GetObject",
            "Resource": f"arn:aws:s3:::{BUCKET_NAME}/*",
            "Condition": {
                "StringEquals": {
                    "AWS:SourceArn": f"arn:aws:cloudfront::{account_id}:distribution/{distribution_id}"
                }
            },
        }],
    }
    s3.put_bucket_policy(Bucket=BUCKET_NAME, Policy=json.dumps(policy))
    log("Bucket policy set for CloudFront OAC", "OK")


# ── Step 7: Cache Invalidation ─────────────────────────────────────────────────

def invalidate_cache(cf, distribution_id: str):
    header("Step 5 — Invalidate CloudFront Cache")
    cf.create_invalidation(
        DistributionId=distribution_id,
        InvalidationBatch={
            "Paths": {"Quantity": 1, "Items": ["/*"]},
            "CallerReference": str(int(time.time())),
        },
    )
    log("Cache invalidation triggered (~1 min to propagate)", "OK")


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Deploy EchoIQ Frontend to S3 + CloudFront")
    parser.add_argument("--skip-build", action="store_true",
                        help="Skip npm build, use existing dist/ folder")
    parser.add_argument("--invalidate-only", action="store_true",
                        help="Only invalidate CloudFront cache, no upload")
    args = parser.parse_args()

    timestamp  = str(int(time.time()))
    session    = boto3.Session(region_name=AWS_REGION)
    s3         = session.client("s3")
    cf         = session.client("cloudfront")
    account_id = get_account_id(session)

    header("EchoIQ Frontend — Deploy to S3 + CloudFront")
    log(f"Account : {account_id}")
    log(f"Region  : {AWS_REGION}")
    log(f"Bucket  : {BUCKET_NAME}")

    state = load_state()

    # Invalidate-only mode
    if args.invalidate_only:
        dist_id = state.get("distribution_id")
        if not dist_id:
            log("No distribution_id in frontend_deploy_state.json — run a full deploy first.", "ERROR")
            sys.exit(1)
        invalidate_cache(cf, dist_id)
        print("\n  Done.\n")
        return

    # Build
    if not args.skip_build:
        build_frontend()
    else:
        log("Skipping build (--skip-build)", "WARN")
        if not DIST_DIR.exists():
            log("dist/ not found — cannot skip build.", "ERROR")
            sys.exit(1)

    # S3
    ensure_bucket(s3)

    # Upload
    upload_to_s3(s3)

    # OAC
    oac_id = ensure_oac(cf, timestamp)

    # CloudFront
    distribution_id, domain = ensure_distribution(cf, oac_id, timestamp)

    # Bucket policy
    set_bucket_policy(s3, distribution_id, account_id)

    # Invalidate
    invalidate_cache(cf, distribution_id)

    # Save state
    save_state({
        "bucket_name":     BUCKET_NAME,
        "distribution_id": distribution_id,
        "domain":          domain,
        "oac_id":          oac_id,
        "account_id":      account_id,
        "region":          AWS_REGION,
        "last_deploy":     timestamp,
    })

    header("Deployment Complete")
    log(f"S3 Bucket       : {BUCKET_NAME}", "OK")
    log(f"Distribution ID : {distribution_id}", "OK")
    log(f"Live URL        : https://{domain}", "OK")
    print()
    log("Note: CloudFront may take 2–5 min to fully propagate on first deploy.")
    log("Re-deploys (cache invalidation only) take ~1 min.")
    print()
    log("To re-deploy after code changes:")
    log("  python scripts/deploy_frontend.py")
    print()
    log("To clear cache only:")
    log("  python scripts/deploy_frontend.py --invalidate-only")
    print()


if __name__ == "__main__":
    main()
