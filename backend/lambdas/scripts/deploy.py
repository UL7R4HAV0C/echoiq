"""
Fraud Analytics Pipeline — Deployment Script
=============================================
Uses AWS CLI commands via subprocess. Run from cmd:
    python deploy.py

Edit the CONFIG section below before deploying.
"""

import subprocess
import json
import sys
import os
import time

# Fix Windows console encoding — prevents UnicodeEncodeError for non-ASCII chars
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

# ============================================================
# CONFIGURATION — Edit these values before deploying
# ============================================================
CONFIG = {
    "ACCOUNT_ID": "123456789012",
    "REGION": "ap-south-1",
    "S3_BUCKET": "cn-fraud-analysis",

    # S3 prefixes
    "AUDIO_PREFIX": "audio/",
    "METADATA_PREFIX": "metadata/",
    "TRANSCRIPTIONS_PREFIX": "transcriptions/",
    "TRANSCRIPTIONS_REGIONAL_PREFIX": "transcriptions_regional/",
    "ANALYSIS_PREFIX": "call_analysis/",
    "COMPLIANCE_PREFIX": "compliance/",

    # Lambda settings
    "RUNTIME": "python3.11",
    "MAX_SPEAKER_LABELS": "5",
    "MAX_RETRIES": "3",

    # Gemini API
    "GEMINI_API_KEY":          "REDACTED_GEMINI_API_KEY",
    "GEMINI_MODEL":            "gemini-2.5-flash",
    "GEMINI_FALLBACK_MODEL":   "gemini-2.5-pro",
    "GEMINI_REGIONAL_MODEL":   "gemini-2.5-flash",
    "REGIONAL_LANGUAGE_CODES": "mr-IN,ta-IN,te-IN,bn-IN,gu-IN,kn-IN,ml-IN,or-IN,pa-IN",

    # Sarvam API  (used by L2b when TRANSCRIPTION_MODEL=sarvam)
    # saaras:v3 handles code-mix (Hinglish / mixed-language) calls.
    "SARVAM_API_KEY":       "REDACTED_SARVAM_API_KEY",
    "TRANSCRIPTION_MODEL":  "sarvam",   # "gemini" or "sarvam"
    "SARVAM_STT_MODEL":     "saaras:v3",

    # Bedrock prompt IDs (populated after Step 3)
    "ENHANCE_PROMPT_ID": "OVCBH9J98F",
    "ANALYSIS_PROMPT_ID": "K783CCACNI",
    "COMPLIANCE_PROMPT_ID": "I5KDHUTF94",

    # API Gateway IDs (populated during deployment)
    "UPLOAD_API_ID": "",
    "RESULTS_API_ID": "b8rmuu37w2",
}

# Lambda function names
LAMBDA_NAMES = {
    "L1": "start-transcription-fraud-analysis",
    "L2": "enhance-and-save-fraud-analysis",
    "L3": "receive-and-upload-fraud-analysis",
    "L4": "get-results-fraud-analysis",
    "L5": "call-analysis-fraud-analysis",
    "L6": "compliance-check-fraud-analysis",
    "L7": "regional-analysis-fraud-analysis",
    "L8": "generate-presigned-url-fraud-analysis",
    "L9": "get-full-fraud-analysis",
}

# IAM role names
ROLE_NAMES = {
    "L1": "lambda-start-transcription-fraud-analysis-role",
    "L2": "lambda-enhance-and-save-fraud-analysis-role",
    "L3": "lambda-receive-upload-fraud-analysis-role",
    "L4": "lambda-get-results-fraud-analysis-role",
    "L5": "lambda-call-analysis-fraud-analysis-role",
    "L6": "lambda-compliance-check-fraud-analysis-role",
    "L7": "lambda-regional-analysis-fraud-analysis-role",
    "L8": "lambda-generate-presigned-url-fraud-analysis-role",
    "L9": "lambda-get-full-fraud-analysis-role",
}

# Project root (one level above scripts/)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR  = os.path.join(BASE_DIR, "config")
IAM_DIR     = os.path.join(CONFIG_DIR, "iam")
EVENTS_DIR  = os.path.join(CONFIG_DIR, "events")
PROMPTS_DIR = os.path.join(CONFIG_DIR, "prompts")
LAMBDAS_DIR = os.path.join(BASE_DIR, "lambdas")

# Deployment log (collected for "send to claude" summary)
DEPLOY_LOG = []


# ============================================================
# HELPERS
# ============================================================

def run(cmd, description="", capture=True):
    """Run a command and return output."""
    print(f"  {description}...")
    result = subprocess.run(cmd, shell=True, capture_output=capture, text=True)
    if result.returncode != 0:
        print(f"    FAILED: {result.stderr.strip()[:200]}")
        DEPLOY_LOG.append(f"FAILED: {description}")
        return None
    output = result.stdout.strip() if capture else ""
    print("    Done.")
    DEPLOY_LOG.append(f"OK: {description}")
    return output


def run_json(cmd, description=""):
    """Run a command and parse JSON output."""
    output = run(cmd, description)
    if output:
        try:
            return json.loads(output)
        except json.JSONDecodeError:
            print("  Failed to parse JSON output")
    return None


def replace_placeholders(file_path):
    """Read a config file and replace all placeholders with CONFIG values."""
    with open(file_path, "r", encoding="utf-8") as f:
        content = f.read()

    content = content.replace("<ACCOUNT_ID>", CONFIG["ACCOUNT_ID"])
    content = content.replace("<AWS_REGION>", CONFIG["REGION"])
    content = content.replace("<S3_BUCKET_NAME>", CONFIG["S3_BUCKET"])

    return content


def write_temp_config(file_name, source_dir=None):
    """Write a temp config file with placeholders replaced. Returns temp path."""
    if source_dir is None:
        source_dir = CONFIG_DIR
    source = os.path.join(source_dir, file_name)
    content = replace_placeholders(source)

    temp_path = os.path.join(CONFIG_DIR, f"_temp_{file_name}")
    with open(temp_path, "w", encoding="utf-8") as f:
        f.write(content)

    return temp_path


def clean_temp_files():
    """Remove temporary config files."""
    for f in os.listdir(CONFIG_DIR):
        if f.startswith("_temp_"):
            os.remove(os.path.join(CONFIG_DIR, f))


def create_prompt_from_markdown(name, description, variables, prompt_file, region):
    """Create a Bedrock prompt from a markdown template file."""
    with open(prompt_file, "r", encoding="utf-8") as f:
        prompt_text = f.read()

    variants = [{
        "name": "default",
        "modelId": "global.anthropic.claude-sonnet-4-5-20250929-v1:0",
        "templateType": "TEXT",
        "inferenceConfiguration": {
            "text": {
                "temperature": 0,
                "maxTokens": 16384
            }
        },
        "templateConfiguration": {
            "text": {
                "inputVariables": [{"name": var_name} for var_name in variables],
                "text": prompt_text
            }
        }
    }]

    temp_file = os.path.join(CONFIG_DIR, f"_temp_{name}_variants.json")
    with open(temp_file, "w", encoding="utf-8") as f:
        json.dump(variants, f, ensure_ascii=False)

    output = run_json(
        'aws bedrock-agent create-prompt '
        f'--name "{name}" '
        f'--description "{description}" '
        '--default-variant "default" '
        f'--variants file://"{temp_file}" '
        f'--region {region}',
        f"Creating {name} prompt"
    )

    if os.path.exists(temp_file):
        os.remove(temp_file)

    return output


def zip_lambda(folder_name):
    """Zip a lambda function folder. Returns path to zip file."""
    folder = os.path.join(LAMBDAS_DIR, folder_name)
    zip_path = os.path.join(folder, "function.zip")

    # Use PowerShell to create zip (Windows)
    source = os.path.join(folder, "lambda_function.py")
    cmd = f'powershell Compress-Archive -Path "{source}" -DestinationPath "{zip_path}" -Force'
    run(cmd, f"Zipping {folder_name}")

    return zip_path


def prompt_continue():
    """Ask user to press Enter to continue."""
    input("\n  Press Enter to continue...")


# ============================================================
# DEPLOYMENT STEPS
# ============================================================

def step_0_validate():
    """Step 0: Validate configuration."""
    print("\n" + "=" * 60)
    print("  STEP 0: Validate Configuration")
    print("=" * 60)

    errors = []
    if CONFIG["ACCOUNT_ID"] == "<ACCOUNT_ID>":
        errors.append("ACCOUNT_ID not set")
    if CONFIG["S3_BUCKET"] == "<S3_BUCKET_NAME>":
        errors.append("S3_BUCKET not set")

    if errors:
        print("\n  CONFIG ERRORS:")
        for e in errors:
            print(f"    - {e}")
        print("\n  Edit the CONFIG section at the top of deploy.py first.")
        return False

    # Verify AWS CLI
    output = run("aws sts get-caller-identity", "Checking AWS CLI")
    if not output:
        print("  AWS CLI not configured or not installed.")
        return False

    print("\n  Configuration:")
    print(f"    Account ID: {CONFIG['ACCOUNT_ID']}")
    print(f"    Region:     {CONFIG['REGION']}")
    print(f"    S3 Bucket:  {CONFIG['S3_BUCKET']}")

    return True


def step_1_create_s3():
    """Step 1: Create S3 bucket with public read access."""
    print("\n" + "=" * 60)
    print("  STEP 1: Create S3 Bucket (Public Read)")
    print("=" * 60)

    bucket = CONFIG["S3_BUCKET"]
    region = CONFIG["REGION"]

    run(
        f'aws s3 mb s3://{bucket} --region {region}',
        "Creating S3 bucket"
    )

    run(
        f'aws s3api put-public-access-block --bucket {bucket} '
        '--public-access-block-configuration '
        'BlockPublicAcls=false,IgnorePublicAcls=false,BlockPublicPolicy=false,RestrictPublicBuckets=false',
        "Disabling Block Public Access"
    )

    policy = {
        "Version": "2012-10-17",
        "Statement": [{
            "Sid": "PublicReadGetObject",
            "Effect": "Allow",
            "Principal": "*",
            "Action": "s3:GetObject",
            "Resource": f"arn:aws:s3:::{bucket}/*"
        }]
    }
    policy_temp = os.path.join(CONFIG_DIR, "_temp_bucket_policy.json")
    with open(policy_temp, "w", encoding="utf-8") as f:
        json.dump(policy, f)
    run(
        f'aws s3api put-bucket-policy --bucket {bucket} --policy file://"{policy_temp}"',
        "Setting public read policy"
    )
    if os.path.exists(policy_temp):
        os.remove(policy_temp)

    # Create folder prefixes
    for prefix in [
        CONFIG["AUDIO_PREFIX"],
        CONFIG["METADATA_PREFIX"],
        CONFIG["TRANSCRIPTIONS_PREFIX"],
        CONFIG["TRANSCRIPTIONS_REGIONAL_PREFIX"],
        CONFIG["ANALYSIS_PREFIX"],
        CONFIG["COMPLIANCE_PREFIX"],
    ]:
        run(
            f'aws s3api put-object --bucket {bucket} --key {prefix}',
            f"Creating {prefix} folder"
        )

    print(f"\n  Bucket ready: https://{bucket}.s3.{region}.amazonaws.com/")


def step_2_create_iam():
    """Step 2: Create IAM roles for all lambdas."""
    print("\n" + "=" * 60)
    print("  STEP 2: Create IAM Roles")
    print("=" * 60)

    trust_policy = os.path.join(IAM_DIR, "trust-policy.json")

    for key, role_name in ROLE_NAMES.items():
        num = key[1]
        perm_file = f"lambda{num}-permissions.json"
        temp_perm = write_temp_config(perm_file, IAM_DIR)

        run(
            f'aws iam create-role --role-name {role_name} '
            f'--assume-role-policy-document file://"{trust_policy}"',
            f"Creating role: {role_name}"
        )

        run(
            f'aws iam put-role-policy --role-name {role_name} '
            f'--policy-name lambda{num}-permissions '
            f'--policy-document file://"{temp_perm}"',
            f"Attaching permissions to {role_name}"
        )

    clean_temp_files()

    print("\n  Waiting 10 seconds for IAM propagation...")
    time.sleep(10)


def step_3_create_prompts():
    """Step 3: Create Bedrock prompts."""
    print("\n" + "=" * 60)
    print("  STEP 3: Create Bedrock Prompts")
    print("=" * 60)

    region = CONFIG["REGION"]

    # Enhancement prompt
    enhance_file = os.path.join(PROMPTS_DIR, "enhance-transcript-prompt.json")
    with open(enhance_file, "r", encoding="utf-8") as f:
        enhance_config = json.load(f)

    enhance_temp = os.path.join(CONFIG_DIR, "_temp_enhance_variants.json")
    with open(enhance_temp, "w", encoding="utf-8") as f:
        json.dump(enhance_config["variants"], f, ensure_ascii=True)

    output = run_json(
        'aws bedrock-agent create-prompt '
        f'--name "{enhance_config["name"]}" '
        f'--description "{enhance_config["description"]}" '
        f'--default-variant "{enhance_config["defaultVariant"]}" '
        f'--variants file://"{enhance_temp}" '
        f'--region {region}',
        "Creating enhance-transcript prompt"
    )
    if os.path.exists(enhance_temp):
        os.remove(enhance_temp)

    if output:
        CONFIG["ENHANCE_PROMPT_ID"] = output.get("id", "")
        print(f"  Enhance Prompt ID: {CONFIG['ENHANCE_PROMPT_ID']}")

    # Fraud analysis prompt
    analysis_file = os.path.join(PROMPTS_DIR, "fraud-analysis-prompt.json")
    with open(analysis_file, "r", encoding="utf-8") as f:
        analysis_config = json.load(f)

    analysis_temp = os.path.join(CONFIG_DIR, "_temp_analysis_variants.json")
    with open(analysis_temp, "w", encoding="utf-8") as f:
        json.dump(analysis_config["variants"], f, ensure_ascii=True)

    output = run_json(
        'aws bedrock-agent create-prompt '
        f'--name "{analysis_config["name"]}" '
        f'--description "{analysis_config["description"]}" '
        f'--default-variant "{analysis_config["defaultVariant"]}" '
        f'--variants file://"{analysis_temp}" '
        f'--region {region}',
        "Creating fraud-analysis prompt"
    )
    if os.path.exists(analysis_temp):
        os.remove(analysis_temp)

    if output:
        CONFIG["ANALYSIS_PROMPT_ID"] = output.get("id", "")
        print(f"  Analysis Prompt ID: {CONFIG['ANALYSIS_PROMPT_ID']}")

    # Compliance prompt
    compliance_prompt_file = os.path.join(BASE_DIR, "docs", "fraud_compliance_prompt.md")
    output = create_prompt_from_markdown(
        "fraud-compliance",
        "Audits fraud investigation calls for compliance and quality standards",
        ["transcription", "total_duration", "speaker_count"],
        compliance_prompt_file,
        region
    )
    if output:
        CONFIG["COMPLIANCE_PROMPT_ID"] = output.get("id", "")
        print(f"  Compliance Prompt ID: {CONFIG['COMPLIANCE_PROMPT_ID']}")

    if (
        not CONFIG["ENHANCE_PROMPT_ID"]
        or not CONFIG["ANALYSIS_PROMPT_ID"]
        or not CONFIG["COMPLIANCE_PROMPT_ID"]
    ):
        print("\n  WARNING: Prompt IDs not captured. You may need to create prompts manually.")
        print("  Go to AWS Console > Bedrock > Prompt Management and create them.")
        CONFIG["ENHANCE_PROMPT_ID"] = input("  Enter Enhance Prompt ID: ").strip()
        CONFIG["ANALYSIS_PROMPT_ID"] = input("  Enter Analysis Prompt ID: ").strip()
        CONFIG["COMPLIANCE_PROMPT_ID"] = input("  Enter Compliance Prompt ID: ").strip()


def step_4_deploy_lambdas():
    """Step 4: Deploy all Lambda functions."""
    print("\n" + "=" * 60)
    print("  STEP 4: Deploy Lambda Functions")
    print("=" * 60)

    region = CONFIG["REGION"]
    account = CONFIG["ACCOUNT_ID"]
    bucket = CONFIG["S3_BUCKET"]

    # Lambda 1: start-transcription
    zip_path = zip_lambda("start-transcription-fraud-analysis")
    run(
        'aws lambda create-function '
        f'--function-name {LAMBDA_NAMES["L1"]} '
        f'--runtime {CONFIG["RUNTIME"]} '
        f'--role arn:aws:iam::{account}:role/{ROLE_NAMES["L1"]} '
        '--handler lambda_function.lambda_handler '
        f'--zip-file fileb://"{zip_path}" '
        f'--timeout 30 --memory-size 128 --region {region}',
        "Deploying Lambda 1 (start-transcription)"
    )
    run(
        'aws lambda update-function-configuration '
        f'--function-name {LAMBDA_NAMES["L1"]} '
        f'--environment "Variables={{S3_BUCKET={CONFIG["S3_BUCKET"]},'
        f'INPUT_PREFIX={CONFIG["AUDIO_PREFIX"]},'
        f'MAX_SPEAKER_LABELS={CONFIG["MAX_SPEAKER_LABELS"]}}}" '
        f'--region {region}',
        "Setting Lambda 1 env vars"
    )

    # Lambda 2: enhance-and-save
    zip_path = zip_lambda("enhance-and-save-fraud-analysis")
    enhance_arn = f"arn:aws:bedrock:{region}:{account}:prompt/{CONFIG['ENHANCE_PROMPT_ID']}"
    run(
        'aws lambda create-function '
        f'--function-name {LAMBDA_NAMES["L2"]} '
        f'--runtime {CONFIG["RUNTIME"]} '
        f'--role arn:aws:iam::{account}:role/{ROLE_NAMES["L2"]} '
        '--handler lambda_function.lambda_handler '
        f'--zip-file fileb://"{zip_path}" '
        f'--timeout 600 --memory-size 256 --region {region}',
        "Deploying Lambda 2 (enhance-and-save)"
    )
    l2_env = {
        "Variables": {
            "S3_BUCKET": bucket,
            "OUTPUT_PREFIX": CONFIG["TRANSCRIPTIONS_PREFIX"],
            "REGIONAL_OUTPUT_PREFIX": CONFIG["TRANSCRIPTIONS_REGIONAL_PREFIX"],
            "REGIONAL_LANGUAGE_CODES": CONFIG["REGIONAL_LANGUAGE_CODES"],
            "ENHANCE_PROMPT_ARN": enhance_arn,
            "ENHANCE_PROMPT_VERSION": "DRAFT",
            "MAX_RETRIES": str(CONFIG["MAX_RETRIES"]),
            "GEMINI_API_KEY": CONFIG["GEMINI_API_KEY"],
            "GEMINI_MODEL": CONFIG["GEMINI_MODEL"],
        }
    }
    l2_env_file = os.path.join(CONFIG_DIR, "_temp_l2_env.json")
    with open(l2_env_file, "w", encoding="utf-8") as f:
        json.dump(l2_env, f)
    run(
        'aws lambda update-function-configuration '
        f'--function-name {LAMBDA_NAMES["L2"]} '
        f'--environment file://"{l2_env_file}" '
        '--memory-size 512 '
        f'--region {region}',
        "Setting Lambda 2 env vars"
    )

    # Lambda 3: receive-and-upload
    zip_path = zip_lambda("receive-and-upload-fraud-analysis")
    run(
        'aws lambda create-function '
        f'--function-name {LAMBDA_NAMES["L3"]} '
        f'--runtime {CONFIG["RUNTIME"]} '
        f'--role arn:aws:iam::{account}:role/{ROLE_NAMES["L3"]} '
        '--handler lambda_function.lambda_handler '
        f'--zip-file fileb://"{zip_path}" '
        f'--timeout 120 --memory-size 256 --region {region}',
        "Deploying Lambda 3 (receive-and-upload)"
    )
    run(
        'aws lambda update-function-configuration '
        f'--function-name {LAMBDA_NAMES["L3"]} '
        f'--environment "Variables={{S3_BUCKET={bucket},'
        f'S3_INPUT_PREFIX={CONFIG["AUDIO_PREFIX"]}}}" '
        f'--region {region}',
        "Setting Lambda 3 env vars"
    )

    # Lambda 4: get-results
    zip_path = zip_lambda("get-results-fraud-analysis")
    run(
        'aws lambda create-function '
        f'--function-name {LAMBDA_NAMES["L4"]} '
        f'--runtime {CONFIG["RUNTIME"]} '
        f'--role arn:aws:iam::{account}:role/{ROLE_NAMES["L4"]} '
        '--handler lambda_function.lambda_handler '
        f'--zip-file fileb://"{zip_path}" '
        f'--timeout 30 --memory-size 128 --region {region}',
        "Deploying Lambda 4 (get-results)"
    )
    run(
        'aws lambda update-function-configuration '
        f'--function-name {LAMBDA_NAMES["L4"]} '
        f'--environment "Variables={{REGION={region},'
        f'S3_BUCKET={bucket},'
        f'TRANSCRIPTIONS_PREFIX={CONFIG["TRANSCRIPTIONS_PREFIX"]},'
        f'ANALYSIS_PREFIX={CONFIG["ANALYSIS_PREFIX"]},'
        f'COMPLIANCE_PREFIX={CONFIG["COMPLIANCE_PREFIX"]},'
        f'AUDIO_PREFIX={CONFIG["AUDIO_PREFIX"]}}}" '
        f'--region {region}',
        "Setting Lambda 4 env vars"
    )

    # Lambda 5: fraud-analysis
    zip_path = zip_lambda("call-analysis-fraud-analysis")
    analysis_arn = f"arn:aws:bedrock:{region}:{account}:prompt/{CONFIG['ANALYSIS_PROMPT_ID']}"
    run(
        'aws lambda create-function '
        f'--function-name {LAMBDA_NAMES["L5"]} '
        f'--runtime {CONFIG["RUNTIME"]} '
        f'--role arn:aws:iam::{account}:role/{ROLE_NAMES["L5"]} '
        '--handler lambda_function.lambda_handler '
        f'--zip-file fileb://"{zip_path}" '
        f'--timeout 600 --memory-size 256 --region {region}',
        "Deploying Lambda 5 (fraud-analysis)"
    )
    run(
        'aws lambda update-function-configuration '
        f'--function-name {LAMBDA_NAMES["L5"]} '
        f'--environment "Variables={{S3_BUCKET={bucket},'
        f'INPUT_PREFIX={CONFIG["TRANSCRIPTIONS_PREFIX"]},'
        f'OUTPUT_PREFIX={CONFIG["ANALYSIS_PREFIX"]},'
        f'PROMPT_ARN={analysis_arn},'
        'PROMPT_VERSION=DRAFT,'
        f'MAX_RETRIES={CONFIG["MAX_RETRIES"]}}}" '
        f'--region {region}',
        "Setting Lambda 5 env vars"
    )

    # Lambda 6: compliance-check
    zip_path = zip_lambda("compliance-check-fraud-analysis")
    compliance_arn = f"arn:aws:bedrock:{region}:{account}:prompt/{CONFIG['COMPLIANCE_PROMPT_ID']}"
    run(
        'aws lambda create-function '
        f'--function-name {LAMBDA_NAMES["L6"]} '
        f'--runtime {CONFIG["RUNTIME"]} '
        f'--role arn:aws:iam::{account}:role/{ROLE_NAMES["L6"]} '
        '--handler lambda_function.lambda_handler '
        f'--zip-file fileb://"{zip_path}" '
        f'--timeout 600 --memory-size 256 --region {region}',
        "Deploying Lambda 6 (compliance-check)"
    )
    run(
        'aws lambda update-function-configuration '
        f'--function-name {LAMBDA_NAMES["L6"]} '
        f'--environment "Variables={{AWS_REGION={region},'
        f'S3_BUCKET={bucket},'
        f'INPUT_PREFIX={CONFIG["TRANSCRIPTIONS_PREFIX"]},'
        f'OUTPUT_PREFIX={CONFIG["COMPLIANCE_PREFIX"]},'
        f'PROMPT_ARN={compliance_arn},'
        'PROMPT_VERSION=DRAFT,'
        f'MAX_RETRIES={CONFIG["MAX_RETRIES"]}}}" '
        f'--region {region}',
        "Setting Lambda 6 env vars"
    )

    # Lambda 7: regional-analysis
    zip_path = zip_lambda("regional-analysis-fraud-analysis")
    run(
        'aws lambda create-function '
        f'--function-name {LAMBDA_NAMES["L7"]} '
        f'--runtime {CONFIG["RUNTIME"]} '
        f'--role arn:aws:iam::{account}:role/{ROLE_NAMES["L7"]} '
        '--handler lambda_function.lambda_handler '
        f'--zip-file fileb://"{zip_path}" '
        f'--timeout 600 --memory-size 512 --region {region}',
        "Deploying Lambda 7 (regional-analysis)"
    )
    run(
        'aws lambda update-function-configuration '
        f'--function-name {LAMBDA_NAMES["L7"]} '
        f'--environment "Variables={{AWS_REGION={region},'
        f'S3_BUCKET={bucket},'
        f'INPUT_PREFIX={CONFIG["TRANSCRIPTIONS_REGIONAL_PREFIX"]},'
        f'OUTPUT_PREFIX={CONFIG["TRANSCRIPTIONS_PREFIX"]},'
        f'GEMINI_API_KEY={CONFIG["GEMINI_API_KEY"]},'
        f'GEMINI_REGIONAL_MODEL={CONFIG["GEMINI_REGIONAL_MODEL"]}}}" '
        f'--region {region}',
        "Setting Lambda 7 env vars"
    )

    # Lambda 8: generate-presigned-url
    zip_path = zip_lambda("generate-presigned-url-fraud-analysis")
    run(
        'aws lambda create-function '
        f'--function-name {LAMBDA_NAMES["L8"]} '
        f'--runtime {CONFIG["RUNTIME"]} '
        f'--role arn:aws:iam::{account}:role/{ROLE_NAMES["L8"]} '
        '--handler lambda_function.lambda_handler '
        f'--zip-file fileb://"{zip_path}" '
        f'--timeout 10 --memory-size 128 --region {region}',
        "Deploying Lambda 8 (generate-presigned-url)"
    )
    run(
        'aws lambda update-function-configuration '
        f'--function-name {LAMBDA_NAMES["L8"]} '
        f'--environment "Variables={{S3_BUCKET={bucket},'
        f'S3_INPUT_PREFIX={CONFIG["AUDIO_PREFIX"]},'
        'URL_EXPIRY=900}}" '
        f'--region {region}',
        "Setting Lambda 8 env vars"
    )

    # Lambda 9: get-full
    zip_path = zip_lambda("get-full-fraud-analysis")
    run(
        'aws lambda create-function '
        f'--function-name {LAMBDA_NAMES["L9"]} '
        f'--runtime {CONFIG["RUNTIME"]} '
        f'--role arn:aws:iam::{account}:role/{ROLE_NAMES["L9"]} '
        '--handler lambda_function.lambda_handler '
        f'--zip-file fileb://"{zip_path}" '
        f'--timeout 30 --memory-size 128 --region {region}',
        "Deploying Lambda 9 (get-full)"
    )
    run(
        'aws lambda update-function-configuration '
        f'--function-name {LAMBDA_NAMES["L9"]} '
        f'--environment "Variables={{REGION={region},'
        f'S3_BUCKET={bucket},'
        f'METADATA_PREFIX={CONFIG["METADATA_PREFIX"]},'
        f'TRANSCRIPTIONS_PREFIX={CONFIG["TRANSCRIPTIONS_PREFIX"]},'
        f'ANALYSIS_PREFIX={CONFIG["ANALYSIS_PREFIX"]},'
        f'COMPLIANCE_PREFIX={CONFIG["COMPLIANCE_PREFIX"]},'
        f'AUDIO_PREFIX={CONFIG["AUDIO_PREFIX"]}}}" '
        f'--region {region}',
        "Setting Lambda 9 env vars"
    )


def step_5_setup_triggers():
    """Step 5: Configure S3 triggers and EventBridge."""
    print("\n" + "=" * 60)
    print("  STEP 5: Configure Triggers (S3 + EventBridge)")
    print("=" * 60)

    region = CONFIG["REGION"]
    account = CONFIG["ACCOUNT_ID"]
    bucket = CONFIG["S3_BUCKET"]

    # S3 trigger permissions for Lambda 1, Lambda 5, Lambda 6, and Lambda 7
    for lkey, name in [("L1", LAMBDA_NAMES["L1"]), ("L5", LAMBDA_NAMES["L5"]), ("L6", LAMBDA_NAMES["L6"]), ("L7", LAMBDA_NAMES["L7"])]:
        run(
            'aws lambda add-permission '
            f'--function-name {name} '
            f'--statement-id s3-trigger-{lkey.lower()} '
            '--action lambda:InvokeFunction '
            '--principal s3.amazonaws.com '
            f'--source-arn arn:aws:s3:::{bucket} '
            f'--source-account {account} '
            f'--region {region}',
            f"Adding S3 permission for {name}"
        )

    # S3 notification config
    temp_notification = write_temp_config("s3-notification.json", EVENTS_DIR)
    run(
        'aws s3api put-bucket-notification-configuration '
        f'--bucket {bucket} '
        f'--notification-configuration file://"{temp_notification}"',
        "Configuring S3 triggers"
    )

    # EventBridge rule for Transcribe completion
    event_pattern = os.path.join(EVENTS_DIR, "event-pattern.json")
    run(
        'aws events put-rule '
        '--name transcribe-job-completed-fraud-analysis '
        f'--event-pattern file://"{event_pattern}" '
        f'--region {region}',
        "Creating EventBridge rule"
    )

    # EventBridge permission for Lambda 2
    run(
        'aws lambda add-permission '
        f'--function-name {LAMBDA_NAMES["L2"]} '
        '--statement-id eventbridge-trigger '
        '--action lambda:InvokeFunction '
        '--principal events.amazonaws.com '
        f'--source-arn arn:aws:events:{region}:{account}:rule/transcribe-job-completed-fraud-analysis '
        f'--region {region}',
        "Adding EventBridge permission for Lambda 2"
    )

    # EventBridge target
    temp_target = write_temp_config("event-target.json", EVENTS_DIR)
    run(
        'aws events put-targets '
        '--rule transcribe-job-completed-fraud-analysis '
        f'--targets file://"{temp_target}" '
        f'--region {region}',
        "Setting EventBridge target to Lambda 2"
    )

    clean_temp_files()


def step_6_create_upload_api():
    """Step 6: Create Upload API Gateway with x-api-key."""
    print("\n" + "=" * 60)
    print("  STEP 6: Create Upload API Gateway")
    print("=" * 60)

    region = CONFIG["REGION"]
    account = CONFIG["ACCOUNT_ID"]

    # Create REST API
    output = run_json(
        'aws apigateway create-rest-api '
        '--name "audio-upload-api-fraud-analysis" '
        f'--region {region}',
        "Creating Upload REST API"
    )
    if not output:
        return
    api_id = output["id"]
    CONFIG["UPLOAD_API_ID"] = api_id
    print(f"  Upload API ID: {api_id}")

    # Get root resource
    output = run_json(
        f'aws apigateway get-resources --rest-api-id {api_id} --region {region}',
        "Getting root resource ID"
    )
    root_id = output["items"][0]["id"]

    # Create /upload resource
    output = run_json(
        'aws apigateway create-resource '
        f'--rest-api-id {api_id} --parent-id {root_id} --path-part upload '
        f'--region {region}',
        "Creating /upload resource"
    )
    upload_id = output["id"]

    # Create API key and usage plan
    key_output = run_json(
        'aws apigateway create-api-key '
        '--name "upload-api-key-fraud-analysis" --enabled '
        f'--region {region}',
        "Creating API key"
    )
    api_key_id = key_output["id"] if key_output else ""
    api_key_value = key_output.get("value", "") if key_output else ""

    # Create POST method with API key required
    run(
        'aws apigateway put-method '
        f'--rest-api-id {api_id} --resource-id {upload_id} '
        '--http-method POST --authorization-type NONE '
        '--api-key-required '
        f'--region {region}',
        "Creating POST method (API key required)"
    )

    # Lambda integration
    run(
        'aws apigateway put-integration '
        f'--rest-api-id {api_id} --resource-id {upload_id} '
        '--http-method POST --type AWS_PROXY --integration-http-method POST '
        f'--uri arn:aws:apigateway:{region}:lambda:path/2015-03-31/functions/'
        f'arn:aws:lambda:{region}:{account}:function:{LAMBDA_NAMES["L3"]}/invocations '
        f'--region {region}',
        "Creating Lambda integration for POST /upload"
    )

    # Lambda permission
    run(
        'aws lambda add-permission '
        f'--function-name {LAMBDA_NAMES["L3"]} '
        '--statement-id apigateway-upload '
        '--action lambda:InvokeFunction '
        '--principal apigateway.amazonaws.com '
        f'--source-arn arn:aws:execute-api:{region}:{account}:{api_id}/*/POST/upload '
        f'--region {region}',
        "Adding API Gateway permission for Lambda 3"
    )

    # OPTIONS for CORS
    setup_cors(api_id, upload_id, "POST,OPTIONS", region)

    # Create /presigned-url resource
    output = run_json(
        'aws apigateway create-resource '
        f'--rest-api-id {api_id} --parent-id {root_id} --path-part presigned-url '
        f'--region {region}',
        "Creating /presigned-url resource"
    )
    presigned_url_id = output["id"]

    # Create GET method with API key required
    run(
        'aws apigateway put-method '
        f'--rest-api-id {api_id} --resource-id {presigned_url_id} '
        '--http-method GET --authorization-type NONE '
        '--api-key-required '
        f'--region {region}',
        "Creating GET method for /presigned-url (API key required)"
    )

    # Lambda integration for L8
    run(
        'aws apigateway put-integration '
        f'--rest-api-id {api_id} --resource-id {presigned_url_id} '
        '--http-method GET --type AWS_PROXY --integration-http-method POST '
        f'--uri arn:aws:apigateway:{region}:lambda:path/2015-03-31/functions/'
        f'arn:aws:lambda:{region}:{account}:function:{LAMBDA_NAMES["L8"]}/invocations '
        f'--region {region}',
        "Creating Lambda integration for GET /presigned-url"
    )

    # Lambda permission for API Gateway to invoke L8
    run(
        'aws lambda add-permission '
        f'--function-name {LAMBDA_NAMES["L8"]} '
        '--statement-id apigateway-presigned-url '
        '--action lambda:InvokeFunction '
        '--principal apigateway.amazonaws.com '
        f'--source-arn arn:aws:execute-api:{region}:{account}:{api_id}/*/GET/presigned-url '
        f'--region {region}',
        "Adding API Gateway permission for Lambda 8"
    )

    # OPTIONS for CORS on /presigned-url
    setup_cors(api_id, presigned_url_id, "GET,OPTIONS", region)

    # Deploy
    run(
        f'aws apigateway create-deployment --rest-api-id {api_id} --stage-name prod --region {region}',
        "Deploying Upload API to prod"
    )

    # Create usage plan and associate API key
    plan_output = run_json(
        'aws apigateway create-usage-plan '
        '--name "upload-plan-fraud-analysis" '
        f'--api-stages apiId={api_id},stage=prod '
        f'--region {region}',
        "Creating usage plan"
    )
    if plan_output and api_key_id:
        plan_id = plan_output["id"]
        run(
            'aws apigateway create-usage-plan-key '
            f'--usage-plan-id {plan_id} --key-id {api_key_id} --key-type API_KEY '
            f'--region {region}',
            "Associating API key with usage plan"
        )

    print(f"\n  Upload API: https://{api_id}.execute-api.{region}.amazonaws.com/prod/upload")
    if api_key_value:
        print(f"  API Key: {api_key_value}")


def step_7_create_results_api():
    """Step 7: Create Results API Gateway with x-api-key."""
    print("\n" + "=" * 60)
    print("  STEP 7: Create Results API Gateway")
    print("=" * 60)

    region = CONFIG["REGION"]
    account = CONFIG["ACCOUNT_ID"]

    # Create REST API
    output = run_json(
        'aws apigateway create-rest-api '
        '--name "results-api-fraud-analysis" '
        f'--region {region}',
        "Creating Results REST API"
    )
    if not output:
        return
    api_id = output["id"]
    CONFIG["RESULTS_API_ID"] = api_id
    print(f"  Results API ID: {api_id}")

    output = run_json(
        f'aws apigateway get-resources --rest-api-id {api_id} --region {region}',
        "Getting root resource ID"
    )
    root_id = output["items"][0]["id"]

    lambda_uri = (
        f"arn:aws:apigateway:{region}:lambda:path/2015-03-31/functions/"
        f"arn:aws:lambda:{region}:{account}:function:{LAMBDA_NAMES['L4']}/invocations"
    )

    # ---- /results/{alert_id} ----
    output = run_json(
        'aws apigateway create-resource '
        f'--rest-api-id {api_id} --parent-id {root_id} --path-part results '
        f'--region {region}',
        "Creating /results resource"
    )
    results_id = output["id"]

    output = run_json(
        'aws apigateway create-resource '
        f'--rest-api-id {api_id} --parent-id {results_id} '
        f'--path-part "{{alert_id}}" --region {region}',
        "Creating /results/{alert_id} resource"
    )
    results_alertid_id = output["id"]

    run(
        'aws apigateway put-method '
        f'--rest-api-id {api_id} --resource-id {results_alertid_id} '
        '--http-method GET --authorization-type NONE --api-key-required '
        f'--region {region}',
        "Creating GET /results/{alert_id}"
    )
    run(
        'aws apigateway put-integration '
        f'--rest-api-id {api_id} --resource-id {results_alertid_id} '
        '--http-method GET --type AWS_PROXY --integration-http-method POST '
        f'--uri {lambda_uri} --region {region}',
        "Lambda integration for GET /results/{alert_id}"
    )
    setup_cors(api_id, results_alertid_id, "GET,OPTIONS", region)

    # ---- /analysis/{alert_id} ----
    output = run_json(
        'aws apigateway create-resource '
        f'--rest-api-id {api_id} --parent-id {root_id} --path-part analysis '
        f'--region {region}',
        "Creating /analysis resource"
    )
    analysis_id = output["id"]

    output = run_json(
        'aws apigateway create-resource '
        f'--rest-api-id {api_id} --parent-id {analysis_id} '
        f'--path-part "{{alert_id}}" --region {region}',
        "Creating /analysis/{alert_id} resource"
    )
    analysis_alertid_id = output["id"]

    run(
        'aws apigateway put-method '
        f'--rest-api-id {api_id} --resource-id {analysis_alertid_id} '
        '--http-method GET --authorization-type NONE --api-key-required '
        f'--region {region}',
        "Creating GET /analysis/{alert_id}"
    )
    run(
        'aws apigateway put-integration '
        f'--rest-api-id {api_id} --resource-id {analysis_alertid_id} '
        '--http-method GET --type AWS_PROXY --integration-http-method POST '
        f'--uri {lambda_uri} --region {region}',
        "Lambda integration for GET /analysis/{alert_id}"
    )
    setup_cors(api_id, analysis_alertid_id, "GET,OPTIONS", region)

    # Lambda permissions for all routes
    for sid, path in [("results-alertid", "results/*"), ("analysis-alertid", "analysis/*")]:
        run(
            'aws lambda add-permission '
            f'--function-name {LAMBDA_NAMES["L4"]} '
            f'--statement-id apigateway-{sid} '
            '--action lambda:InvokeFunction '
            '--principal apigateway.amazonaws.com '
            f'--source-arn arn:aws:execute-api:{region}:{account}:{api_id}/*/GET/{path} '
            f'--region {region}',
            f"Adding permission for GET /{path}"
        )

    # Deploy
    run(
        f'aws apigateway create-deployment --rest-api-id {api_id} --stage-name prod --region {region}',
        "Deploying Results API to prod"
    )

    # Create API key and usage plan for results
    key_output = run_json(
        'aws apigateway create-api-key '
        '--name "results-api-key-fraud-analysis" --enabled '
        f'--region {region}',
        "Creating Results API key"
    )
    api_key_id = key_output["id"] if key_output else ""
    api_key_value = key_output.get("value", "") if key_output else ""

    plan_output = run_json(
        'aws apigateway create-usage-plan '
        '--name "results-plan-fraud-analysis" '
        f'--api-stages apiId={api_id},stage=prod '
        f'--region {region}',
        "Creating usage plan for results"
    )
    if plan_output and api_key_id:
        plan_id = plan_output["id"]
        run(
            'aws apigateway create-usage-plan-key '
            f'--usage-plan-id {plan_id} --key-id {api_key_id} --key-type API_KEY '
            f'--region {region}',
            "Associating API key with results usage plan"
        )

    print("\n  Results API:")
    print(f"    GET https://{api_id}.execute-api.{region}.amazonaws.com/prod/results/{{alert_id}}")
    print(f"    GET https://{api_id}.execute-api.{region}.amazonaws.com/prod/analysis/{{alert_id}}")
    if api_key_value:
        print(f"  API Key: {api_key_value}")


def step_7b_add_full_route():
    """Step 7b: Add /full/{alert_id} route to an existing Results API Gateway.

    Run this when the Results API already exists (e.g. b8rmuu37w2).
    Set CONFIG["RESULTS_API_ID"] before running.
    """
    print("\n" + "=" * 60)
    print("  STEP 7b: Add /full/{alert_id} to Existing Results API")
    print("=" * 60)

    region = CONFIG["REGION"]
    account = CONFIG["ACCOUNT_ID"]
    api_id = CONFIG["RESULTS_API_ID"]

    if not api_id:
        api_id = input("  Enter Results API ID (e.g. b8rmuu37w2): ").strip()
        if not api_id:
            print("  No API ID provided. Aborting.")
            return
        CONFIG["RESULTS_API_ID"] = api_id

    # Get root resource ID
    output = run_json(
        f'aws apigateway get-resources --rest-api-id {api_id} --region {region}',
        "Getting root resource ID"
    )
    if not output:
        return
    root_id = next(item["id"] for item in output["items"] if item["path"] == "/")

    full_uri = (
        f"arn:aws:apigateway:{region}:lambda:path/2015-03-31/functions/"
        f"arn:aws:lambda:{region}:{account}:function:{LAMBDA_NAMES['L9']}/invocations"
    )

    # /full resource
    output = run_json(
        'aws apigateway create-resource '
        f'--rest-api-id {api_id} --parent-id {root_id} --path-part full '
        f'--region {region}',
        "Creating /full resource"
    )
    if not output:
        return
    full_id = output["id"]

    # /full/{alert_id} resource
    output = run_json(
        'aws apigateway create-resource '
        f'--rest-api-id {api_id} --parent-id {full_id} '
        f'--path-part "{{alert_id}}" --region {region}',
        "Creating /full/{alert_id} resource"
    )
    if not output:
        return
    full_alertid_id = output["id"]

    # GET method
    run(
        'aws apigateway put-method '
        f'--rest-api-id {api_id} --resource-id {full_alertid_id} '
        '--http-method GET --authorization-type NONE --api-key-required '
        f'--region {region}',
        "Creating GET /full/{alert_id}"
    )

    # Lambda proxy integration
    run(
        'aws apigateway put-integration '
        f'--rest-api-id {api_id} --resource-id {full_alertid_id} '
        '--http-method GET --type AWS_PROXY --integration-http-method POST '
        f'--uri {full_uri} --region {region}',
        "Lambda integration for GET /full/{alert_id}"
    )

    # Lambda invoke permission for API Gateway
    run(
        'aws lambda add-permission '
        f'--function-name {LAMBDA_NAMES["L9"]} '
        '--statement-id apigateway-full-alertid '
        '--action lambda:InvokeFunction '
        '--principal apigateway.amazonaws.com '
        f'--source-arn arn:aws:execute-api:{region}:{account}:{api_id}/*/GET/full/* '
        f'--region {region}',
        "Adding Lambda permission for GET /full/{alert_id}"
    )

    # CORS (OPTIONS mock integration) — uses temp files, same as setup_cors()
    setup_cors(api_id, full_alertid_id, "GET,OPTIONS", region)

    # Deploy to prod
    run(
        f'aws apigateway create-deployment --rest-api-id {api_id} --stage-name prod --region {region}',
        "Deploying to prod"
    )

    print("\n  Full endpoint live:")
    print(f"    GET https://{api_id}.execute-api.{region}.amazonaws.com/prod/full/{{alert_id}}")


def setup_cors(api_id, resource_id, methods, region):
    """Set up CORS for a resource (OPTIONS method with mock integration)."""
    temp_dir = os.path.join(BASE_DIR, "config")

    run(
        'aws apigateway put-method '
        f'--rest-api-id {api_id} --resource-id {resource_id} '
        '--http-method OPTIONS --authorization-type NONE '
        f'--region {region}',
        "Creating OPTIONS method for CORS"
    )

    # Write request-templates to temp file
    req_templates = {"application/json": '{"statusCode": 200}'}
    req_temp = os.path.join(temp_dir, "_temp_cors_req.json")
    with open(req_temp, "w", encoding="utf-8") as f:
        json.dump(req_templates, f)
    run(
        'aws apigateway put-integration '
        f'--rest-api-id {api_id} --resource-id {resource_id} '
        '--http-method OPTIONS --type MOCK '
        f'--request-templates file://"{req_temp}" '
        f'--region {region}',
        "Creating MOCK integration for OPTIONS"
    )
    if os.path.exists(req_temp):
        os.remove(req_temp)

    # Write response-parameters to temp file
    resp_params = {
        "method.response.header.Access-Control-Allow-Headers": False,
        "method.response.header.Access-Control-Allow-Methods": False,
        "method.response.header.Access-Control-Allow-Origin": False
    }
    resp_temp = os.path.join(temp_dir, "_temp_cors_resp.json")
    with open(resp_temp, "w", encoding="utf-8") as f:
        json.dump(resp_params, f)
    run(
        'aws apigateway put-method-response '
        f'--rest-api-id {api_id} --resource-id {resource_id} '
        '--http-method OPTIONS --status-code 200 '
        f'--response-parameters file://"{resp_temp}" '
        f'--region {region}',
        "Creating OPTIONS method response"
    )
    if os.path.exists(resp_temp):
        os.remove(resp_temp)

    # Write integration response-parameters to temp file
    int_resp_params = {
        "method.response.header.Access-Control-Allow-Headers": "'Content-Type,x-api-key'",
        "method.response.header.Access-Control-Allow-Methods": f"'{methods}'",
        "method.response.header.Access-Control-Allow-Origin": "'*'"
    }
    int_resp_temp = os.path.join(temp_dir, "_temp_cors_int_resp.json")
    with open(int_resp_temp, "w", encoding="utf-8") as f:
        json.dump(int_resp_params, f)
    run(
        'aws apigateway put-integration-response '
        f'--rest-api-id {api_id} --resource-id {resource_id} '
        '--http-method OPTIONS --status-code 200 '
        f'--response-parameters file://"{int_resp_temp}" '
        f'--region {region}',
        "Creating OPTIONS integration response"
    )
    if os.path.exists(int_resp_temp):
        os.remove(int_resp_temp)


# ============================================================
# UPDATE LAMBDA CODE (for re-deployments)
# ============================================================

def update_lambda(lambda_key, folder_name):
    """Update a single lambda function code."""
    region = CONFIG["REGION"]
    zip_path = zip_lambda(folder_name)
    run(
        'aws lambda update-function-code '
        f'--function-name {LAMBDA_NAMES[lambda_key]} '
        f'--zip-file fileb://"{zip_path}" '
        f'--region {region}',
        f"Updating {LAMBDA_NAMES[lambda_key]}"
    )


def step_update_all_lambdas():
    """Update code for all lambda functions."""
    print("\n" + "=" * 60)
    print("  UPDATE: Redeploying Lambda Code")
    print("=" * 60)

    update_lambda("L1", "start-transcription-fraud-analysis")
    update_lambda("L2", "enhance-and-save-fraud-analysis")
    update_lambda("L3", "receive-and-upload-fraud-analysis")
    update_lambda("L4", "get-results-fraud-analysis")
    update_lambda("L5", "call-analysis-fraud-analysis")
    update_lambda("L6", "compliance-check-fraud-analysis")
    update_lambda("L7", "regional-analysis-fraud-analysis")
    update_lambda("L8", "generate-presigned-url-fraud-analysis")
    update_lambda("L9", "get-full-fraud-analysis")


# ============================================================
# CLEANUP
# ============================================================

def step_cleanup():
    """Delete all deployed resources."""
    print("\n" + "=" * 60)
    print("  CLEANUP: Delete All Resources")
    print("=" * 60)

    confirm = input("  Are you sure? Type 'DELETE' to confirm: ")
    if confirm != "DELETE":
        print("  Cancelled.")
        return

    region = CONFIG["REGION"]

    # Delete lambdas
    for name in LAMBDA_NAMES.values():
        run(f'aws lambda delete-function --function-name {name} --region {region}',
            f"Deleting {name}")

    # Delete EventBridge
    run('aws events remove-targets --rule transcribe-job-completed-fraud-analysis '
        f'--ids enhance-and-save-target --region {region}',
        "Removing EventBridge target")
    run(f'aws events delete-rule --name transcribe-job-completed-fraud-analysis --region {region}',
        "Deleting EventBridge rule")

    # Delete API Gateways
    if CONFIG["UPLOAD_API_ID"]:
        run(f'aws apigateway delete-rest-api --rest-api-id {CONFIG["UPLOAD_API_ID"]} --region {region}',
            "Deleting Upload API")
    if CONFIG["RESULTS_API_ID"]:
        run(f'aws apigateway delete-rest-api --rest-api-id {CONFIG["RESULTS_API_ID"]} --region {region}',
            "Deleting Results API")

    # Delete Bedrock prompts
    if CONFIG["ENHANCE_PROMPT_ID"]:
        run(f'aws bedrock-agent delete-prompt --prompt-identifier {CONFIG["ENHANCE_PROMPT_ID"]} --region {region}',
            "Deleting enhance-transcript prompt")
    if CONFIG["ANALYSIS_PROMPT_ID"]:
        run(f'aws bedrock-agent delete-prompt --prompt-identifier {CONFIG["ANALYSIS_PROMPT_ID"]} --region {region}',
            "Deleting fraud-analysis prompt")
    if CONFIG["COMPLIANCE_PROMPT_ID"]:
        run(f'aws bedrock-agent delete-prompt --prompt-identifier {CONFIG["COMPLIANCE_PROMPT_ID"]} --region {region}',
            "Deleting fraud-compliance prompt")

    # Delete IAM roles
    for key, role_name in ROLE_NAMES.items():
        num = key[1]
        run(f'aws iam delete-role-policy --role-name {role_name} --policy-name lambda{num}-permissions',
            f"Deleting policy from {role_name}")
        run(f'aws iam delete-role --role-name {role_name}',
            f"Deleting role {role_name}")


# ============================================================
# SEND TO CLAUDE — Summary for verification
# ============================================================

def print_send_to_claude():
    """Print a summary block the user can copy-paste to Claude for verification."""
    region = CONFIG["REGION"]
    bucket = CONFIG["S3_BUCKET"]

    failed = [l for l in DEPLOY_LOG if l.startswith("FAILED")]
    passed = [l for l in DEPLOY_LOG if l.startswith("OK")]

    print("\n" + "=" * 60)
    print("  SEND TO CLAUDE — copy everything between the lines")
    print("=" * 60)
    print()
    print("```")
    print("Deployment Summary — Fraud Analytics Pipeline")
    print(f"Region: {region}")
    print(f"S3 Bucket: {bucket}")
    print()
    print("Lambdas:")
    for key, name in LAMBDA_NAMES.items():
        print(f"  {key}: {name}")
    print()
    print("IAM Roles:")
    for key, name in ROLE_NAMES.items():
        print(f"  {key}: {name}")
    print()
    print(f"Enhance Prompt ID: {CONFIG.get('ENHANCE_PROMPT_ID', 'N/A')}")
    print(f"Analysis Prompt ID: {CONFIG.get('ANALYSIS_PROMPT_ID', 'N/A')}")
    print(f"Compliance Prompt ID: {CONFIG.get('COMPLIANCE_PROMPT_ID', 'N/A')}")
    print(f"Upload API ID: {CONFIG.get('UPLOAD_API_ID', 'N/A')}")
    print(f"Results API ID: {CONFIG.get('RESULTS_API_ID', 'N/A')}")
    print()
    if CONFIG.get("UPLOAD_API_ID"):
        print(f"Upload URL: https://{CONFIG['UPLOAD_API_ID']}.execute-api.{region}.amazonaws.com/prod/upload")
    if CONFIG.get("RESULTS_API_ID"):
        print(f"Results URL: https://{CONFIG['RESULTS_API_ID']}.execute-api.{region}.amazonaws.com/prod/results/{{alert_id}}")
        print(f"Analysis URL: https://{CONFIG['RESULTS_API_ID']}.execute-api.{region}.amazonaws.com/prod/analysis/{{alert_id}}")
        print(f"Full URL:    https://{CONFIG['RESULTS_API_ID']}.execute-api.{region}.amazonaws.com/prod/full/{{alert_id}}")
    print()
    print(f"Steps passed: {len(passed)}")
    print(f"Steps failed: {len(failed)}")
    if failed:
        print()
        print("Failures:")
        for f in failed:
            print(f"  - {f}")
    print("```")
    print()


# ============================================================
# MAIN MENU
# ============================================================

def print_menu():
    """Print the deployment menu."""
    print("\n" + "=" * 60)
    print("  Fraud Analytics — Deployment Script")
    print("=" * 60)
    print()
    print("  FULL DEPLOYMENT:")
    print("    0. Validate configuration")
    print("    1. Create S3 bucket (public read)")
    print("    2. Create IAM roles")
    print("    3. Create Bedrock prompts")
    print("    4. Deploy Lambda functions")
    print("    5. Configure triggers (S3 + EventBridge)")
    print("    6. Create Upload API Gateway")
    print("    7. Create Results API Gateway")
    print("    b. Add /full route to existing Results API (step 7b)")
    print()
    print("  MAINTENANCE:")
    print("    u. Update all Lambda code")
    print("    a. Deploy ALL (steps 0-7)")
    print()
    print("  DANGER ZONE:")
    print("    d. Delete everything (cleanup)")
    print()
    print("    q. Quit")
    print()


def main():
    """Main entry point."""
    while True:
        print_menu()
        choice = input("  Select option: ").strip().lower()

        if choice == "q":
            print_send_to_claude()
            print("  Bye!")
            break
        elif choice == "0":
            step_0_validate()
        elif choice == "1":
            step_1_create_s3()
        elif choice == "2":
            step_2_create_iam()
        elif choice == "3":
            step_3_create_prompts()
        elif choice == "4":
            step_4_deploy_lambdas()
        elif choice == "5":
            step_5_setup_triggers()
        elif choice == "6":
            step_6_create_upload_api()
        elif choice == "7":
            step_7_create_results_api()
        elif choice == "b":
            step_7b_add_full_route()
        elif choice == "u":
            step_update_all_lambdas()
        elif choice == "a":
            if step_0_validate():
                step_1_create_s3()
                step_2_create_iam()
                step_3_create_prompts()
                step_4_deploy_lambdas()
                step_5_setup_triggers()
                step_6_create_upload_api()
                step_7_create_results_api()
            print_send_to_claude()
        elif choice == "d":
            step_cleanup()
        else:
            print("  Invalid option")

        prompt_continue()


if __name__ == "__main__":
    main()
