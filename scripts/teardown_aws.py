"""
EchoIQ — AWS Teardown Script
-----------------------------
Deletes ALL AWS resources created for this project:
  - 9 Lambda functions (EchoIQ_*)
  - 2 API Gateways (EchoIQ_upload_api, EchoIQ_results_api)
  - S3 bucket: echoiq-demo-bucket  (data + audio)
  - S3 bucket: echoiq-demo-bucket-frontend
  - CloudFront distribution + OAC
  - ECR repository: echoiq-voice-features
  - IAM role: EchoIQ_echoiq_lambda_role (inline policy + managed attachments)
  - CloudWatch log groups: /aws/lambda/EchoIQ_*
  - Bedrock prompt (if BEDROCK_EMOTION_PROMPT_ARN is set in backend/.env)

Nothing local is touched. Run from repo root in PowerShell:
  python scripts/teardown_aws.py

Add --yes to skip the confirmation prompt.
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

import boto3
from botocore.exceptions import ClientError


# ── Config ─────────────────────────────────────────────────────────────────────

REGION = "ap-south-1"

LAMBDA_NAMES = [
    "EchoIQ_receive_and_upload",
    "EchoIQ_presigned_url",
    "EchoIQ_gemini_transcription",
    "EchoIQ_voice_features",
    "EchoIQ_dialect_demographics",
    "EchoIQ_call_analysis",
    "EchoIQ_get_results",
    "EchoIQ_get_full",
    "EchoIQ_get_list",
]

API_GATEWAY_NAMES = [
    "EchoIQ_upload_api",
    "EchoIQ_results_api",
]

S3_BUCKETS = [
    "echoiq-demo-bucket",
    "echoiq-demo-bucket-frontend",
]

ECR_REPOS = [
    "echoiq-voice-features",
]

IAM_ROLE_NAME = "EchoIQ_echoiq_lambda_role"

STATE_FILE = Path(__file__).parent / "frontend_deploy_state.json"


# ── Helpers ────────────────────────────────────────────────────────────────────

def log(msg, level="INFO"):
    icons = {"INFO": "→", "OK": "✓", "WARN": "!", "ERROR": "✗", "SKIP": "–"}
    print(f"  {icons.get(level, '·')} {msg}")

def header(msg):
    print(f"\n{'─' * 60}")
    print(f"  {msg}")
    print(f"{'─' * 60}")

def safe_delete(fn, label):
    try:
        fn()
        log(label, "OK")
    except ClientError as e:
        code = e.response["Error"]["Code"]
        if code in ("ResourceNotFoundException", "NoSuchEntity", "NoSuchBucket",
                    "RepositoryNotFoundException", "NotFoundException", "404"):
            log(f"{label} — already gone", "SKIP")
        else:
            log(f"{label} FAILED: {e}", "ERROR")


def _load_env():
    env_file = Path(__file__).resolve().parent.parent / "backend" / ".env"
    env = {}
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


# ── Step 1: Lambda functions ───────────────────────────────────────────────────

def delete_lambdas(lmbd):
    header("Step 1 — Lambda Functions")
    for name in LAMBDA_NAMES:
        safe_delete(
            lambda n=name: lmbd.delete_function(FunctionName=n),
            f"Lambda {name}",
        )


# ── Step 2: API Gateways ───────────────────────────────────────────────────────

def delete_api_gateways(apigw):
    header("Step 2 — API Gateways")
    try:
        apis = apigw.get_apis()["Items"]
    except ClientError as e:
        log(f"Could not list APIs: {e}", "ERROR")
        return

    name_to_id = {a["Name"]: a["ApiId"] for a in apis}

    for name in API_GATEWAY_NAMES:
        if name in name_to_id:
            api_id = name_to_id[name]
            safe_delete(
                lambda aid=api_id: apigw.delete_api(ApiId=aid),
                f"API Gateway {name} ({api_id})",
            )
        else:
            log(f"API Gateway {name} — not found", "SKIP")


# ── Step 3: S3 buckets ─────────────────────────────────────────────────────────

def _empty_bucket(s3, bucket):
    """Delete all objects and versions so the bucket can be removed."""
    log(f"Emptying s3://{bucket} …")

    # Non-versioned objects
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket):
        objects = page.get("Contents", [])
        if objects:
            s3.delete_objects(
                Bucket=bucket,
                Delete={"Objects": [{"Key": o["Key"]} for o in objects]},
            )

    # Versioned objects + delete markers
    try:
        vpaginator = s3.get_paginator("list_object_versions")
        for page in vpaginator.paginate(Bucket=bucket):
            versions = page.get("Versions", []) + page.get("DeleteMarkers", [])
            if versions:
                s3.delete_objects(
                    Bucket=bucket,
                    Delete={
                        "Objects": [
                            {"Key": v["Key"], "VersionId": v["VersionId"]}
                            for v in versions
                        ]
                    },
                )
    except ClientError:
        pass  # bucket may not be versioned


def delete_s3_buckets(s3):
    header("Step 3 — S3 Buckets")
    for bucket in S3_BUCKETS:
        try:
            s3.head_bucket(Bucket=bucket)
        except ClientError:
            log(f"s3://{bucket} — already gone or no access", "SKIP")
            continue

        _empty_bucket(s3, bucket)
        safe_delete(
            lambda b=bucket: s3.delete_bucket(Bucket=b),
            f"s3://{bucket} deleted",
        )


# ── Step 4: CloudFront distribution ───────────────────────────────────────────

def delete_cloudfront(cf):
    header("Step 4 — CloudFront Distribution")

    # Read IDs from state file
    if not STATE_FILE.exists():
        log("frontend_deploy_state.json not found — skipping CloudFront", "SKIP")
        return

    state = json.loads(STATE_FILE.read_text())
    dist_id = state.get("distribution_id")
    oac_id  = state.get("oac_id")

    if not dist_id:
        log("No distribution_id in state file — skipping", "SKIP")
        return

    # Disable first (required before deletion)
    try:
        resp = cf.get_distribution_config(Id=dist_id)
        etag   = resp["ETag"]
        config = resp["DistributionConfig"]

        if config["Enabled"]:
            config["Enabled"] = False
            cf.update_distribution(Id=dist_id, DistributionConfig=config, IfMatch=etag)
            log(f"Distribution {dist_id} — disabled, waiting for deploy (~60s)…")

            waiter = cf.get_waiter("distribution_deployed")
            waiter.wait(Id=dist_id, WaiterConfig={"Delay": 15, "MaxAttempts": 40})
            log(f"Distribution {dist_id} — deployed in disabled state", "OK")
        else:
            log(f"Distribution {dist_id} — already disabled")

        # Get fresh ETag after update
        fresh = cf.get_distribution_config(Id=dist_id)
        cf.delete_distribution(Id=dist_id, IfMatch=fresh["ETag"])
        log(f"Distribution {dist_id} deleted", "OK")

    except ClientError as e:
        if e.response["Error"]["Code"] == "NoSuchDistribution":
            log(f"Distribution {dist_id} — already gone", "SKIP")
        else:
            log(f"CloudFront delete failed: {e}", "ERROR")

    # Delete OAC
    if oac_id:
        try:
            oac_resp = cf.get_origin_access_control(Id=oac_id)
            oac_etag = oac_resp["ETag"]
            cf.delete_origin_access_control(Id=oac_id, IfMatch=oac_etag)
            log(f"OAC {oac_id} deleted", "OK")
        except ClientError as e:
            if e.response["Error"]["Code"] in ("NoSuchOriginAccessControl", "NotFoundException"):
                log(f"OAC {oac_id} — already gone", "SKIP")
            else:
                log(f"OAC delete failed: {e}", "ERROR")


# ── Step 5: ECR repositories ───────────────────────────────────────────────────

def delete_ecr(ecr):
    header("Step 5 — ECR Repositories")
    for repo in ECR_REPOS:
        safe_delete(
            lambda r=repo: ecr.delete_repository(repositoryName=r, force=True),
            f"ECR repo {repo}",
        )


# ── Step 6: IAM role ───────────────────────────────────────────────────────────

def delete_iam_role(iam):
    header("Step 6 — IAM Role")

    # Detach managed policies
    try:
        attached = iam.list_attached_role_policies(RoleName=IAM_ROLE_NAME)["AttachedPolicies"]
        for p in attached:
            iam.detach_role_policy(RoleName=IAM_ROLE_NAME, PolicyArn=p["PolicyArn"])
            log(f"Detached managed policy {p['PolicyName']}", "OK")
    except ClientError:
        pass

    # Delete inline policies
    try:
        inlines = iam.list_role_policies(RoleName=IAM_ROLE_NAME)["PolicyNames"]
        for name in inlines:
            iam.delete_role_policy(RoleName=IAM_ROLE_NAME, PolicyName=name)
            log(f"Deleted inline policy {name}", "OK")
    except ClientError:
        pass

    safe_delete(
        lambda: iam.delete_role(RoleName=IAM_ROLE_NAME),
        f"IAM role {IAM_ROLE_NAME}",
    )


# ── Step 7: CloudWatch log groups ──────────────────────────────────────────────

def delete_log_groups(logs):
    header("Step 7 — CloudWatch Log Groups")
    prefix = "/aws/lambda/EchoIQ_"
    try:
        paginator = logs.get_paginator("describe_log_groups")
        groups = []
        for page in paginator.paginate(logGroupNamePrefix=prefix):
            groups.extend(page["logGroups"])
    except ClientError as e:
        log(f"Could not list log groups: {e}", "ERROR")
        return

    if not groups:
        log("No log groups found", "SKIP")
        return

    for g in groups:
        name = g["logGroupName"]
        safe_delete(
            lambda n=name: logs.delete_log_group(logGroupName=n),
            f"Log group {name}",
        )


# ── Step 8: Bedrock prompt ─────────────────────────────────────────────────────

def delete_bedrock_prompt(bedrock, env):
    header("Step 8 — Bedrock Prompt")
    prompt_arn = env.get("BEDROCK_EMOTION_PROMPT_ARN", "")
    if not prompt_arn:
        log("BEDROCK_EMOTION_PROMPT_ARN not set in backend/.env — skipping", "SKIP")
        return

    # ARN format: arn:aws:bedrock:REGION:ACCOUNT:prompt/PROMPT_ID
    prompt_id = prompt_arn.split("/")[-1]
    try:
        bedrock.delete_prompt(promptIdentifier=prompt_id)
        log(f"Bedrock prompt {prompt_id} deleted", "OK")
    except ClientError as e:
        code = e.response["Error"]["Code"]
        if code in ("ResourceNotFoundException", "ValidationException"):
            log(f"Bedrock prompt {prompt_id} — already gone or invalid", "SKIP")
        else:
            log(f"Bedrock prompt delete failed: {e}", "ERROR")


# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Tear down all EchoIQ AWS resources")
    parser.add_argument("--yes", action="store_true", help="Skip confirmation prompt")
    args = parser.parse_args()

    print("\n" + "═" * 60)
    print("  EchoIQ AWS TEARDOWN")
    print("  This will permanently delete ALL project AWS resources.")
    print("  Local files are NOT touched.")
    print("═" * 60)
    print("\n  Resources to delete:")
    print(f"    • {len(LAMBDA_NAMES)} Lambda functions (EchoIQ_*)")
    print(f"    • {len(API_GATEWAY_NAMES)} API Gateways")
    print(f"    • {len(S3_BUCKETS)} S3 buckets (all contents)")
    print(f"    • 1 CloudFront distribution + OAC")
    print(f"    • {len(ECR_REPOS)} ECR repository")
    print(f"    • 1 IAM role + policies")
    print(f"    • CloudWatch log groups (/aws/lambda/EchoIQ_*)")
    print(f"    • Bedrock prompt (if set in backend/.env)")
    print()

    if not args.yes:
        answer = input("  Type 'delete' to confirm: ").strip().lower()
        if answer != "delete":
            print("\n  Aborted.")
            sys.exit(0)

    env = _load_env()

    session = boto3.Session(region_name=REGION)
    lmbd    = session.client("lambda")
    apigw   = session.client("apigatewayv2")
    s3      = session.client("s3")
    cf      = session.client("cloudfront")
    ecr     = session.client("ecr")
    iam     = session.client("iam")
    logs    = session.client("logs")
    bedrock = session.client("bedrock-agent", region_name=REGION)

    delete_lambdas(lmbd)
    delete_api_gateways(apigw)
    delete_s3_buckets(s3)
    delete_cloudfront(cf)
    delete_ecr(ecr)
    delete_iam_role(iam)
    delete_log_groups(logs)
    delete_bedrock_prompt(bedrock, env)

    print("\n" + "═" * 60)
    print("  Teardown complete. All EchoIQ_* AWS resources deleted.")
    print("═" * 60 + "\n")


if __name__ == "__main__":
    main()
