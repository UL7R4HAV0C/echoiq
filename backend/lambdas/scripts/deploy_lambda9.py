"""
Deploy Lambda 9 (get-full-fraud-analysis)
==========================================
Run from the project root or scripts/ folder:
    python scripts/deploy_lambda9.py

What it does (in order):
  1. Creates IAM role + attaches lambda9-permissions.json
  2. Zips and deploys Lambda 9 (creates if missing, updates code if exists)
  3. Sets Lambda 9 env vars
  4. Creates /full and /full/{alert_id} resources on the existing Results API
  5. Wires GET method + Lambda proxy integration
  6. Adds Lambda invoke permission for API Gateway
  7. Sets up CORS (OPTIONS mock integration)
  8. Deploys to prod stage
  9. Prints the live URL + smoke-test command

Re-runnable: steps that already exist (role, Lambda, API resources) will
print SKIP and move on — they will not error out the whole script.
"""

import json
import os
import subprocess
import sys
import time
import zipfile

# ── Windows console fix ───────────────────────────────────────────────────────
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

# ── Config ────────────────────────────────────────────────────────────────────
ACCOUNT_ID   = "123456789012"
REGION       = "ap-south-1"
S3_BUCKET    = "cn-fraud-analysis"
RESULTS_API  = "b8rmuu37w2"

FUNCTION_NAME = "get-full-fraud-analysis"
ROLE_NAME     = "lambda-get-full-fraud-analysis-role"
FOLDER_NAME   = "get-full-fraud-analysis"
RUNTIME       = "python3.11"
TIMEOUT       = 30
MEMORY        = 128

ENV_VARS = {
    "REGION":                REGION,
    "S3_BUCKET":             S3_BUCKET,
    "METADATA_PREFIX":       "metadata/",
    "TRANSCRIPTIONS_PREFIX": "transcriptions/",
    "ANALYSIS_PREFIX":       "call_analysis/",
    "COMPLIANCE_PREFIX":     "compliance/",
    "AUDIO_PREFIX":          "audio/",
}

BASE_DIR   = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR  = os.path.join(BASE_DIR, "config")
IAM_DIR     = os.path.join(CONFIG_DIR, "iam")
LAMBDAS_DIR = os.path.join(BASE_DIR, "lambdas")

# ── Helpers ───────────────────────────────────────────────────────────────────

def run(cmd, label, ignore_errors=False):
    """Run a shell command, print result, return (stdout, success)."""
    print(f"  {label}...")
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if result.returncode != 0:
        msg = result.stderr.strip()[:300]
        if ignore_errors:
            print(f"    SKIP ({msg})")
            return None, False
        print(f"    FAILED: {msg}")
        sys.exit(1)
    print("    OK")
    return result.stdout.strip(), True


def run_json(cmd, label, ignore_errors=False):
    out, ok = run(cmd, label, ignore_errors=ignore_errors)
    if not ok or not out:
        return None
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        print("    (could not parse JSON output)")
        return None


def write_temp(name, data):
    path = os.path.join(CONFIG_DIR, f"_temp_{name}")
    with open(path, "w", encoding="utf-8") as f:
        if isinstance(data, str):
            f.write(data)
        else:
            json.dump(data, f)
    return path


def cleanup_temp():
    for f in os.listdir(CONFIG_DIR):
        if f.startswith("_temp_"):
            os.remove(os.path.join(CONFIG_DIR, f))


# ── Step 1: IAM role ──────────────────────────────────────────────────────────

def create_iam_role():
    print("\n── Step 1: IAM Role ─────────────────────────────────────")

    trust = os.path.join(IAM_DIR, "trust-policy.json")

    # Create role (ignore error if already exists)
    run(
        'aws iam create-role '
        f'--role-name {ROLE_NAME} '
        f'--assume-role-policy-document file://"{trust}" '
        f'--region {REGION}',
        f"Create role {ROLE_NAME}",
        ignore_errors=True,
    )

    # Build permissions with bucket name substituted
    perm_src = os.path.join(IAM_DIR, "lambda9-permissions.json")
    with open(perm_src, "r", encoding="utf-8") as f:
        perm_content = f.read().replace("<S3_BUCKET_NAME>", S3_BUCKET)
    perm_temp = write_temp("lambda9-permissions.json", perm_content)

    run(
        'aws iam put-role-policy '
        f'--role-name {ROLE_NAME} '
        '--policy-name lambda9-permissions '
        f'--policy-document file://"{perm_temp}"',
        "Attach lambda9-permissions policy",
    )

    print("  Waiting 10 s for IAM propagation...")
    time.sleep(10)


# ── Step 2: Zip + deploy Lambda ───────────────────────────────────────────────

def deploy_lambda():
    print("\n── Step 2: Lambda 9 ─────────────────────────────────────")

    folder = os.path.join(LAMBDAS_DIR, FOLDER_NAME)
    source = os.path.join(folder, "lambda_function.py")
    zip_path = os.path.join(folder, "function.zip")

    print("  Zipping lambda_function.py...")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(source, "lambda_function.py")
    size_kb = os.path.getsize(zip_path) / 1024
    print(f"    OK ({size_kb:.1f} KB)")

    role_arn = f"arn:aws:iam::{ACCOUNT_ID}:role/{ROLE_NAME}"

    # Try create; if already exists, update code instead
    _, created = run(
        'aws lambda create-function '
        f'--function-name {FUNCTION_NAME} '
        f'--runtime {RUNTIME} '
        f'--role {role_arn} '
        '--handler lambda_function.lambda_handler '
        f'--zip-file fileb://"{zip_path}" '
        f'--timeout {TIMEOUT} --memory-size {MEMORY} '
        f'--region {REGION}',
        "Create Lambda function",
        ignore_errors=True,
    )

    if not created:
        run(
            'aws lambda update-function-code '
            f'--function-name {FUNCTION_NAME} '
            f'--zip-file fileb://"{zip_path}" '
            f'--region {REGION}',
            "Update Lambda code (already exists)",
        )

    # Build env vars string
    env_pairs = ",".join(f"{k}={v}" for k, v in ENV_VARS.items())
    run(
        'aws lambda update-function-configuration '
        f'--function-name {FUNCTION_NAME} '
        f'--environment "Variables={{{env_pairs}}}" '
        f'--region {REGION}',
        "Set Lambda env vars",
    )


# ── Step 3: API Gateway route ─────────────────────────────────────────────────

def setup_cors(api_id, resource_id, methods):
    """OPTIONS mock integration for CORS."""
    run(
        'aws apigateway put-method '
        f'--rest-api-id {api_id} --resource-id {resource_id} '
        '--http-method OPTIONS --authorization-type NONE '
        f'--region {REGION}',
        "OPTIONS method",
        ignore_errors=True,
    )

    req_temp = write_temp("cors_req.json", {"application/json": '{"statusCode": 200}'})
    run(
        'aws apigateway put-integration '
        f'--rest-api-id {api_id} --resource-id {resource_id} '
        '--http-method OPTIONS --type MOCK '
        f'--request-templates file://"{req_temp}" '
        f'--region {REGION}',
        "OPTIONS MOCK integration",
    )

    resp_params = {
        "method.response.header.Access-Control-Allow-Headers": False,
        "method.response.header.Access-Control-Allow-Methods": False,
        "method.response.header.Access-Control-Allow-Origin": False,
    }
    resp_temp = write_temp("cors_resp.json", resp_params)
    run(
        'aws apigateway put-method-response '
        f'--rest-api-id {api_id} --resource-id {resource_id} '
        '--http-method OPTIONS --status-code 200 '
        f'--response-parameters file://"{resp_temp}" '
        f'--region {REGION}',
        "OPTIONS method response",
    )

    int_params = {
        "method.response.header.Access-Control-Allow-Headers": "'Content-Type,x-api-key'",
        "method.response.header.Access-Control-Allow-Methods": f"'{methods}'",
        "method.response.header.Access-Control-Allow-Origin": "'*'",
    }
    int_temp = write_temp("cors_int.json", int_params)
    run(
        'aws apigateway put-integration-response '
        f'--rest-api-id {api_id} --resource-id {resource_id} '
        '--http-method OPTIONS --status-code 200 '
        f'--response-parameters file://"{int_temp}" '
        f'--region {REGION}',
        "OPTIONS integration response",
    )


def add_api_route():
    print("\n── Step 3: API Gateway /full/{alert_id} ─────────────────")

    api_id = RESULTS_API
    lambda_uri = (
        f"arn:aws:apigateway:{REGION}:lambda:path/2015-03-31/functions/"
        f"arn:aws:lambda:{REGION}:{ACCOUNT_ID}:function:{FUNCTION_NAME}/invocations"
    )

    # Get root resource ID
    resources = run_json(
        f'aws apigateway get-resources --rest-api-id {api_id} --region {REGION}',
        "Get API resources",
    )
    root_id = next(r["id"] for r in resources["items"] if r["path"] == "/")

    # /full resource (ignore if exists)
    full_res = run_json(
        'aws apigateway create-resource '
        f'--rest-api-id {api_id} --parent-id {root_id} --path-part full '
        f'--region {REGION}',
        "Create /full resource",
        ignore_errors=True,
    )
    if full_res:
        full_id = full_res["id"]
    else:
        # Already exists — find its ID
        full_id = next(
            r["id"] for r in resources["items"]
            if r.get("pathPart") == "full" and r.get("parentId") == root_id
        )
        print(f"    Using existing /full resource: {full_id}")

    # /full/{alert_id} resource (ignore if exists)
    alertid_res = run_json(
        'aws apigateway create-resource '
        f'--rest-api-id {api_id} --parent-id {full_id} '
        f'--path-part "{{alert_id}}" --region {REGION}',
        "Create /full/{alert_id} resource",
        ignore_errors=True,
    )
    if alertid_res:
        alertid_id = alertid_res["id"]
    else:
        # Refresh resources list to find child
        fresh = run_json(
            f'aws apigateway get-resources --rest-api-id {api_id} --region {REGION}',
            "Re-fetch resources to find /full/{alert_id}",
        )
        alertid_id = next(
            r["id"] for r in fresh["items"]
            if r.get("pathPart") == "{alert_id}" and r.get("parentId") == full_id
        )
        print(f"    Using existing /full/{{alert_id}} resource: {alertid_id}")

    # GET method
    run(
        'aws apigateway put-method '
        f'--rest-api-id {api_id} --resource-id {alertid_id} '
        '--http-method GET --authorization-type NONE --api-key-required '
        f'--region {REGION}',
        "GET method",
        ignore_errors=True,
    )

    # Lambda proxy integration
    run(
        'aws apigateway put-integration '
        f'--rest-api-id {api_id} --resource-id {alertid_id} '
        '--http-method GET --type AWS_PROXY --integration-http-method POST '
        f'--uri {lambda_uri} --region {REGION}',
        "Lambda proxy integration",
    )

    # Lambda invoke permission
    run(
        'aws lambda add-permission '
        f'--function-name {FUNCTION_NAME} '
        '--statement-id apigateway-full-alertid '
        '--action lambda:InvokeFunction '
        '--principal apigateway.amazonaws.com '
        f'--source-arn arn:aws:execute-api:{REGION}:{ACCOUNT_ID}:{api_id}/*/GET/full/* '
        f'--region {REGION}',
        "Lambda invoke permission",
        ignore_errors=True,
    )

    # CORS
    setup_cors(api_id, alertid_id, "GET,OPTIONS")

    # Deploy to prod
    run(
        'aws apigateway create-deployment '
        f'--rest-api-id {api_id} --stage-name prod --region {REGION}',
        "Deploy to prod",
    )


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    print("=" * 55)
    print("  Deploy Lambda 9 — get-full-fraud-analysis")
    print("=" * 55)

    create_iam_role()
    deploy_lambda()
    add_api_route()
    cleanup_temp()

    url = f"https://{RESULTS_API}.execute-api.{REGION}.amazonaws.com/prod/full/{{alert_id}}"
    print("\n" + "=" * 55)
    print("  Done.")
    print(f"\n  Endpoint: GET {url}")
    print("\n  Smoke test:")
    print('  curl -s -H "x-api-key: REDACTED_API_GATEWAY_KEY" \\')
    print(f'    "https://{RESULTS_API}.execute-api.{REGION}.amazonaws.com/prod/full/EFM-0001-1"')
    print("=" * 55)


if __name__ == "__main__":
    main()
