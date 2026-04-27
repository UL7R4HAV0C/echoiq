"""
Update IAM Policies — reads from config/iam/lambda{N}-permissions.json
Applies each Lambda's policy to its live IAM role via boto3.

Run from project root in PowerShell: python scripts/update_iam_policies.py
"""

import boto3
import json
import os
import sys

REGION     = "ap-south-1"
ACCOUNT_ID = "123456789012"
S3_BUCKET  = "cn-fraud-analysis"

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IAM_DIR  = os.path.join(BASE_DIR, "backend", "config", "iam")

LAMBDAS = {
    "L1":  ("lambda-start-transcription-fraud-analysis-role",    "lambda1-permissions.json"),
    "L2":  ("lambda-enhance-and-save-fraud-analysis-role",       "lambda2-permissions.json"),
    "L2b": ("lambda-gemini-transcription-fraud-analysis-role",   "lambda2b-permissions.json"),
    "L3":  ("lambda-receive-upload-fraud-analysis-role",         "lambda3-permissions.json"),
    "L4":  ("lambda-get-results-fraud-analysis-role",            "lambda4-permissions.json"),
    "L5":  ("lambda-call-analysis-fraud-analysis-role",          "lambda5-permissions.json"),
    "L6":  ("lambda-compliance-check-fraud-analysis-role",       "lambda6-permissions.json"),
    "L7":  ("lambda-regional-analysis-fraud-analysis-role",      "lambda7-permissions.json"),
    "L8":  ("lambda-generate-presigned-url-fraud-analysis-role", "lambda8-permissions.json"),
    "L9":  ("lambda-get-full-fraud-analysis-role",               "lambda9-permissions.json"),
    "L10": ("lambda-get-list-fraud-analysis-role",               "lambda10-permissions.json"),
}

iam = boto3.client("iam", region_name=REGION)


def load_policy(filename):
    path = os.path.join(IAM_DIR, filename)
    with open(path, encoding="utf-8") as f:
        content = f.read()
    content = content.replace("<ACCOUNT_ID>", ACCOUNT_ID)
    content = content.replace("<AWS_REGION>", REGION)
    content = content.replace("<S3_BUCKET_NAME>", S3_BUCKET)
    return json.loads(content)


def apply_policy(label, role_name, policy_file):
    policy_name = policy_file.replace(".json", "")
    print(f"\n  [{label}] {role_name}")
    try:
        policy_doc = load_policy(policy_file)
    except Exception as e:
        print(f"  ✗ Failed to load {policy_file}: {e}")
        return False

    try:
        iam.put_role_policy(
            RoleName=role_name,
            PolicyName=policy_name,
            PolicyDocument=json.dumps(policy_doc),
        )
        print(f"  ✓ Applied {policy_name}")
        return True
    except Exception as e:
        print(f"  ✗ AWS error: {e}")
        return False


def main():
    print("=" * 55)
    print("  Update IAM Policies — Fraud Analytics Pipeline")
    print("=" * 55)
    print(f"  Account : {ACCOUNT_ID}")
    print(f"  Region  : {REGION}")
    print(f"  Bucket  : {S3_BUCKET}")
    print(f"  Source  : config/iam/")
    print()

    # Show menu
    labels = list(LAMBDAS.keys())
    print("  Select Lambdas to update:")
    print("  [a] All")
    for i, label in enumerate(labels, 1):
        role, pfile = LAMBDAS[label]
        print(f"  [{i}] {label} — {pfile}")

    choice = input("\n  Enter choice (a / number / comma-separated e.g. 1,3,6): ").strip().lower()

    if choice == "a":
        selected = labels
    else:
        selected = []
        for part in choice.split(","):
            part = part.strip()
            if part.isdigit() and 1 <= int(part) <= len(labels):
                selected.append(labels[int(part) - 1])
            else:
                print(f"  Skipping invalid choice: {part}")

    if not selected:
        print("  Nothing selected. Exiting.")
        sys.exit(0)

    print(f"\n  Updating: {selected}")
    passed = failed = 0

    for label in selected:
        role_name, policy_file = LAMBDAS[label]
        ok = apply_policy(label, role_name, policy_file)
        if ok:
            passed += 1
        else:
            failed += 1

    print("\n" + "=" * 55)
    print(f"  Done. Passed: {passed}  Failed: {failed}")
    print("=" * 55)

    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
