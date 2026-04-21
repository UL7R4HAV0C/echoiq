"""Deploy the backend to AWS App Runner.

Flow:
    1. Build the Docker image from backend/
    2. Push it to ECR
    3. Trigger App Runner to pull the new image and deploy

Prereq:
    - The App Runner service must already exist (create once in the AWS console).
    - infrastructure/aws_config.json is filled in.
    - Docker Desktop is running.

Run from PowerShell at project root:
    python infrastructure/deploy_backend.py
"""
from __future__ import annotations

import argparse
import base64
import json
import subprocess
import sys
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = Path(__file__).resolve().parent / "aws_config.json"


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        sys.exit(
            f"ERROR: {CONFIG_PATH} not found.\n"
            f"Copy aws_config.example.json to aws_config.json and fill in values."
        )
    return json.loads(CONFIG_PATH.read_text())


def ecr_login(region: str) -> None:
    ecr = boto3.client("ecr", region_name=region)
    token_data = ecr.get_authorization_token()["authorizationData"][0]
    username, password = base64.b64decode(token_data["authorizationToken"]).decode().split(":", 1)
    endpoint = token_data["proxyEndpoint"]
    subprocess.run(
        ["docker", "login", "-u", username, "--password-stdin", endpoint],
        input=password.encode(),
        check=True,
    )


def build_and_push(cfg: dict, tag: str) -> str:
    region = cfg["region"]
    image_uri = f"{cfg['account_id']}.dkr.ecr.{region}.amazonaws.com/{cfg['ecr_repo']}:{tag}"

    ecr_login(region)

    print(f"Building backend image as {image_uri}...")
    subprocess.run(["docker", "build", "-t", image_uri, str(ROOT / "backend")], check=True)

    print(f"Pushing to ECR...")
    subprocess.run(["docker", "push", image_uri], check=True)

    return image_uri


def trigger_deployment(cfg: dict) -> None:
    apprunner = boto3.client("apprunner", region_name=cfg["region"])
    service_arn = cfg["app_runner_service_arn"]
    print(f"Triggering App Runner deployment for {service_arn}...")
    apprunner.start_deployment(ServiceArn=service_arn)
    print("Deployment started. Monitor in AWS console (~3-5 min).")


def teardown(cfg: dict) -> None:
    apprunner = boto3.client("apprunner", region_name=cfg["region"])
    service_arn = cfg["app_runner_service_arn"]
    print(f"Deleting App Runner service {service_arn}...")
    apprunner.delete_service(ServiceArn=service_arn)
    print("Delete requested (takes ~1 min to finish).")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", default="latest", help="Docker image tag")
    parser.add_argument(
        "--skip-build",
        action="store_true",
        help="Skip Docker build/push, just trigger App Runner redeployment",
    )
    parser.add_argument("--teardown", action="store_true", help="Delete the App Runner service")
    args = parser.parse_args()

    cfg = load_config()

    if args.teardown:
        teardown(cfg)
        return

    if not args.skip_build:
        build_and_push(cfg, args.tag)

    trigger_deployment(cfg)


if __name__ == "__main__":
    main()
