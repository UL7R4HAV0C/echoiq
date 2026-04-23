"""
Fetches missing values for docs/environment-resources.md
Run from project root in PowerShell: python scripts/fetch_env_resources.py
"""

import boto3
import json

REGION = "ap-south-1"
PROMPT_IDS = {
    "enhance-transcript": "OVCBH9J98F",
    "fraud-analysis":     "K783CCACNI",
    "compliance":         "I5KDHUTF94",
}
LAMBDA_NAMES = {
    "L2b": "gemini-transcription-fraud-analysis",
    "L10": "get-list-fraud-analysis",
}

lambda_client   = boto3.client("lambda",         region_name=REGION)
apigw_client    = boto3.client("apigateway",     region_name=REGION)
bedrock_client  = boto3.client("bedrock-agent",  region_name=REGION)


def fetch_lambda_roles():
    print("\n=== IAM Roles ===")
    for label, name in LAMBDA_NAMES.items():
        try:
            resp = lambda_client.get_function_configuration(FunctionName=name)
            role = resp["Role"]
            role_name = role.split("/")[-1]
            print(f"  {label} ({name}): {role_name}")
        except Exception as e:
            print(f"  {label} ({name}): ERROR — {e}")


def fetch_api_keys():
    print("\n=== API Gateway Keys ===")
    try:
        resp = apigw_client.get_api_keys(includeValues=True)
        keys = resp.get("items", [])
        if not keys:
            print("  No API keys found.")
        for key in keys:
            print(f"  Name : {key['name']}")
            print(f"  Value: {key['value']}")
            print()
    except Exception as e:
        print(f"  ERROR — {e}")


def fetch_prompt_versions():
    print("\n=== Bedrock Prompt Versions ===")
    for prompt_name, prompt_id in PROMPT_IDS.items():
        print(f"\n  [{prompt_name}] ID: {prompt_id}")
        try:
            resp = bedrock_client.get_prompt(promptIdentifier=prompt_id)
            print(f"    Name   : {resp.get('name')}")
            print(f"    Version: {resp.get('version')}")
            print(f"    ARN    : {resp.get('arn')}")
        except Exception as e:
            print(f"    ERROR — {e}")


if __name__ == "__main__":
    fetch_lambda_roles()
    fetch_api_keys()
    fetch_prompt_versions()
    print("\nDone.")
