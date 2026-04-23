"""
IAM Audit — compares live AWS IAM policies against local config/iam/ files.
Run from project root in PowerShell: python scripts/audit_iam.py
"""

import boto3
import json
import os

REGION      = "ap-south-1"
ACCOUNT_ID  = "123456789012"
S3_BUCKET   = "cn-fraud-analysis"
BASE_DIR    = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IAM_DIR     = os.path.join(BASE_DIR, "config", "iam")

LAMBDAS = {
    "L1":  ("start-transcription-fraud-analysis",         "lambda-start-transcription-fraud-analysis-role",         "lambda1-permissions.json"),
    "L2":  ("enhance-and-save-fraud-analysis",            "lambda-enhance-and-save-fraud-analysis-role",            "lambda2-permissions.json"),
    "L2b": ("gemini-transcription-fraud-analysis",        "lambda-gemini-transcription-fraud-analysis-role",        "lambda2b-permissions.json"),
    "L3":  ("receive-and-upload-fraud-analysis",          "lambda-receive-upload-fraud-analysis-role",              "lambda3-permissions.json"),
    "L4":  ("get-results-fraud-analysis",                 "lambda-get-results-fraud-analysis-role",                 "lambda4-permissions.json"),
    "L5":  ("call-analysis-fraud-analysis",               "lambda-call-analysis-fraud-analysis-role",               "lambda5-permissions.json"),
    "L6":  ("compliance-check-fraud-analysis",            "lambda-compliance-check-fraud-analysis-role",            "lambda6-permissions.json"),
    "L7":  ("regional-analysis-fraud-analysis",           "lambda-regional-analysis-fraud-analysis-role",           "lambda7-permissions.json"),
    "L8":  ("generate-presigned-url-fraud-analysis",      "lambda-generate-presigned-url-fraud-analysis-role",      "lambda8-permissions.json"),
    "L9":  ("get-full-fraud-analysis",                    "lambda-get-full-fraud-analysis-role",                    "lambda9-permissions.json"),
    "L10": ("get-list-fraud-analysis",                    "lambda-get-list-fraud-analysis-role",                    "lambda10-permissions.json"),
}

iam = boto3.client("iam", region_name=REGION)


def normalize_statement(stmt):
    """Normalize a policy statement for comparison — strip Sid, sort Action/Resource to arrays."""
    s = {k: v for k, v in stmt.items() if k != "Sid"}
    for field in ("Action", "NotAction", "Resource", "NotResource"):
        if field in s:
            val = s[field]
            s[field] = sorted(val) if isinstance(val, list) else [val]
    return json.dumps(s, sort_keys=True)


def load_local_policy(filename):
    """Load local IAM policy file, replacing placeholders."""
    path = os.path.join(IAM_DIR, filename)
    if not os.path.exists(path):
        return None, f"File not found: {path}"
    with open(path, encoding="utf-8") as f:
        content = f.read()
    content = content.replace("<ACCOUNT_ID>", ACCOUNT_ID)
    content = content.replace("<AWS_REGION>", REGION)
    content = content.replace("<S3_BUCKET_NAME>", S3_BUCKET)
    policy = json.loads(content)
    return set(normalize_statement(s) for s in policy.get("Statement", [])), None


def fetch_live_policies(role_name):
    """Fetch all inline policy statements from a live IAM role."""
    try:
        resp = iam.list_role_policies(RoleName=role_name)
        policy_names = resp.get("PolicyNames", [])
    except Exception as e:
        return None, f"Cannot list policies: {e}"

    all_statements = []
    for policy_name in policy_names:
        try:
            resp = iam.get_role_policy(RoleName=role_name, PolicyName=policy_name)
            doc = resp["PolicyDocument"]
            all_statements.extend(doc.get("Statement", []))
        except Exception as e:
            return None, f"Cannot get policy '{policy_name}': {e}"

    return set(normalize_statement(s) for s in all_statements), None


def audit_lambda(label, fn_name, role_name, policy_file):
    print(f"\n{'─'*60}")
    print(f"  {label}  |  {fn_name}")
    print(f"  Role : {role_name}")
    print(f"  File : {policy_file}")
    print(f"{'─'*60}")

    local_stmts, err = load_local_policy(policy_file)
    if err:
        print(f"  ✗ LOCAL ERROR: {err}")
        return

    live_stmts, err = fetch_live_policies(role_name)
    if err:
        print(f"  ✗ AWS ERROR: {err}")
        return

    matched = local_stmts & live_stmts
    missing = local_stmts - live_stmts   # in local file but NOT on live role
    extra   = live_stmts - local_stmts   # on live role but NOT in local file

    print(f"  ✓ Matched  : {len(matched)} statement(s)")

    if missing:
        print(f"  ✗ MISSING  : {len(missing)} statement(s) — in local file but NOT on live role (will cause 403s)")
        for s in missing:
            parsed = json.loads(s)
            print(f"      Action  : {parsed.get('Action')}")
            print(f"      Resource: {parsed.get('Resource')}")
            print()
    else:
        print(f"  ✓ Missing  : 0")

    if extra:
        print(f"  ~ Extra    : {len(extra)} statement(s) — on live role but NOT in local file")
        for s in extra:
            parsed = json.loads(s)
            print(f"      Action  : {parsed.get('Action')}")
            print(f"      Resource: {parsed.get('Resource')}")
            print()
    else:
        print(f"  ✓ Extra    : 0")

    if not missing and not extra:
        print(f"  ✓ FULLY IN SYNC")


def main():
    print("=" * 60)
    print("  IAM AUDIT — Fraud Analytics Pipeline")
    print("=" * 60)

    summary = {"ok": [], "missing": [], "extra": [], "error": []}

    for label, (fn_name, role_name, policy_file) in LAMBDAS.items():
        local_stmts, lerr = load_local_policy(policy_file)
        live_stmts, aerr  = fetch_live_policies(role_name)

        if lerr or aerr:
            summary["error"].append(label)
        else:
            missing = local_stmts - live_stmts
            extra   = live_stmts - local_stmts
            if missing:
                summary["missing"].append(label)
            elif extra:
                summary["extra"].append(label)
            else:
                summary["ok"].append(label)

        audit_lambda(label, fn_name, role_name, policy_file)

    print(f"\n{'='*60}")
    print("  SUMMARY")
    print(f"{'='*60}")
    print(f"  ✓ In sync : {summary['ok']}")
    print(f"  ✗ Missing : {summary['missing']}  ← needs attention")
    print(f"  ~ Extra   : {summary['extra']}  ← review manually")
    print(f"  ! Errors  : {summary['error']}")
    print()


if __name__ == "__main__":
    main()
