"""
Deploy Lambda 10 (get-list-fraud-analysis)
==========================================
Run from the project root or scripts/ folder:
    python scripts/deploy_lambda10.py

What it does (in order):
  1. Creates IAM role + attaches lambda10-permissions.json
  2. Zips and deploys Lambda 10 (creates if missing, updates code if exists)
  3. Sets Lambda 10 env vars
  4. Creates /list and /summary resources on the existing Results API
  5. Wires GET method + Lambda proxy integration for each
  6. Adds Lambda invoke permissions for API Gateway
  7. Sets up CORS (OPTIONS mock integration) for each
  8. Deploys to prod stage
  9. Prints the live URLs + smoke-test commands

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

FUNCTION_NAME = "get-list-fraud-analysis"
ROLE_NAME     = "lambda-get-list-fraud-analysis-role"
FOLDER_NAME   = "get-list-fraud-analysis"
RUNTIME       = "python3.11"
TIMEOUT       = 30
MEMORY        = 256

ENV_VARS = {
    "REGION":                REGION,
    "S3_BUCKET":             S3_BUCKET,
    "METADATA_PREFIX":       "metadata/",
    "TRANSCRIPTIONS_PREFIX": "transcriptions/",
    "ANALYSIS_PREFIX":       "call_analysis/",
    "COMPLIANCE_PREFIX":     "compliance/",
}

BASE_DIR    = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR  = os.path.join(BASE_DIR, "config")
IAM_DIR     = os.path.join(CONFIG_DIR, "iam")
LAMBDAS_DIR = os.path.join(BASE_DIR, "lambdas")

# ── Helpers ───────────────────────────────────────────────────────────────────

def run(cmd, label, ignore_errors=False):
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

    run(
        'aws iam create-role '
        f'--role-name {ROLE_NAME} '
        f'--assume-role-policy-document file://"{trust}" '
        f'--region {REGION}',
        f"Create role {ROLE_NAME}",
        ignore_errors=True,
    )

    perm_src = os.path.join(IAM_DIR, "lambda10-permissions.json")
    with open(perm_src, "r", encoding="utf-8") as f:
        perm_content = f.read().replace("<S3_BUCKET_NAME>", S3_BUCKET)
    perm_temp = write_temp("lambda10-permissions.json", perm_content)

    run(
        'aws iam put-role-policy '
        f'--role-name {ROLE_NAME} '
        '--policy-name lambda10-permissions '
        f'--policy-document file://"{perm_temp}"',
        "Attach lambda10-permissions policy",
    )

    print("  Waiting 10 s for IAM propagation...")
    time.sleep(10)


# ── Step 2: Zip + deploy Lambda ───────────────────────────────────────────────

def deploy_lambda():
    print("\n── Step 2: Lambda 10 ────────────────────────────────────")

    folder   = os.path.join(LAMBDAS_DIR, FOLDER_NAME)
    source   = os.path.join(folder, "lambda_function.py")
    zip_path = os.path.join(folder, "function.zip")

    print("  Zipping lambda_function.py...")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(source, "lambda_function.py")
    size_kb = os.path.getsize(zip_path) / 1024
    print(f"    OK ({size_kb:.1f} KB)")

    role_arn = f"arn:aws:iam::{ACCOUNT_ID}:role/{ROLE_NAME}"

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

    env_pairs = ",".join(f"{k}={v}" for k, v in ENV_VARS.items())
    run(
        'aws lambda update-function-configuration '
        f'--function-name {FUNCTION_NAME} '
        f'--environment "Variables={{{env_pairs}}}" '
        f'--region {REGION}',
        "Set Lambda env vars",
    )


# ── Step 3: API Gateway routes ────────────────────────────────────────────────

def setup_cors(api_id, resource_id, methods):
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


def add_route(api_id, root_id, path_part, statement_id_suffix, lambda_uri):
    """Create a top-level /path_part resource with GET + CORS."""
    print(f"\n  ── /{path_part} ──────────────────────────────────────────")

    res = run_json(
        'aws apigateway create-resource '
        f'--rest-api-id {api_id} --parent-id {root_id} --path-part {path_part} '
        f'--region {REGION}',
        f"Create /{path_part} resource",
        ignore_errors=True,
    )
    if res:
        resource_id = res["id"]
    else:
        # Already exists — find its ID from a fresh fetch
        fresh = run_json(
            f'aws apigateway get-resources --rest-api-id {api_id} --region {REGION}',
            f"Fetch resources to find /{path_part}",
        )
        resource_id = next(
            r["id"] for r in fresh["items"]
            if r.get("pathPart") == path_part and r.get("parentId") == root_id
        )
        print(f"    Using existing /{path_part} resource: {resource_id}")

    run(
        'aws apigateway put-method '
        f'--rest-api-id {api_id} --resource-id {resource_id} '
        '--http-method GET --authorization-type NONE --api-key-required '
        f'--region {REGION}',
        "GET method",
        ignore_errors=True,
    )

    run(
        'aws apigateway put-integration '
        f'--rest-api-id {api_id} --resource-id {resource_id} '
        '--http-method GET --type AWS_PROXY --integration-http-method POST '
        f'--uri {lambda_uri} --region {REGION}',
        "Lambda proxy integration",
    )

    run(
        'aws lambda add-permission '
        f'--function-name {FUNCTION_NAME} '
        f'--statement-id apigateway-{statement_id_suffix} '
        '--action lambda:InvokeFunction '
        '--principal apigateway.amazonaws.com '
        f'--source-arn arn:aws:execute-api:{REGION}:{ACCOUNT_ID}:{api_id}/*/GET/{path_part} '
        f'--region {REGION}',
        "Lambda invoke permission",
        ignore_errors=True,
    )

    setup_cors(api_id, resource_id, "GET,OPTIONS")

    return resource_id


def add_api_routes():
    print("\n── Step 3: API Gateway /list and /summary ───────────────")

    api_id = RESULTS_API
    lambda_uri = (
        f"arn:aws:apigateway:{REGION}:lambda:path/2015-03-31/functions/"
        f"arn:aws:lambda:{REGION}:{ACCOUNT_ID}:function:{FUNCTION_NAME}/invocations"
    )

    resources = run_json(
        f'aws apigateway get-resources --rest-api-id {api_id} --region {REGION}',
        "Get API resources",
    )
    root_id = next(r["id"] for r in resources["items"] if r["path"] == "/")

    add_route(api_id, root_id, "list",    "list",    lambda_uri)
    add_route(api_id, root_id, "summary", "summary", lambda_uri)

    run(
        'aws apigateway create-deployment '
        f'--rest-api-id {api_id} --stage-name prod --region {REGION}',
        "Deploy to prod",
    )


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    print("=" * 55)
    print("  Deploy Lambda 10 — get-list-fraud-analysis")
    print("=" * 55)

    create_iam_role()
    deploy_lambda()
    add_api_routes()
    cleanup_temp()

    base = f"https://{RESULTS_API}.execute-api.{REGION}.amazonaws.com/prod"
    api_key = "REDACTED_API_GATEWAY_KEY"
    print("\n" + "=" * 55)
    print("  Done.")
    print("\n  Endpoints:")
    print(f"    GET {base}/list")
    print(f"    GET {base}/summary")
    print("\n  Smoke tests:")
    print(f'  curl -s -H "x-api-key: {api_key}" "{base}/summary"')
    print(f'  curl -s -H "x-api-key: {api_key}" "{base}/list?page=1&page_size=10"')
    print("=" * 55)


if __name__ == "__main__":
    main()
