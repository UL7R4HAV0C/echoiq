"""
Deploy POST /metadata/{alert_id} endpoint to existing Upload API.

This script:
1. Updates Lambda 3 permissions to allow s3:PutObject on metadata/*
2. Updates Lambda 3 code with new routing (POST /upload + POST /metadata/{alert_id})
3. Adds /metadata/{alert_id} resource to the Upload API Gateway
4. Sets up CORS and Lambda permissions
5. Redeploys the API to prod stage

Run from cmd:  python scripts/deploy_metadata_endpoint.py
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

LAMBDA_NAME = "receive-and-upload-fraud-analysis"
ROLE_NAME = "lambda-receive-upload-fraud-analysis-role"
LAMBDA_FOLDER = "receive-and-upload-fraud-analysis"

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAMBDAS_DIR  = os.path.join(PROJECT_ROOT, "lambdas")
CONFIG_DIR   = os.path.join(PROJECT_ROOT, "config")
IAM_DIR      = os.path.join(CONFIG_DIR, "iam")


# ============================================================
# HELPERS
# ============================================================

def run(cmd, label=""):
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
        return None


def zip_lambda():
    folder = os.path.join(LAMBDAS_DIR, LAMBDA_FOLDER)
    source = os.path.join(folder, "lambda_function.py")
    zip_path = os.path.join(folder, "function.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(source, "lambda_function.py")
    size_kb = os.path.getsize(zip_path) / 1024
    print(f"    Zipped {LAMBDA_FOLDER}/lambda_function.py ({size_kb:.1f} KB)")
    return zip_path


def setup_cors(api_id, resource_id):
    run(
        'aws apigateway put-method '
        f'--rest-api-id {api_id} --resource-id {resource_id} '
        '--http-method OPTIONS --authorization-type NONE '
        f'--region {REGION}',
        "Creating OPTIONS method for CORS"
    )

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

    int_resp_params = {
        "method.response.header.Access-Control-Allow-Headers": "'Content-Type,x-api-key'",
        "method.response.header.Access-Control-Allow-Methods": "'POST,OPTIONS'",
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

def step_1_update_permissions():
    """Update Lambda 3 IAM permissions to allow PutObject on metadata/*."""
    print("\n" + "=" * 55)
    print("  STEP 1: Update Lambda 3 IAM Permissions")
    print("=" * 55)

    perm_source = os.path.join(IAM_DIR, "lambda3-permissions.json")
    with open(perm_source, "r", encoding="utf-8") as f:
        policy = f.read().replace("<S3_BUCKET_NAME>", S3_BUCKET)

    perm_temp = os.path.join(CONFIG_DIR, "_temp_lambda3_perms.json")
    with open(perm_temp, "w", encoding="utf-8") as f:
        f.write(policy)

    run(
        f'aws iam put-role-policy --role-name {ROLE_NAME} '
        '--policy-name lambda3-permissions '
        f'--policy-document file://"{perm_temp}"',
        f"Updating permissions for {ROLE_NAME}"
    )

    if os.path.exists(perm_temp):
        os.remove(perm_temp)


def step_2_update_lambda():
    """Update Lambda 3 code with new routing."""
    print("\n" + "=" * 55)
    print("  STEP 2: Update Lambda 3 Code")
    print("=" * 55)

    zip_path = zip_lambda()

    run(
        'aws lambda update-function-code '
        f'--function-name {LAMBDA_NAME} '
        f'--zip-file fileb://"{zip_path}" '
        f'--region {REGION}',
        "Updating Lambda 3 code"
    )

    print("\n  Waiting 5 seconds for Lambda update to propagate...")
    time.sleep(5)


def step_3_add_api_endpoint():
    """Add /metadata/{alert_id} resource to Upload API Gateway."""
    print("\n" + "=" * 55)
    print(f"  STEP 3: Add /metadata/{{alert_id}} to API {UPLOAD_API_ID}")
    print("=" * 55)

    api_id = UPLOAD_API_ID
    lambda_arn = f"arn:aws:lambda:{REGION}:{ACCOUNT_ID}:function:{LAMBDA_NAME}"

    # Get all existing resources
    output = run_json(
        f'aws apigateway get-resources --rest-api-id {api_id} --region {REGION}',
        "Getting API resources"
    )
    if not output:
        print("    FAILED: Could not get API resources. Aborting.")
        sys.exit(1)

    root_id = None
    metadata_parent_id = None
    alert_id_resource_id = None

    for item in output["items"]:
        if item["path"] == "/":
            root_id = item["id"]
        if item.get("pathPart") == "metadata":
            metadata_parent_id = item["id"]
        if item.get("pathPart") == "{alert_id}" and item.get("parentId") == metadata_parent_id:
            alert_id_resource_id = item["id"]

    if not root_id:
        print("    FAILED: Could not find root resource. Aborting.")
        sys.exit(1)

    # Create /metadata parent resource if it doesn't exist
    if not metadata_parent_id:
        meta_output = run_json(
            'aws apigateway create-resource '
            f'--rest-api-id {api_id} --parent-id {root_id} --path-part metadata '
            f'--region {REGION}',
            "Creating /metadata resource"
        )
        if not meta_output:
            print("    FAILED: Could not create /metadata resource. Aborting.")
            sys.exit(1)
        metadata_parent_id = meta_output["id"]
        print(f"    /metadata resource ID: {metadata_parent_id}")
    else:
        print(f"    /metadata resource already exists (ID: {metadata_parent_id})")

    # Create /metadata/{alert_id} child resource if it doesn't exist
    if not alert_id_resource_id:
        alert_output = run_json(
            'aws apigateway create-resource '
            f'--rest-api-id {api_id} --parent-id {metadata_parent_id} --path-part {{alert_id}} '
            f'--region {REGION}',
            "Creating /metadata/{alert_id} resource"
        )
        if not alert_output:
            print("    FAILED: Could not create /metadata/{alert_id} resource. Aborting.")
            sys.exit(1)
        alert_id_resource_id = alert_output["id"]
        print(f"    /metadata/{{alert_id}} resource ID: {alert_id_resource_id}")
    else:
        print(f"    /metadata/{{alert_id}} already exists (ID: {alert_id_resource_id})")

    # POST method with API key required
    run(
        'aws apigateway put-method '
        f'--rest-api-id {api_id} --resource-id {alert_id_resource_id} '
        '--http-method POST --authorization-type NONE '
        '--api-key-required '
        f'--region {REGION}',
        "Creating POST method (API key required)"
    )

    # Lambda proxy integration
    run(
        'aws apigateway put-integration '
        f'--rest-api-id {api_id} --resource-id {alert_id_resource_id} '
        '--http-method POST --type AWS_PROXY --integration-http-method POST '
        f'--uri arn:aws:apigateway:{REGION}:lambda:path/2015-03-31/functions/'
        f'{lambda_arn}/invocations '
        f'--region {REGION}',
        "Creating Lambda proxy integration"
    )

    # Lambda permission for API Gateway
    run(
        'aws lambda add-permission '
        f'--function-name {LAMBDA_NAME} '
        '--statement-id apigateway-metadata '
        '--action lambda:InvokeFunction '
        '--principal apigateway.amazonaws.com '
        f'--source-arn arn:aws:execute-api:{REGION}:{ACCOUNT_ID}:{api_id}/*/POST/metadata/* '
        f'--region {REGION}',
        "Adding API Gateway invoke permission for metadata endpoint"
    )

    # CORS
    setup_cors(api_id, alert_id_resource_id)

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
    print("  Deploy POST /metadata/{alert_id} Endpoint")
    print("  Upload API: " + UPLOAD_API_ID)
    print("=" * 55)

    step_1_update_permissions()
    step_2_update_lambda()
    step_3_add_api_endpoint()

    base = f"https://{UPLOAD_API_ID}.execute-api.{REGION}.amazonaws.com/prod"
    print("\n" + "=" * 55)
    print("  DONE!")
    print("=" * 55)
    print(f"\n  New endpoint: POST {base}/metadata/{{alert_id}}")
    print("\n  Test:")
    print('  curl -X POST -H "x-api-key: YOUR_KEY" -H "Content-Type: application/json" \\')
    print('       -d \'{{"call_type":"inbound","call_time":"2025-03-20T10:30:00"}}\' \\')
    print(f'       "{base}/metadata/EFM-9905-1"')
    print()


if __name__ == "__main__":
    main()
