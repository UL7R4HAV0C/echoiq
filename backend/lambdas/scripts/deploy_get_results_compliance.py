"""
Update get-results-fraud-analysis Lambda and add /compliance/{alert_id} to API Gateway.

This script:
- updates Lambda 4 code
- updates Lambda 4 environment variables to include COMPLIANCE_PREFIX
- creates /compliance/{alert_id} on the existing results REST API if missing
- wires the route to Lambda 4
- adds Lambda invoke permission for the new API route
- deploys the API to prod

Run from cmd:
    python scripts/deploy_get_results_compliance.py
"""

import json
import os
import time
import zipfile
from io import BytesIO

import boto3
from botocore.exceptions import ClientError


REGION = "ap-south-1"
ACCOUNT_ID = "123456789012"
RESULTS_API_ID = "b8rmuu37w2"
STAGE_NAME = "prod"
FUNCTION_NAME = "get-results-fraud-analysis"
TRANSCRIPTIONS_PREFIX = "transcriptions/"
ANALYSIS_PREFIX = "call_analysis/"
COMPLIANCE_PREFIX = "compliance/"
AUDIO_PREFIX = "audio/"
TARGET_RESOURCE_NAME = "compliance"
PATH_PARAM_NAME = "alert_id"
LAMBDA_PERMISSION_STATEMENT_ID = "apigateway-compliance-alertid"

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAMBDA_FILE = os.path.join(
    PROJECT_ROOT,
    "lambdas",
    "get-results-fraud-analysis",
    "lambda_function.py",
)


def print_header(title):
    print("\n" + "=" * 60)
    print(f"  {title}")
    print("=" * 60)


def zip_lambda_file(source_file):
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(source_file, "lambda_function.py")
    return buffer.getvalue()


def wait_for_lambda_update(lambda_client):
    waiter = lambda_client.get_waiter("function_updated_v2")
    waiter.wait(FunctionName=FUNCTION_NAME)


def update_lambda(lambda_client):
    print("\n  Updating Lambda function...")

    zip_bytes = zip_lambda_file(LAMBDA_FILE)

    lambda_client.update_function_code(
        FunctionName=FUNCTION_NAME,
        ZipFile=zip_bytes,
        Publish=False,
    )
    print("  Updated Lambda code")
    wait_for_lambda_update(lambda_client)

    lambda_client.update_function_configuration(
        FunctionName=FUNCTION_NAME,
        Environment={
            "Variables": {
                "REGION": REGION,
                "S3_BUCKET": "cn-fraud-analysis",
                "TRANSCRIPTIONS_PREFIX": TRANSCRIPTIONS_PREFIX,
                "ANALYSIS_PREFIX": ANALYSIS_PREFIX,
                "COMPLIANCE_PREFIX": COMPLIANCE_PREFIX,
                "AUDIO_PREFIX": AUDIO_PREFIX,
            }
        },
    )
    print("  Updated Lambda configuration")
    wait_for_lambda_update(lambda_client)
    print("  Lambda is ready")


def get_root_resource_id(apigw_client):
    resources = apigw_client.get_resources(restApiId=RESULTS_API_ID)
    for item in resources["items"]:
        if item["path"] == "/":
            return item["id"]
    raise RuntimeError("Root API resource not found")


def find_resource_by_path_part(apigw_client, parent_id, path_part):
    resources = apigw_client.get_resources(restApiId=RESULTS_API_ID)
    for item in resources["items"]:
        if item.get("parentId") == parent_id and item.get("pathPart") == path_part:
            return item["id"]
    return None


def ensure_resource(apigw_client, parent_id, path_part):
    resource_id = find_resource_by_path_part(apigw_client, parent_id, path_part)
    if resource_id:
        print(f"  Found resource /{path_part}")
        return resource_id

    response = apigw_client.create_resource(
        restApiId=RESULTS_API_ID,
        parentId=parent_id,
        pathPart=path_part,
    )
    print(f"  Created resource /{path_part}")
    return response["id"]


def ensure_method(apigw_client, resource_id, http_method, api_key_required=False):
    try:
        apigw_client.get_method(
            restApiId=RESULTS_API_ID,
            resourceId=resource_id,
            httpMethod=http_method,
        )
        print(f"  Found method {http_method}")
        return
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "NotFoundException":
            raise

    params = {
        "restApiId": RESULTS_API_ID,
        "resourceId": resource_id,
        "httpMethod": http_method,
        "authorizationType": "NONE",
    }
    if api_key_required:
        params["apiKeyRequired"] = True

    apigw_client.put_method(**params)
    print(f"  Created method {http_method}")


def ensure_get_integration(apigw_client, resource_id, lambda_uri):
    apigw_client.put_integration(
        restApiId=RESULTS_API_ID,
        resourceId=resource_id,
        httpMethod="GET",
        type="AWS_PROXY",
        integrationHttpMethod="POST",
        uri=lambda_uri,
    )
    print("  Upserted GET integration")


def ensure_options_cors(apigw_client, resource_id):
    ensure_method(apigw_client, resource_id, "OPTIONS", api_key_required=False)

    apigw_client.put_integration(
        restApiId=RESULTS_API_ID,
        resourceId=resource_id,
        httpMethod="OPTIONS",
        type="MOCK",
        requestTemplates={"application/json": '{"statusCode": 200}'},
    )

    apigw_client.put_method_response(
        restApiId=RESULTS_API_ID,
        resourceId=resource_id,
        httpMethod="OPTIONS",
        statusCode="200",
        responseParameters={
            "method.response.header.Access-Control-Allow-Headers": False,
            "method.response.header.Access-Control-Allow-Methods": False,
            "method.response.header.Access-Control-Allow-Origin": False,
        },
    )

    apigw_client.put_integration_response(
        restApiId=RESULTS_API_ID,
        resourceId=resource_id,
        httpMethod="OPTIONS",
        statusCode="200",
        responseParameters={
            "method.response.header.Access-Control-Allow-Headers": "'Content-Type,x-api-key'",
            "method.response.header.Access-Control-Allow-Methods": "'GET,OPTIONS'",
            "method.response.header.Access-Control-Allow-Origin": "'*'",
        },
    )
    print("  Upserted OPTIONS/CORS")


def ensure_lambda_permission(lambda_client):
    source_arn = (
        f"arn:aws:execute-api:{REGION}:{ACCOUNT_ID}:{RESULTS_API_ID}"
        f"/*/GET/{TARGET_RESOURCE_NAME}/*"
    )
    try:
        lambda_client.add_permission(
            FunctionName=FUNCTION_NAME,
            StatementId=LAMBDA_PERMISSION_STATEMENT_ID,
            Action="lambda:InvokeFunction",
            Principal="apigateway.amazonaws.com",
            SourceArn=source_arn,
        )
        print(f"  Added Lambda permission: {LAMBDA_PERMISSION_STATEMENT_ID}")
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ResourceConflictException":
            print(f"  Lambda permission already exists: {LAMBDA_PERMISSION_STATEMENT_ID}")
        else:
            raise


def deploy_api(apigw_client):
    apigw_client.create_deployment(
        restApiId=RESULTS_API_ID,
        stageName=STAGE_NAME,
        description="Add compliance route to get-results-fraud-analysis",
    )
    print(f"  Deployed API to stage: {STAGE_NAME}")


def ensure_api_route(apigw_client, lambda_client):
    print("\n  Updating API Gateway...")

    root_id = get_root_resource_id(apigw_client)
    compliance_id = ensure_resource(apigw_client, root_id, TARGET_RESOURCE_NAME)
    compliance_alert_id = ensure_resource(apigw_client, compliance_id, "{alert_id}")

    ensure_method(apigw_client, compliance_alert_id, "GET", api_key_required=True)

    lambda_uri = (
        f"arn:aws:apigateway:{REGION}:lambda:path/2015-03-31/functions/"
        f"arn:aws:lambda:{REGION}:{ACCOUNT_ID}:function:{FUNCTION_NAME}/invocations"
    )
    ensure_get_integration(apigw_client, compliance_alert_id, lambda_uri)
    ensure_options_cors(apigw_client, compliance_alert_id)
    ensure_lambda_permission(lambda_client)
    deploy_api(apigw_client)


def main():
    print_header("Deploy Get Results Compliance Route")

    if not os.path.isfile(LAMBDA_FILE):
        raise FileNotFoundError(f"Lambda source file not found: {LAMBDA_FILE}")

    session = boto3.Session(region_name=REGION)
    lambda_client = session.client("lambda")
    apigw_client = session.client("apigateway")

    print(f"  Region:        {REGION}")
    print(f"  Results API:   {RESULTS_API_ID}")
    print(f"  Lambda:        {FUNCTION_NAME}")

    update_lambda(lambda_client)
    ensure_api_route(apigw_client, lambda_client)

    print_header("Deployment Complete")
    print(f"  Lambda updated: {FUNCTION_NAME}")
    print(
        "  Endpoint: "
        f"https://{RESULTS_API_ID}.execute-api.{REGION}.amazonaws.com/{STAGE_NAME}/compliance/{{alert_id}}"
    )


if __name__ == "__main__":
    main()
