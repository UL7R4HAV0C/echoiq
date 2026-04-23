"""Deploy the EchoIQ emotion prompt to Bedrock Prompt Management.

Creates or updates a Bedrock prompt named `EchoIQ_echoiq_emotion_analysis` from
`backend/lambdas/config/prompts/fraud-analysis-prompt.json`. Uses boto3 directly to avoid the
garbled-text issue that happens when large prompt bodies are shelled through the AWS CLI.

Run from repo root (PowerShell):
  python backend/lambdas/scripts/deploy_prompts.py
"""
import json
import os
import sys

import boto3

REGION = "ap-south-1"
PROMPT_NAME = "EchoIQ_echoiq_emotion_analysis"
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROMPT_FILE = os.path.join(PROJECT_ROOT, "config", "prompts", "fraud-analysis-prompt.json")


def load_config():
    with open(PROMPT_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def find_existing(agent, name):
    for page in agent.get_paginator("list_prompts").paginate():
        for p in page.get("promptSummaries", []):
            if p["name"] == name:
                return p["id"]
    return None


def create_prompt(agent, config):
    resp = agent.create_prompt(
        name=PROMPT_NAME,
        description=config.get("description", ""),
        defaultVariant=config.get("defaultVariant", "default"),
        variants=config["variants"],
    )
    return resp["id"], resp["arn"], resp.get("version", "DRAFT")


def update_prompt(agent, prompt_id, config):
    resp = agent.update_prompt(
        promptIdentifier=prompt_id,
        name=PROMPT_NAME,
        description=config.get("description", ""),
        defaultVariant=config.get("defaultVariant", "default"),
        variants=config["variants"],
    )
    return resp["id"], resp["arn"], resp.get("version", "DRAFT")


def publish_version(agent, prompt_id):
    resp = agent.create_prompt_version(promptIdentifier=prompt_id)
    return resp["version"]


def main():
    config = load_config()
    agent = boto3.client("bedrock-agent", region_name=REGION)

    existing_id = find_existing(agent, PROMPT_NAME)
    if existing_id:
        print(f"Updating existing prompt {PROMPT_NAME} ({existing_id})...")
        pid, arn, _ = update_prompt(agent, existing_id, config)
    else:
        print(f"Creating prompt {PROMPT_NAME}...")
        pid, arn, _ = create_prompt(agent, config)

    version = publish_version(agent, pid)
    print("\n=== Bedrock prompt deployed ===")
    print(f"  ID:      {pid}")
    print(f"  ARN:     {arn}")
    print(f"  Version: {version}")
    print("\nAdd to backend/.env:")
    print(f"  BEDROCK_EMOTION_PROMPT_ARN={arn}")
    print(f"  BEDROCK_EMOTION_PROMPT_VERSION={version}")


if __name__ == "__main__":
    main()
