"""
Deploy Lambda 8 (generate-presigned-url) to existing Upload API.

Run from cmd:  python scripts/deploy_presigned_url.py

This script:
1. Creates IAM role for L8 (skips if already exists)
2. Creates Lambda 8 function (skips if already exists)
3. Adds GET /presigned-url endpoint to the existing Upload API Gateway
4. Sets up CORS and Lambda permissions
5. Redeploys the API to prod stage
"""

import subprocess
import json
import sys
import os
import time
import zipfile

# Fix Windows console encoding
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

# ============================================================
# CONFIGURATION
# ============================================================
ACCOUNT_ID = "123456789012"
REGION = "ap-south-1"
S3_BUCKET = "cn-fraud-analysis"
UPLOAD_API_ID = "klmno13579"

LAMBDA_NAME = "generate-presigned-url-fraud-analysis"
ROLE_NAME = "lambda-generate-presigned-url-fraud-analysis-role"
LAMBDA_FOLDER = "generate-presigned-url-fraud-analysis"

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAMBDAS_DIR  = os.path.join(PROJECT_ROOT, "lambdas")
CONFIG_DIR   = os.path.join(PROJECT_ROOT, "config")
IAM_DIR      = os.path.join(CONFIG_DIR, "iam")


# ============================================================
# HELPERS
# ============================================================

def run(cmd, label=""):
    """Run a shell command and print result."""
    if label:
        print(f"\n  {label}...")
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    result = subprocess.run(cmd, shell=True, capture_output=True, env=env)
    stdout = result.stdout.decode("utf-8", errors="replace").strip()
    stderr = result.stderr.decode("utf-8", errors="replace").strip()
    if result.returncode != 0:
        print(f"    WARN: {stderr[:300]}")
    elif stdout:
        print("    OK")
    return result.returncode, stdout, stderr


def run_json(cmd, label=""):
    """Run a shell command and parse JSON output."""
    if label:
        print(f"\n  {label}...")
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    result = subprocess.run(cmd, shell=True, capture_output=True, env=env)
    stdout = result.stdout.decode("utf-8", errors="replace").strip()
    stderr = result.stderr.decode("utf-8", errors="replace").strip()
    if result.returncode != 0:
        print(f"    WARN: {stderr[:300]}")
        return None
    print("    OK")
    try:
        return json.loads(stdout)
    except json.JSONDecodeError:
        print("    Could not parse output as JSON")
        return None


def zip_lambda():
    """Zip the Lambda function code."""
    folder = os.path.join(LAMBDAS_DIR, LAMBDA_FOLDER)
    source = os.path.join(folder, "lambda_function.py")
    zip_path = os.path.join(folder, "function.zip")

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(source, "lambda_function.py")

    size_kb = os.path.getsize(zip_path) / 1024
    print(f"    Zipped {LAMBDA_FOLDER}/lambda_function.py ({size_kb:.1f} KB)")
    return zip_path


def setup_cors(api_id, resource_id):
    """Set up CORS for a resource (OPTIONS method with mock integration)."""

    run(
        'aws apigateway put-method '
        f'--rest-api-id {api_id} --resource-id {resource_id} '
        '--http-method OPTIONS --authorization-type NONE '
        f'--region {REGION}',
        "Creating OPTIONS method for CORS"
    )

    # Request templates
    req_templates = {"application/json": '{"statusCode": 200}'}
    req_temp = os.path.join(CONFIG_DIR, "_temp_cors_req.json")
    with open(req_temp, "w", encoding="utf-8") as f:
        json.dump(req_templates, f)
    run(
        'aws apigateway put-integration '
        f'--rest-api-id {api_id} --resource-id {resource_id} '
        '--http-method OPTIONS --type MOCK '
        f'--request-templates file://"{req_temp}" '
        f'--region {REGION}',
        "Creating MOCK integration for OPTIONS"
    )
    if os.path.exists(req_temp):
        os.remove(req_temp)

    # Response parameters
    resp_params = {
        "method.response.header.Access-Control-Allow-Headers": False,
        "method.response.header.Access-Control-Allow-Methods": False,
        "method.response.header.Access-Control-Allow-Origin": False
    }
    resp_temp = os.path.join(CONFIG_DIR, "_temp_cors_resp.json")
    with open(resp_temp, "w", encoding="utf-8") as f:
        json.dump(resp_params, f)
    run(
        'aws apigateway put-method-response '
        f'--rest-api-id {api_id} --resource-id {resource_id} '
        '--http-method OPTIONS --status-code 200 '
        f'--response-parameters file://"{resp_temp}" '
        f'--region {REGION}',
        "Creating OPTIONS method response"
    )
    if os.path.exists(resp_temp):
        os.remove(resp_temp)

    # Integration response parameters
    int_resp_params = {
        "method.response.header.Access-Control-Allow-Headers": "'Content-Type,x-api-key'",
        "method.response.header.Access-Control-Allow-Methods": "'GET,OPTIONS'",
        "method.response.header.Access-Control-Allow-Origin": "'*'"
    }
    int_resp_temp = os.path.join(CONFIG_DIR, "_temp_cors_int_resp.json")
    with open(int_resp_temp, "w", encoding="utf-8") as f:
        json.dump(int_resp_params, f)
    run(
        'aws apigateway put-integration-response '
        f'--rest-api-id {api_id} --resource-id {resource_id} '
        '--http-method OPTIONS --status-code 200 '
        f'--response-parameters file://"{int_resp_temp}" '
        f'--region {REGION}',
        "Creating OPTIONS integration response"
    )
    if os.path.exists(int_resp_temp):
        os.remove(int_resp_temp)


# ============================================================
# DEPLOYMENT STEPS
# ============================================================

def step_1_create_iam():
    """Create IAM role for L8."""
    print("\n" + "=" * 55)
    print("  STEP 1: Create IAM Role for L8")
    print("=" * 55)

    trust_policy = os.path.join(IAM_DIR, "trust-policy.json")

    code, _, stderr = run(
        f'aws iam create-role --role-name {ROLE_NAME} '
        f'--assume-role-policy-document file://"{trust_policy}"',
        f"Creating role: {ROLE_NAME}"
    )
    if code != 0 and "EntityAlreadyExists" in stderr:
        print("    Role already exists — skipping creation")

    # Prepare permissions file with bucket name substituted
    perm_source = os.path.join(IAM_DIR, "lambda8-permissions.json")
    with open(perm_source, "r", encoding="utf-8") as f:
        policy = f.read().replace("<S3_BUCKET_NAME>", S3_BUCKET)

    perm_temp = os.path.join(CONFIG_DIR, "_temp_lambda8_perms.json")
    with open(perm_temp, "w", encoding="utf-8") as f:
        f.write(policy)

    run(
        f'aws iam put-role-policy --role-name {ROLE_NAME} '
        '--policy-name lambda8-permissions '
        f'--policy-document file://"{perm_temp}"',
        f"Attaching permissions to {ROLE_NAME}"
    )

    if os.path.exists(perm_temp):
        os.remove(perm_temp)

    print("\n  Waiting 10 seconds for IAM propagation...")
    time.sleep(10)


def step_2_create_lambda():
    """Create Lambda 8 function."""
    print("\n" + "=" * 55)
    print("  STEP 2: Create Lambda 8")
    print("=" * 55)

    zip_path = zip_lambda()
    role_arn = f"arn:aws:iam::{ACCOUNT_ID}:role/{ROLE_NAME}"

    code, _, stderr = run(
        'aws lambda create-function '
        f'--function-name {LAMBDA_NAME} '
        '--runtime python3.11 '
        f'--role {role_arn} '
        '--handler lambda_function.lambda_handler '
        f'--zip-file fileb://"{zip_path}" '
        f'--timeout 10 --memory-size 128 --region {REGION}',
        "Creating Lambda 8 function"
    )
    if code != 0 and "ResourceConflictException" in stderr:
        print("    Lambda already exists — updating code instead")
        run(
            'aws lambda update-function-code '
            f'--function-name {LAMBDA_NAME} '
            f'--zip-file fileb://"{zip_path}" '
            f'--region {REGION}',
            "Updating Lambda 8 code"
        )

    run(
        'aws lambda update-function-configuration '
        f'--function-name {LAMBDA_NAME} '
        f'--environment "Variables={{S3_BUCKET={S3_BUCKET},'
        'S3_INPUT_PREFIX=audio/,'
        'URL_EXPIRY=900}}" '
        f'--region {REGION}',
        "Setting Lambda 8 env vars"
    )


def step_3_add_api_endpoint():
    """Add GET /presigned-url to existing Upload API Gateway."""
    print("\n" + "=" * 55)
    print(f"  STEP 3: Add /presigned-url to API {UPLOAD_API_ID}")
    print("=" * 55)

    api_id = UPLOAD_API_ID
    lambda_arn = f"arn:aws:lambda:{REGION}:{ACCOUNT_ID}:function:{LAMBDA_NAME}"

    # Get root resource ID
    output = run_json(
        f'aws apigateway get-resources --rest-api-id {api_id} --region {REGION}',
        "Getting API resources"
    )
    if not output:
        print("    FAILED: Could not get API resources. Aborting.")
        sys.exit(1)

    root_id = None
    for item in output["items"]:
        if item["path"] == "/":
            root_id = item["id"]
            break

    if not root_id:
        print("    FAILED: Could not find root resource. Aborting.")
        sys.exit(1)

    # Check if /presigned-url already exists
    for item in output["items"]:
        if item.get("pathPart") == "presigned-url":
            print(f"    /presigned-url resource already exists (ID: {item['id']})")
            print("    Skipping resource creation — redeploying API only")
            run(
                'aws apigateway create-deployment '
                f'--rest-api-id {api_id} --stage-name prod --region {REGION}',
                "Redeploying API to prod"
            )
            return

    # Create /presigned-url resource
    output = run_json(
        'aws apigateway create-resource '
        f'--rest-api-id {api_id} --parent-id {root_id} --path-part presigned-url '
        f'--region {REGION}',
        "Creating /presigned-url resource"
    )
    if not output:
        print("    FAILED: Could not create resource. Aborting.")
        sys.exit(1)

    resource_id = output["id"]
    print(f"    Resource ID: {resource_id}")

    # GET method with API key required
    run(
        'aws apigateway put-method '
        f'--rest-api-id {api_id} --resource-id {resource_id} '
        '--http-method GET --authorization-type NONE '
        '--api-key-required '
        f'--region {REGION}',
        "Creating GET method (API key required)"
    )

    # Lambda proxy integration
    run(
        'aws apigateway put-integration '
        f'--rest-api-id {api_id} --resource-id {resource_id} '
        '--http-method GET --type AWS_PROXY --integration-http-method POST '
        f'--uri arn:aws:apigateway:{REGION}:lambda:path/2015-03-31/functions/'
        f'{lambda_arn}/invocations '
        f'--region {REGION}',
        "Creating Lambda proxy integration"
    )

    # Lambda permission for API Gateway
    run(
        'aws lambda add-permission '
        f'--function-name {LAMBDA_NAME} '
        '--statement-id apigateway-presigned-url '
        '--action lambda:InvokeFunction '
        '--principal apigateway.amazonaws.com '
        f'--source-arn arn:aws:execute-api:{REGION}:{ACCOUNT_ID}:{api_id}/*/GET/presigned-url '
        f'--region {REGION}',
        "Adding API Gateway invoke permission for L8"
    )

    # CORS
    setup_cors(api_id, resource_id)

    # Deploy to prod
    run(
        'aws apigateway create-deployment '
        f'--rest-api-id {api_id} --stage-name prod --region {REGION}',
        "Deploying API to prod stage"
    )


# ============================================================
# MAIN
# ============================================================

def main():
    print("=" * 55)
    print("  Deploy Lambda 8 (Presigned URL)")
    print("  API: " + UPLOAD_API_ID)
    print("=" * 55)

    step_1_create_iam()
    step_2_create_lambda()
    step_3_add_api_endpoint()

    print("\n" + "=" * 55)
    print("  DONE!")
    print("=" * 55)
    print(f"\n  Endpoint: GET https://{UPLOAD_API_ID}.execute-api.{REGION}.amazonaws.com/prod/presigned-url")
    print("  Test:     curl -H \"x-api-key: YOUR_KEY\" \\")
    print(f"            \"https://{UPLOAD_API_ID}.execute-api.{REGION}.amazonaws.com/prod/presigned-url?alert_id=test-001&filename=test.mp3\"")
    print()


if __name__ == "__main__":
    main()
