"""Create the ECR repo for voice_features + a shared IAM execution role for all Lambdas.

Run from repo root (PowerShell):
  python backend/lambdas/scripts/setup_ecr_and_iam.py

Prints the role ARN — paste into backend/.env as LAMBDA_ROLE_ARN.
"""
import json

import boto3

REGION = "ap-south-1"
ROLE_NAME = "EchoIQ_echoiq_lambda_role"
ECR_REPOS = ["echoiq-voice-features"]

iam = boto3.client("iam")
ecr = boto3.client("ecr", region_name=REGION)

for repo in ECR_REPOS:
    try:
        ecr.create_repository(
            repositoryName=repo,
            imageScanningConfiguration={"scanOnPush": True},
        )
        print(f"Created ECR repo {repo}")
    except ecr.exceptions.RepositoryAlreadyExistsException:
        print(f"ECR repo {repo} already exists")

trust = {
    "Version": "2012-10-17",
    "Statement": [{
        "Effect": "Allow",
        "Principal": {"Service": "lambda.amazonaws.com"},
        "Action": "sts:AssumeRole",
    }],
}
try:
    iam.create_role(
        RoleName=ROLE_NAME,
        AssumeRolePolicyDocument=json.dumps(trust),
        Description="Shared execution role for all EchoIQ_* EchoIQ Lambdas",
    )
    print(f"Created IAM role {ROLE_NAME}")
except iam.exceptions.EntityAlreadyExistsException:
    print(f"IAM role {ROLE_NAME} already exists")

policy = {
    "Version": "2012-10-17",
    "Statement": [
        {"Effect": "Allow", "Action": ["logs:CreateLogGroup", "logs:CreateLogStream",
                                        "logs:PutLogEvents"], "Resource": "*"},
        {"Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject", "s3:ListBucket",
                                        "s3:DeleteObject", "s3:GetObjectTagging",
                                        "s3:PutObjectTagging"],
         "Resource": ["arn:aws:s3:::echoiq-demo-bucket",
                      "arn:aws:s3:::echoiq-demo-bucket/*"]},
        {"Effect": "Allow", "Action": ["bedrock:Converse", "bedrock:InvokeModel",
                                        "bedrock:GetPrompt"],
         "Resource": "*"},
        {"Effect": "Allow", "Action": ["lambda:InvokeFunction"], "Resource": "*"},
    ],
}
iam.put_role_policy(
    RoleName=ROLE_NAME,
    PolicyName="echoiq-inline",
    PolicyDocument=json.dumps(policy),
)
print("Attached inline policy to role")

role = iam.get_role(RoleName=ROLE_NAME)["Role"]
print("\n=== IAM + ECR setup complete ===")
print(f"ROLE_ARN={role['Arn']}")
print("\nAdd to backend/.env:")
print(f"  LAMBDA_ROLE_ARN={role['Arn']}")
