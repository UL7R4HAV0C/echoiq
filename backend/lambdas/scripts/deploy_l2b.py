"""
Deploy gemini-transcription-fraud-analysis Lambda (L2b).

Creates or updates:
- IAM role and inline policy
- Lambda function code and configuration
- S3 invoke permission for the Lambda
- S3 bucket notification (adds L2b trigger, preserves all existing triggers)

Optional final step: remove L1's audio/ S3 trigger once L2b is verified.

Run from project root:
    python scripts/deploy_l2b.py
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import zipfile
from io import BytesIO

import boto3
from botocore.exceptions import ClientError

# Fix Windows console encoding
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

# ── Import shared CONFIG from deploy.py ───────────────────────────────────────
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from deploy import CONFIG

REGION              = CONFIG["REGION"]
ACCOUNT_ID          = CONFIG["ACCOUNT_ID"]
S3_BUCKET           = CONFIG["S3_BUCKET"]
GEMINI_API_KEY      = CONFIG["GEMINI_API_KEY"]
GEMINI_MODEL         = CONFIG["GEMINI_MODEL"]
GEMINI_FALLBACK_MODEL = CONFIG.get("GEMINI_FALLBACK_MODEL", "")
REGIONAL_CODES      = CONFIG["REGIONAL_LANGUAGE_CODES"]
MAX_RETRIES         = CONFIG["MAX_RETRIES"]
SARVAM_API_KEY      = CONFIG.get("SARVAM_API_KEY", "")
TRANSCRIPTION_MODEL = CONFIG.get("TRANSCRIPTION_MODEL", "gemini")
SARVAM_STT_MODEL    = CONFIG.get("SARVAM_STT_MODEL", "saaras:v3")

FUNCTION_NAME      = "gemini-transcription-fraud-analysis"
ROLE_NAME          = "lambda-gemini-transcription-fraud-analysis-role"
POLICY_NAME        = "lambda2b-permissions"
RUNTIME            = "python3.11"
TIMEOUT            = 900
MEMORY_SIZE        = 512

L1_FUNCTION_NAME   = "start-transcription-fraud-analysis"
L1_TRIGGER_ID      = "TriggerStartTranscription"
L2B_TRIGGER_ID     = "TriggerGeminiTranscription"

PROJECT_ROOT       = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAMBDA_FILE        = os.path.join(
    PROJECT_ROOT, "lambdas", "gemini-transcription-fraud-analysis", "lambda_function.py"
)
TRUST_POLICY_FILE  = os.path.join(PROJECT_ROOT, "config", "iam", "trust-policy.json")
PERMISSIONS_FILE   = os.path.join(PROJECT_ROOT, "config", "iam", "lambda2b-permissions.json")


# ── Helpers ───────────────────────────────────────────────────────────────────

def print_header(title):
    print("\n" + "=" * 60)
    print(f"  {title}")
    print("=" * 60)


def print_step(msg):
    print(f"\n  {msg}")


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_text(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def replace_placeholders(raw_text):
    return (
        raw_text
        .replace("<ACCOUNT_ID>", ACCOUNT_ID)
        .replace("<AWS_REGION>", REGION)
        .replace("<S3_BUCKET_NAME>", S3_BUCKET)
    )


def zip_lambda_file(source_file, bundle_sarvamai=False):
    """
    Zip the Lambda source file.
    When bundle_sarvamai=True, also pip-installs sarvamai into a temp dir
    and bundles it alongside lambda_function.py so the SDK is available
    in the Lambda runtime without a separate layer.
    """
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(source_file, "lambda_function.py")

        if bundle_sarvamai:
            print("    Installing sarvamai into zip bundle (linux/x86_64 wheels)...")
            with tempfile.TemporaryDirectory() as tmp:
                subprocess.run(
                    [
                        sys.executable, "-m", "pip", "install", "sarvamai",
                        "--platform",       "manylinux2014_x86_64",
                        "--python-version", "311",
                        "--implementation", "cp",
                        "--only-binary",    ":all:",
                        "-t", tmp, "-q",
                    ],
                    check=True,
                )
                for root, _dirs, files in os.walk(tmp):
                    for fname in files:
                        full = os.path.join(root, fname)
                        rel  = os.path.relpath(full, tmp)
                        zf.write(full, rel)
            print("    sarvamai bundled into zip")

    return buffer.getvalue()


def wait_for_iam_propagation():
    print("    Waiting 10s for IAM propagation...")
    time.sleep(10)


# ── Step 1: IAM role + inline policy ─────────────────────────────────────────

def ensure_iam_role(iam_client):
    print_step("Step 1: IAM role and inline policy")

    trust_policy = load_json(TRUST_POLICY_FILE)
    policy_doc   = replace_placeholders(load_text(PERMISSIONS_FILE))

    role_arn = None
    try:
        response = iam_client.get_role(RoleName=ROLE_NAME)
        role_arn = response["Role"]["Arn"]
        print(f"    Found existing role: {ROLE_NAME}")
    except iam_client.exceptions.NoSuchEntityException:
        response = iam_client.create_role(
            RoleName=ROLE_NAME,
            AssumeRolePolicyDocument=json.dumps(trust_policy),
            Description="IAM role for gemini-transcription-fraud-analysis Lambda (L2b)",
        )
        role_arn = response["Role"]["Arn"]
        print(f"    Created role: {ROLE_NAME}")
        wait_for_iam_propagation()

    iam_client.put_role_policy(
        RoleName=ROLE_NAME,
        PolicyName=POLICY_NAME,
        PolicyDocument=policy_doc,
    )
    print(f"    Attached inline policy: {POLICY_NAME}")
    return role_arn


# ── Step 2: Lambda function ───────────────────────────────────────────────────

def ensure_lambda(lambda_client, role_arn, transcription_model):
    print_step("Step 2: Lambda function")

    bundle_sarvamai = transcription_model == "sarvam"
    zip_bytes = zip_lambda_file(LAMBDA_FILE, bundle_sarvamai=bundle_sarvamai)
    env_vars  = {
        "S3_BUCKET":               S3_BUCKET,
        "S3_INPUT_PREFIX":         "audio/",
        "OUTPUT_PREFIX":           "transcriptions/",
        "GEMINI_API_KEY":          GEMINI_API_KEY,
        "GEMINI_MODEL":            GEMINI_MODEL,
        "GEMINI_SIGNALS_MODEL":    GEMINI_MODEL,
        "GEMINI_FALLBACK_MODEL":   GEMINI_FALLBACK_MODEL,
        "L1_FUNCTION_NAME":        L1_FUNCTION_NAME,
        "REGIONAL_LANGUAGE_CODES": REGIONAL_CODES,
        "MAX_RETRIES":             str(MAX_RETRIES),
        # Sarvam — only active when TRANSCRIPTION_MODEL=sarvam
        "TRANSCRIPTION_MODEL":     transcription_model,
        "SARVAM_API_KEY":          SARVAM_API_KEY,
        "SARVAM_STT_MODEL":        SARVAM_STT_MODEL,
    }

    exists = False
    try:
        lambda_client.get_function(FunctionName=FUNCTION_NAME)
        exists = True
        print(f"    Found existing function: {FUNCTION_NAME}")
    except lambda_client.exceptions.ResourceNotFoundException:
        pass

    if not exists:
        try:
            lambda_client.create_function(
                FunctionName=FUNCTION_NAME,
                Runtime=RUNTIME,
                Role=role_arn,
                Handler="lambda_function.lambda_handler",
                Code={"ZipFile": zip_bytes},
                Timeout=TIMEOUT,
                MemorySize=MEMORY_SIZE,
                Environment={"Variables": env_vars},
                Publish=False,
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "InvalidParameterValueException":
                raise
            print("    IAM propagation delay — retrying after 10s...")
            wait_for_iam_propagation()
            lambda_client.create_function(
                FunctionName=FUNCTION_NAME,
                Runtime=RUNTIME,
                Role=role_arn,
                Handler="lambda_function.lambda_handler",
                Code={"ZipFile": zip_bytes},
                Timeout=TIMEOUT,
                MemorySize=MEMORY_SIZE,
                Environment={"Variables": env_vars},
                Publish=False,
            )
        print(f"    Created function: {FUNCTION_NAME}")
    else:
        lambda_client.update_function_code(
            FunctionName=FUNCTION_NAME,
            ZipFile=zip_bytes,
            Publish=False,
        )
        waiter = lambda_client.get_waiter("function_updated_v2")
        waiter.wait(FunctionName=FUNCTION_NAME)
        print("    Code updated")

        lambda_client.update_function_configuration(
            FunctionName=FUNCTION_NAME,
            Role=role_arn,
            Runtime=RUNTIME,
            Handler="lambda_function.lambda_handler",
            Timeout=TIMEOUT,
            MemorySize=MEMORY_SIZE,
            Environment={"Variables": env_vars},
        )
        print("    Configuration updated")

    waiter = lambda_client.get_waiter("function_updated_v2")
    waiter.wait(FunctionName=FUNCTION_NAME)
    print("    Lambda is active")


# ── Step 3: S3 invoke permission ──────────────────────────────────────────────

def ensure_s3_permission(lambda_client):
    print_step("Step 3: S3 invoke permission")
    try:
        lambda_client.add_permission(
            FunctionName=FUNCTION_NAME,
            StatementId="s3-trigger-l2b",
            Action="lambda:InvokeFunction",
            Principal="s3.amazonaws.com",
            SourceArn=f"arn:aws:s3:::{S3_BUCKET}",
            SourceAccount=ACCOUNT_ID,
        )
        print("    Added S3 invoke permission: s3-trigger-l2b")
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ResourceConflictException":
            print("    S3 invoke permission already exists (OK)")
        else:
            raise


# ── Step 4: S3 bucket notification ───────────────────────────────────────────

def ensure_s3_notification(s3_client, lambda_arn):
    """
    Swap L1's audio/ trigger for L2b's in one atomic put.
    S3 rejects two Lambda triggers with the same prefix and event type,
    so L1 and L2b cannot coexist on audio/. L1 is still deployed and
    invoked programmatically by L2b as the Transcribe fallback.
    """
    print_step("Step 4: S3 bucket notification (swap L1 trigger → L2b)")

    current = s3_client.get_bucket_notification_configuration(Bucket=S3_BUCKET)
    current.pop("ResponseMetadata", None)

    configs = current.get("LambdaFunctionConfigurations", [])

    # Remove L1 audio/ trigger and any stale L2b entry
    removed = [c.get("Id") for c in configs if c.get("Id") in (L1_TRIGGER_ID, L2B_TRIGGER_ID)]
    configs = [c for c in configs if c.get("Id") not in (L1_TRIGGER_ID, L2B_TRIGGER_ID)]

    # Add L2b trigger for audio/ prefix
    configs.append({
        "Id": L2B_TRIGGER_ID,
        "LambdaFunctionArn": lambda_arn,
        "Events": ["s3:ObjectCreated:*"],
        "Filter": {
            "Key": {
                "FilterRules": [{"Name": "prefix", "Value": "audio/"}]
            }
        },
    })

    current["LambdaFunctionConfigurations"] = configs

    s3_client.put_bucket_notification_configuration(
        Bucket=S3_BUCKET,
        NotificationConfiguration=current,
    )
    if L1_TRIGGER_ID in removed:
        print(f"    Removed L1 trigger '{L1_TRIGGER_ID}' (L1 function kept — invoked by L2b as fallback)")
    print(f"    Added L2b trigger: s3://{S3_BUCKET}/audio/ → {FUNCTION_NAME}")
    print(f"    Other notifications preserved: {len(configs) - 1}")

    current["LambdaFunctionConfigurations"] = configs
    s3_client.put_bucket_notification_configuration(
        Bucket=S3_BUCKET,
        NotificationConfiguration=current,
    )
    print(f"    Removed L1 trigger '{L1_TRIGGER_ID}' from s3://{S3_BUCKET}/audio/")


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    print_header("Deploy L2b — gemini-transcription-fraud-analysis")
    print()

    # ── Choose transcription model ────────────────────────────────────────────
    print("  Transcription model:")
    print("    1  Gemini   — speaker labels, PII masking, audio_flag annotation")
    print("    2  Sarvam   — saaras:v3, code-mix support, sarvamai SDK bundled into zip")
    print()
    while True:
        choice = input("  Select (1/2): ").strip()
        if choice == "1":
            transcription_model = "gemini"
            break
        elif choice == "2":
            transcription_model = "sarvam"
            break
        print("  Please enter 1 or 2.")

    print()
    print(f"  Account:       {ACCOUNT_ID}")
    print(f"  Region:        {REGION}")
    print(f"  Bucket:        {S3_BUCKET}")
    print(f"  Function:      {FUNCTION_NAME}")
    print(f"  Runtime:       {RUNTIME}")
    print(f"  Timeout:       {TIMEOUT}s")
    print(f"  Memory:        {MEMORY_SIZE}MB")
    print(f"  Gemini Model:  {GEMINI_MODEL}  (Call 1 audio signals — always Gemini)")
    print(f"  Gemini Fallback: {GEMINI_FALLBACK_MODEL or '(none)'}")
    gemini_key = GEMINI_API_KEY
    print(f"  Gemini Key:    {gemini_key[:8]}{'*' * (len(gemini_key) - 8) if len(gemini_key) > 8 else ''}")
    print(f"  Transcription: {transcription_model.upper()}")
    if transcription_model == "sarvam":
        sarvam_key = SARVAM_API_KEY
        print(f"  Sarvam Key:    {sarvam_key[:8]}{'*' * (len(sarvam_key) - 8) if len(sarvam_key) > 8 else ''}")
        print(f"  Sarvam Model:  {SARVAM_STT_MODEL}")
        print()
        print("  NOTE: sarvamai will be pip-installed and bundled into the zip.")
        print("        This adds ~30s to the deploy step.")

    print()

    # ── Validation ────────────────────────────────────────────────────────────
    if not GEMINI_API_KEY:
        print("  ERROR: GEMINI_API_KEY is empty in deploy.py CONFIG.")
        sys.exit(1)

    if transcription_model == "sarvam" and not SARVAM_API_KEY:
        print("  ERROR: SARVAM_API_KEY is empty in deploy.py CONFIG.")
        sys.exit(1)

    if not os.path.isfile(LAMBDA_FILE):
        print(f"  ERROR: Lambda source not found: {LAMBDA_FILE}")
        sys.exit(1)

    confirm = input("  Proceed? (y/n): ").strip().lower()
    if confirm != "y":
        print("  Cancelled.")
        return

    session       = boto3.Session(region_name=REGION)
    iam_client    = session.client("iam")
    lambda_client = session.client("lambda")
    s3_client     = session.client("s3")

    role_arn = ensure_iam_role(iam_client)
    ensure_lambda(lambda_client, role_arn, transcription_model)

    function   = lambda_client.get_function(FunctionName=FUNCTION_NAME)
    lambda_arn = function["Configuration"]["FunctionArn"]

    ensure_s3_permission(lambda_client)
    ensure_s3_notification(s3_client, lambda_arn)

    print_header("Deployment Complete")
    print(f"  Function:      {FUNCTION_NAME}")
    print(f"  Role:          {ROLE_NAME}")
    print(f"  Transcription: {transcription_model.upper()}")
    print(f"  Trigger:       S3 ObjectCreated on s3://{S3_BUCKET}/audio/")
    print(f"  Output:        s3://{S3_BUCKET}/transcriptions/")
    print()
    print("  Next: upload a test audio file and verify CloudWatch logs.")
    print()


if __name__ == "__main__":
    main()
