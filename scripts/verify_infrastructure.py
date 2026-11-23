"""Verify all EchoIQ AWS resources and fill in TBD values from the master inventory.

Checks:
  1. Lambda ARNs (all 9 functions)
  2. EventBridge rule ARNs (both rules)
  3. Bedrock prompt template body (prompt PROMPTID01)
  4. S3 fusion/evaluation.json existence
  5. API Gateway routes (both gateways) including /upload-transcription intent
  6. CloudFront distribution + OAC
  7. ECR repository
  8. IAM role + inline policy
  9. S3 bucket notification configuration

Run from repo root (PowerShell):
  python scripts/verify_infrastructure.py

Prints a full report. Anything marked [MISSING] or [WARN] needs attention.
"""

import json
import os
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

# ── Load credentials from backend/.env ────────────────────────────────────────

def load_env():
    env_file = Path(__file__).resolve().parent.parent / "backend" / ".env"
    if not env_file.exists():
        print("WARN: backend/.env not found — using ambient AWS credentials")
        return
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

load_env()

REGION  = "ap-south-1"
BUCKET  = "echoiq-demo-bucket"
ACCOUNT = os.environ.get("AWS_ACCOUNT_ID", "123456789012")

UPLOAD_API_ID  = "abcde12345"
RESULTS_API_ID = "fghij67890"
CF_DIST_ID     = "EDISTID12345XX"
OAC_ID         = "EOACID12345XX"
PROMPT_ID      = "PROMPTID01"
PROMPT_VERSION = "DRAFT"
ROLE_NAME      = "EchoIQ_echoiq_lambda_role"
ECR_REPO       = "echoiq-voice-features"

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

EB_RULES = [
    "EchoIQ_trigger_dialect_demographics",
    "EchoIQ_trigger_call_analysis_on_dialect",
]

# ── Boto3 clients ──────────────────────────────────────────────────────────────

session         = boto3.Session(region_name=REGION)
lmbd            = session.client("lambda")
events          = session.client("events")
bedrock_agent   = session.client("bedrock-agent")
s3              = session.client("s3")
apigw           = session.client("apigatewayv2")
cf              = session.client("cloudfront")
ecr             = session.client("ecr")
iam             = session.client("iam")

# ── Helpers ───────────────────────────────────────────────────────────────────

PASS  = "OK"
FAIL  = "MISSING"
WARN  = "WARN"

def hdr(title):
    width = 70
    print(f"\n{'═' * width}")
    print(f"  {title}")
    print(f"{'═' * width}")

def row(status, label, value=""):
    icon = {"OK": "✓", "MISSING": "✗", "WARN": "!"}.get(status, "·")
    val_str = f"  →  {value}" if value else ""
    print(f"  [{icon}] [{status:7s}]  {label}{val_str}")

# ── 1. Lambda Functions ────────────────────────────────────────────────────────

hdr("1. Lambda Functions")

lambda_arns = {}
for name in LAMBDA_NAMES:
    try:
        cfg = lmbd.get_function(FunctionName=name)["Configuration"]
        arn     = cfg["FunctionArn"]
        timeout = cfg["Timeout"]
        memory  = cfg["MemorySize"]
        runtime = cfg.get("Runtime", "container")
        lambda_arns[name] = arn
        row(PASS, name, f"{arn}  |  timeout={timeout}s  memory={memory}MB  runtime={runtime}")
    except ClientError as e:
        if e.response["Error"]["Code"] == "ResourceNotFoundException":
            row(FAIL, name, "Function not found in AWS")
        else:
            row(WARN, name, f"Error: {e}")

# ── 2. EventBridge Rules ──────────────────────────────────────────────────────

hdr("2. EventBridge Rules")

for rule_name in EB_RULES:
    try:
        rule = events.describe_rule(Name=rule_name)
        arn   = rule["Arn"]
        state = rule["State"]

        targets = events.list_targets_by_rule(Rule=rule_name).get("Targets", [])
        target_arns = [t["Arn"] for t in targets]

        row(PASS if state == "ENABLED" else WARN,
            rule_name,
            f"{arn}  |  state={state}")
        for t in target_arns:
            print(f"           target → {t}")
    except ClientError as e:
        if e.response["Error"]["Code"] == "ResourceNotFoundException":
            row(FAIL, rule_name, "Rule not found in AWS")
        else:
            row(WARN, rule_name, f"Error: {e}")

# ── 3. Bedrock Prompt ─────────────────────────────────────────────────────────

hdr("3. Bedrock Prompt (PROMPTID01)")

try:
    resp    = bedrock_agent.get_prompt(
        promptIdentifier=PROMPT_ID,
        promptVersion=PROMPT_VERSION,
    )
    p_arn  = resp.get("arn", "N/A")
    p_name = resp.get("name", "N/A")
    variants = resp.get("variants", [])

    row(PASS, f"Prompt {PROMPT_ID}", f"name={p_name}  arn={p_arn}")

    for i, variant in enumerate(variants):
        v_name = variant.get("name", f"variant-{i}")
        model  = variant.get("modelId", "N/A")
        t_cfg  = variant.get("templateConfiguration", {})
        text   = t_cfg.get("text", {}).get("text", "")

        print(f"\n  Variant {i}: {v_name}  (modelId={model})")

        # Extract {{variables}} from template
        import re
        vars_found = sorted(set(re.findall(r"\{\{(\w+)\}\}", text)))
        if vars_found:
            print(f"  Template variables: {vars_found}")
        else:
            print("  No {{variables}} found in template")

        if text:
            print(f"\n  ── Prompt template body ({len(text)} chars) ──")
            print("  " + "\n  ".join(text.splitlines()))
        else:
            print("  WARN: Template body is empty")

except ClientError as e:
    row(FAIL, f"Prompt {PROMPT_ID}", f"Error: {e}")

# ── 4. S3 Bucket + Prefixes ───────────────────────────────────────────────────

hdr("4. S3 Bucket — echoiq-demo-bucket")

# Bucket exists?
try:
    s3.head_bucket(Bucket=BUCKET)
    row(PASS, f"Bucket {BUCKET}", "exists")
except ClientError as e:
    row(FAIL, f"Bucket {BUCKET}", f"Error: {e}")

# Check fusion/evaluation.json
try:
    s3.head_object(Bucket=BUCKET, Key="fusion/evaluation.json")
    row(PASS, "fusion/evaluation.json", "exists — fusion endpoint is live")
except ClientError as e:
    code = e.response["Error"]["Code"]
    if code in ("404", "NoSuchKey"):
        row(WARN, "fusion/evaluation.json", "MISSING — GET /fusion/evaluation will return 503")
    else:
        row(WARN, "fusion/evaluation.json", f"Error: {e}")

# List objects in each prefix (just count)
for prefix in ["audio/", "audio_cleaned/", "transcriptions/", "voice_features/",
               "dialect_demographics/", "call_analysis/", "metadata/"]:
    try:
        resp  = s3.list_objects_v2(Bucket=BUCKET, Prefix=prefix, MaxKeys=1000)
        count = resp.get("KeyCount", 0)
        trunc = " (truncated — more than 1000)" if resp.get("IsTruncated") else ""
        row(PASS, f"prefix {prefix}", f"{count} objects{trunc}")
    except ClientError as e:
        row(WARN, f"prefix {prefix}", f"Error: {e}")

# S3 notification config
hdr("4b. S3 Bucket Notification Configuration")
try:
    notif = s3.get_bucket_notification_configuration(Bucket=BUCKET)
    lf_configs = notif.get("LambdaFunctionConfigurations", [])
    eb_config  = notif.get("EventBridgeConfiguration", {})

    if lf_configs:
        print(f"\n  S3 → Lambda notifications ({len(lf_configs)}):")
        for cfg in lf_configs:
            fn_arn  = cfg["LambdaFunctionArn"]
            fn_name = fn_arn.split(":")[-1]
            prefix  = cfg.get("Filter", {}).get("Key", {}).get("FilterRules", [{}])[0].get("Value", "?")
            events_ = cfg.get("Events", [])
            row(PASS, f"  {prefix}", f"→ {fn_name}  events={events_}")
    else:
        row(WARN, "S3 Lambda notifications", "None configured")

    # AWS represents "EventBridge enabled" as an empty dict {} — which is falsy in Python.
    # Check for the key's presence in the response, not its truthiness.
    if "EventBridgeConfiguration" in notif:
        row(PASS, "EventBridge notifications", "Enabled on bucket (EventBridgeConfiguration key present)")
    else:
        row(WARN, "EventBridge notifications", "NOT enabled — dialect_demographics EventBridge rule will not fire")
except ClientError as e:
    row(WARN, "S3 notification config", f"Error: {e}")

# ── 5. API Gateways ───────────────────────────────────────────────────────────

hdr("5. API Gateway — EchoIQ_upload_api")

try:
    upload_api = apigw.get_api(ApiId=UPLOAD_API_ID)
    row(PASS, f"Upload API ({UPLOAD_API_ID})", upload_api["ApiEndpoint"])

    routes = apigw.get_routes(ApiId=UPLOAD_API_ID).get("Items", [])
    print(f"\n  Routes ({len(routes)}):")
    for r in routes:
        print(f"    {r['RouteKey']:45s}  RouteId={r['RouteId']}")

    # Specifically check /upload-transcription
    upload_trx = [r for r in routes if "upload-transcription" in r["RouteKey"]]
    if upload_trx:
        row(WARN, "POST /upload-transcription",
            "Route exists in API GW but Lambda returns 404 for this path — intentional or leftover?")
    else:
        row(WARN, "POST /upload-transcription", "Route NOT in API GW (was never created or was removed)")

except ClientError as e:
    row(FAIL, f"Upload API ({UPLOAD_API_ID})", f"Error: {e}")

hdr("5b. API Gateway — EchoIQ_results_api")

try:
    results_api = apigw.get_api(ApiId=RESULTS_API_ID)
    row(PASS, f"Results API ({RESULTS_API_ID})", results_api["ApiEndpoint"])

    routes = apigw.get_routes(ApiId=RESULTS_API_ID).get("Items", [])
    print(f"\n  Routes ({len(routes)}):")
    for r in routes:
        print(f"    {r['RouteKey']:45s}  RouteId={r['RouteId']}")

except ClientError as e:
    row(FAIL, f"Results API ({RESULTS_API_ID})", f"Error: {e}")

# ── 6. CloudFront ─────────────────────────────────────────────────────────────

hdr("6. CloudFront Distribution")

try:
    dist = cf.get_distribution(Id=CF_DIST_ID)["Distribution"]
    domain  = dist["DomainName"]
    status  = dist["Status"]
    enabled = dist["DistributionConfig"]["Enabled"]
    origins = dist["DistributionConfig"]["Origins"]["Items"]
    row(PASS if status == "Deployed" else WARN,
        f"Distribution {CF_DIST_ID}",
        f"https://{domain}  status={status}  enabled={enabled}")
    for o in origins:
        print(f"    origin: {o['DomainName']}")
except ClientError as e:
    row(FAIL, f"Distribution {CF_DIST_ID}", f"Error: {e}")

try:
    oac = cf.get_origin_access_control(Id=OAC_ID)["OriginAccessControl"]
    row(PASS, f"OAC {OAC_ID}", oac["OriginAccessControlConfig"]["Name"])
except ClientError as e:
    row(FAIL, f"OAC {OAC_ID}", f"Error: {e}")

# ── 7. ECR Repository ─────────────────────────────────────────────────────────

hdr("7. ECR Repository")

try:
    repos = ecr.describe_repositories(repositoryNames=[ECR_REPO])["repositories"]
    repo  = repos[0]
    uri   = repo["repositoryUri"]
    row(PASS, ECR_REPO, uri)

    # Check :latest tag
    try:
        images = ecr.describe_images(
            repositoryName=ECR_REPO,
            imageIds=[{"imageTag": "latest"}]
        )["imageDetails"]
        if images:
            img = images[0]
            pushed = img.get("imagePushedAt", "unknown")
            size   = img.get("imageSizeInBytes", 0)
            row(PASS, f"{ECR_REPO}:latest",
                f"pushed={pushed}  size={size // 1024 // 1024}MB")
        else:
            row(WARN, f"{ECR_REPO}:latest", "No image with tag 'latest' found")
    except ClientError as e:
        row(WARN, f"{ECR_REPO}:latest", f"Error: {e}")

except ClientError as e:
    row(FAIL, ECR_REPO, f"Error: {e}")

# ── 8. IAM Role ───────────────────────────────────────────────────────────────

hdr("8. IAM Role")

try:
    role = iam.get_role(RoleName=ROLE_NAME)["Role"]
    row(PASS, ROLE_NAME, role["Arn"])

    # Inline policies
    inline = iam.list_role_policies(RoleName=ROLE_NAME).get("PolicyNames", [])
    for policy_name in inline:
        doc = iam.get_role_policy(RoleName=ROLE_NAME, PolicyName=policy_name)
        statements = doc.get("PolicyDocument", {}).get("Statement", [])
        row(PASS, f"  inline policy: {policy_name}", f"{len(statements)} statements")

    # Managed policies
    managed = iam.list_attached_role_policies(RoleName=ROLE_NAME).get("AttachedPolicies", [])
    for p in managed:
        row(PASS, f"  managed policy: {p['PolicyName']}", p["PolicyArn"])

    if not inline and not managed:
        row(WARN, "IAM role policies", "No inline or managed policies attached")

except ClientError as e:
    row(FAIL, ROLE_NAME, f"Error: {e}")

# ── 9. Lambda env var spot-check ──────────────────────────────────────────────

hdr("9. Lambda Env Var Spot-Check (critical variables)")

SPOT_CHECKS = {
    "EchoIQ_call_analysis": ["PROMPT_ARN", "BEDROCK_MODEL_ID", "DISTRESS_THRESHOLD",
                               "INPUT_PREFIX", "TRX_PREFIX", "DIALECT_PREFIX"],
    "EchoIQ_gemini_transcription": ["GEMINI_API_KEY", "GEMINI_MODEL_FLASH",
                                      "OPENAI_API_KEY", "OUTPUT_PREFIX"],
    "EchoIQ_presigned_url": ["URL_EXPIRY", "S3_INPUT_PREFIX"],
    "EchoIQ_get_full": ["METADATA_PREFIX", "CLEANED_AUDIO_PREFIX"],
}

for fn_name, expected_vars in SPOT_CHECKS.items():
    try:
        cfg      = lmbd.get_function_configuration(FunctionName=fn_name)
        env_vars = cfg.get("Environment", {}).get("Variables", {})
        missing  = [v for v in expected_vars if v not in env_vars]
        present  = [v for v in expected_vars if v in env_vars]

        if missing:
            row(FAIL, fn_name, f"MISSING env vars: {missing}")
        else:
            row(PASS, fn_name, f"All {len(present)} checked vars present")
            for v in present:
                val = env_vars[v]
                # Redact secrets
                display = val[:6] + "…" if any(x in v for x in ["KEY", "SECRET", "TOKEN"]) else val
                print(f"           {v} = {display}")
    except ClientError as e:
        row(WARN, fn_name, f"Could not retrieve config: {e}")

# ── Summary ───────────────────────────────────────────────────────────────────

hdr("DONE — Review any [MISSING] or [WARN] lines above")
print()
print("  To update docs/master-infrastructure-inventory.md:")
print("  - Copy Lambda ARNs from section 1")
print("  - Copy EventBridge rule ARNs from section 2")
print("  - Copy Bedrock prompt template body from section 3")
print("  - Note fusion/evaluation.json status from section 4")
print("  - Clarify /upload-transcription intent from section 5")
print()
