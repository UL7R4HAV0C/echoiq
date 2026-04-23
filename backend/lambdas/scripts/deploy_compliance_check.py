"""
Deploy compliance-check-fraud-analysis Lambda (Lambda 6) using boto3.

Creates or updates:
- IAM role and inline policy
- Lambda function code and configuration
- S3 EventBridge delivery on the bucket
- EventBridge rule and target for transcript object creation
- EventBridge invoke permission for the Lambda

Run from cmd:
    python scripts/deploy_compliance_check.py
"""

import json
import os
import sys
import time
import zipfile
from io import BytesIO

import boto3
from botocore.exceptions import ClientError


REGION = "ap-south-1"
S3_BUCKET = "cn-fraud-analysis"
INPUT_PREFIX = "transcriptions/"
OUTPUT_PREFIX = "compliance/"
RUNTIME = "python3.11"
FUNCTION_NAME = "compliance-check-fraud-analysis"
ROLE_NAME = "lambda-compliance-check-fraud-analysis-role"
POLICY_NAME = "lambda6-permissions"
PROMPT_VERSION = "DRAFT"
TIMEOUT = 120
MEMORY_SIZE = 256
EVENTBRIDGE_STATEMENT_ID = "eventbridge-trigger-l6"
EVENT_RULE_NAME = "cn-fraud-analysis-trigger-lambda6"
TARGET_ID = "compliance-check-target"
PROMPT_ID = "I5KDHUTF94"

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAMBDA_FILE = os.path.join(
    PROJECT_ROOT,
    "lambdas",
    "compliance-check-fraud-analysis",
    "lambda_function.py",
)
TRUST_POLICY_FILE = os.path.join(PROJECT_ROOT, "config", "iam", "trust-policy.json")
PERMISSIONS_FILE = os.path.join(PROJECT_ROOT, "config", "iam", "lambda6-permissions.json")


def print_header(title):
    print("\n" + "=" * 60)
    print(f"  {title}")
    print("=" * 60)


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_text(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def zip_lambda_file(source_file):
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(source_file, "lambda_function.py")
    return buffer.getvalue()


def replace_placeholders(raw_text, account_id):
    return (
        raw_text.replace("<ACCOUNT_ID>", account_id)
        .replace("<AWS_REGION>", REGION)
        .replace("<S3_BUCKET_NAME>", S3_BUCKET)
    )


def get_account_id(sts_client):
    return sts_client.get_caller_identity()["Account"]


def wait_for_iam_propagation():
    """IAM changes are eventually consistent; give Lambda create/update a clean shot."""
    print("  Waiting 10 seconds for IAM propagation...")
    time.sleep(10)


def upsert_lambda_permission(lambda_client, *, statement_id, principal, source_arn):
    try:
        lambda_client.add_permission(
            FunctionName=FUNCTION_NAME,
            StatementId=statement_id,
            Action="lambda:InvokeFunction",
            Principal=principal,
            SourceArn=source_arn,
        )
        print(f"  Added permission: {statement_id}")
    except ClientError as exc:
        error_code = exc.response["Error"]["Code"]
        if error_code == "ResourceConflictException":
            print(f"  Permission already exists: {statement_id}")
        else:
            raise


def ensure_iam_role(iam_client, account_id):
    print("\n  Ensuring IAM role and inline policy...")

    trust_policy = load_json(TRUST_POLICY_FILE)
    policy_doc = replace_placeholders(load_text(PERMISSIONS_FILE), account_id)

    role_arn = None

    try:
        response = iam_client.get_role(RoleName=ROLE_NAME)
        role_arn = response["Role"]["Arn"]
        print(f"  Found role: {ROLE_NAME}")
    except iam_client.exceptions.NoSuchEntityException:
        response = iam_client.create_role(
            RoleName=ROLE_NAME,
            AssumeRolePolicyDocument=json.dumps(trust_policy),
            Description="IAM role for compliance-check-fraud-analysis Lambda",
        )
        role_arn = response["Role"]["Arn"]
        print(f"  Created role: {ROLE_NAME}")
        wait_for_iam_propagation()

    iam_client.put_role_policy(
        RoleName=ROLE_NAME,
        PolicyName=POLICY_NAME,
        PolicyDocument=policy_doc,
    )
    print(f"  Attached inline policy: {POLICY_NAME}")

    return role_arn


def ensure_lambda(lambda_client, role_arn, prompt_arn):
    print("\n  Ensuring Lambda function...")

    zip_bytes = zip_lambda_file(LAMBDA_FILE)
    env_vars = {
        "S3_BUCKET": S3_BUCKET,
        "INPUT_PREFIX": INPUT_PREFIX,
        "OUTPUT_PREFIX": OUTPUT_PREFIX,
        "PROMPT_ARN": prompt_arn,
        "PROMPT_VERSION": PROMPT_VERSION,
    }

    try:
        lambda_client.get_function(FunctionName=FUNCTION_NAME)
        exists = True
        print(f"  Found function: {FUNCTION_NAME}")
    except lambda_client.exceptions.ResourceNotFoundException:
        exists = False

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
            error_code = exc.response["Error"]["Code"]
            if error_code != "InvalidParameterValueException":
                raise
            print("  Lambda create hit IAM propagation delay, retrying after 10 seconds...")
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
        print(f"  Created function: {FUNCTION_NAME}")
    else:
        lambda_client.update_function_code(
            FunctionName=FUNCTION_NAME,
            ZipFile=zip_bytes,
            Publish=False,
        )
        print("  Updated Lambda code")

        code_waiter = lambda_client.get_waiter("function_updated_v2")
        code_waiter.wait(FunctionName=FUNCTION_NAME)
        print("  Lambda code update completed")

        lambda_client.update_function_configuration(
            FunctionName=FUNCTION_NAME,
            Role=role_arn,
            Runtime=RUNTIME,
            Handler="lambda_function.lambda_handler",
            Timeout=TIMEOUT,
            MemorySize=MEMORY_SIZE,
            Environment={"Variables": env_vars},
        )
        print("  Updated Lambda configuration")

    waiter = lambda_client.get_waiter("function_updated_v2")
    waiter.wait(FunctionName=FUNCTION_NAME)
    print("  Lambda is active")


def ensure_bucket_eventbridge(s3_client):
    print("\n  Ensuring S3 EventBridge delivery...")

    current = s3_client.get_bucket_notification_configuration(Bucket=S3_BUCKET)
    payload = {}

    if current.get("LambdaFunctionConfigurations"):
        payload["LambdaFunctionConfigurations"] = current["LambdaFunctionConfigurations"]
    if current.get("TopicConfigurations"):
        payload["TopicConfigurations"] = current["TopicConfigurations"]
    if current.get("QueueConfigurations"):
        payload["QueueConfigurations"] = current["QueueConfigurations"]

    if current.get("EventBridgeConfiguration") == {}:
        print("  EventBridge delivery already enabled on bucket")
        return

    payload["EventBridgeConfiguration"] = {}

    s3_client.put_bucket_notification_configuration(
        Bucket=S3_BUCKET,
        NotificationConfiguration=payload,
    )
    print("  Enabled EventBridge delivery for bucket events")


def ensure_eventbridge_rule(events_client, lambda_arn):
    print("\n  Ensuring EventBridge rule and target...")

    event_pattern = {
        "source": ["aws.s3"],
        "detail-type": ["Object Created"],
        "detail": {
            "bucket": {
                "name": [S3_BUCKET]
            },
            "object": {
                "key": [
                    {
                        "prefix": INPUT_PREFIX
                    }
                ]
            }
        }
    }

    response = events_client.put_rule(
        Name=EVENT_RULE_NAME,
        EventPattern=json.dumps(event_pattern),
        State="ENABLED",
        Description="Trigger compliance-check-fraud-analysis for transcription JSON files",
    )
    print(f"  Upserted rule: {EVENT_RULE_NAME}")

    target_response = events_client.put_targets(
        Rule=EVENT_RULE_NAME,
        Targets=[
            {
                "Id": TARGET_ID,
                "Arn": lambda_arn,
            }
        ],
    )
    if target_response.get("FailedEntryCount", 0):
        raise RuntimeError(f"Failed to attach EventBridge target: {target_response['FailedEntries']}")
    print(f"  Upserted target: {TARGET_ID}")
    return response["RuleArn"]


def ensure_eventbridge_permission(lambda_client, rule_arn):
    print("\n  Ensuring EventBridge invoke permission...")
    upsert_lambda_permission(
        lambda_client,
        statement_id=EVENTBRIDGE_STATEMENT_ID,
        principal="events.amazonaws.com",
        source_arn=rule_arn,
    )


def main():
    print_header("Deploy Compliance Check Lambda")

    if not os.path.isfile(LAMBDA_FILE):
        print(f"  ERROR: Lambda source file not found: {LAMBDA_FILE}")
        sys.exit(1)

    session = boto3.Session(region_name=REGION)
    sts_client = session.client("sts")
    iam_client = session.client("iam")
    lambda_client = session.client("lambda")
    s3_client = session.client("s3")
    events_client = session.client("events")

    account_id = get_account_id(sts_client)
    prompt_arn = f"arn:aws:bedrock:{REGION}:{account_id}:prompt/{PROMPT_ID}"

    print(f"  Account ID: {account_id}")
    print(f"  Region:     {REGION}")
    print(f"  Bucket:     {S3_BUCKET}")
    print(f"  Prompt ARN: {prompt_arn}")

    role_arn = ensure_iam_role(iam_client, account_id)
    ensure_lambda(lambda_client, role_arn, prompt_arn)

    function = lambda_client.get_function(FunctionName=FUNCTION_NAME)
    lambda_arn = function["Configuration"]["FunctionArn"]

    ensure_bucket_eventbridge(s3_client)
    rule_arn = ensure_eventbridge_rule(events_client, lambda_arn)
    ensure_eventbridge_permission(lambda_client, rule_arn)

    print_header("Deployment Complete")
    print(f"  Function: {FUNCTION_NAME}")
    print(f"  Role:     {ROLE_NAME}")
    print(f"  Trigger:  EventBridge for s3://{S3_BUCKET}/{INPUT_PREFIX}*.json")
    print(f"  Output:   s3://{S3_BUCKET}/{OUTPUT_PREFIX}")


if __name__ == "__main__":
    main()
