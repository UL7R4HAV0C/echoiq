"""
Update Trigger Configuration
=============================
Applies S3 bucket notification config and fixes EventBridge rules.

Actions:
  1. Put S3 bucket notification configuration (config/s3-notification.json)
       - audio/              → L2b gemini-transcription  (was L1 — now fixed)
       - transcriptions/     → L5 call-analysis          (unchanged)
       - transcriptions_regional/ → L7 regional-analysis (unchanged)
       NOTE: L6 (compliance-check) stays on EventBridge — S3 does not allow two lambdas
       with identical prefix+suffix filters on the same event type (L5 and L6 would clash).

  2. Ensure Lambda resource-based permissions allow S3 to invoke L2b and L6
       - L5 and L7 already have these from original setup

  3. Fix EventBridge rules targeting L6
       - Detects three problem patterns:
           a) No key filter at all — fires for every S3 write
           b) prefix+suffix as OR list — fires for transcriptions/* OR *.json (catches metadata/.json)
           c) suffix-only — fires for all .json writes
       - For rules with both prefix+suffix (OR): removes suffix, keeps only prefix
           EventBridge does not support $and within a single field array; L6 checks suffix internally
       - For rules with no prefix: adds transcriptions/ prefix filter

Run from project root:
    python scripts/update_triggers.py
"""

import json
import os
import sys

import boto3
from botocore.exceptions import ClientError

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

# ── Config ─────────────────────────────────────────────────────────────────────
REGION    = "ap-south-1"
S3_BUCKET = "cn-fraud-analysis"

L2B_FUNCTION = "gemini-transcription-fraud-analysis"
L6_FUNCTION  = "compliance-check-fraud-analysis"

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR   = os.path.join(PROJECT_ROOT, "config")
EVENTS_DIR   = os.path.join(CONFIG_DIR, "events")

# ── AWS Clients ────────────────────────────────────────────────────────────────
s3         = boto3.client("s3",     region_name=REGION)
lam        = boto3.client("lambda", region_name=REGION)
events     = boto3.client("events", region_name=REGION)
sts        = boto3.client("sts",    region_name=REGION)

# ── Helpers ────────────────────────────────────────────────────────────────────
CHECK = "\u2713"
CROSS = "\u2717"
WARN  = "\u26A0"
ARROW = "\u2192"


def ok(msg):   print(f"  {CHECK} {msg}")
def fail(msg): print(f"  {CROSS} {msg}")
def warn(msg): print(f"  {WARN}  {msg}")
def info(msg): print(f"  {ARROW} {msg}")


def section(title):
    print(f"\n{'=' * 60}")
    print(f"  {title}")
    print(f"{'=' * 60}")


def get_account_id():
    try:
        return sts.get_caller_identity()["Account"]
    except ClientError as e:
        fail(f"Could not get account ID: {e}")
        sys.exit(1)


# ── Step 1: Apply S3 Notification Config ───────────────────────────────────────
def apply_s3_notifications():
    section("Step 1: Apply S3 Bucket Notification Configuration")

    config_path = os.path.join(EVENTS_DIR, "s3-notification.json")
    if not os.path.exists(config_path):
        fail(f"Config file not found: {config_path}")
        return False

    with open(config_path, "r", encoding="utf-8") as f:
        raw = f.read()

    account_id = get_account_id()
    raw = raw.replace("<AWS_REGION>", REGION).replace("<ACCOUNT_ID>", account_id)
    config = json.loads(raw)

    info(f"Applying {len(config['LambdaFunctionConfigurations'])} notification rule(s) to {S3_BUCKET}")
    for rule in config["LambdaFunctionConfigurations"]:
        fn_name = rule["LambdaFunctionArn"].split(":")[-1]
        filters = rule.get("Filter", {}).get("Key", {}).get("FilterRules", [])
        filter_str = ", ".join(f"{r['Name']}={r['Value']}" for r in filters)
        info(f"  {rule['Id']}: {fn_name}  [{filter_str}]")

    try:
        s3.put_bucket_notification_configuration(
            Bucket=S3_BUCKET,
            NotificationConfiguration=config,
        )
        ok("S3 notification configuration applied successfully")
        return True
    except ClientError as e:
        fail(f"Failed to apply S3 notifications: {e.response['Error']['Code']}")
        print(f"    {e.response['Error']['Message']}")
        return False


# ── Step 2: Ensure Lambda Permissions for S3 Invocation ───────────────────────
def ensure_s3_invoke_permission(function_name, statement_id):
    """Add S3 invoke permission to Lambda if not already present."""
    account_id = get_account_id()
    source_arn = f"arn:aws:s3:::{S3_BUCKET}"

    # Check if permission already exists
    try:
        policy = lam.get_policy(FunctionName=function_name)
        statements = json.loads(policy["Policy"]).get("Statement", [])
        for stmt in statements:
            if stmt.get("Sid") == statement_id:
                ok(f"{function_name}: S3 invoke permission already exists ({statement_id})")
                return True
    except ClientError as e:
        if e.response["Error"]["Code"] != "ResourceNotFoundException":
            warn(f"{function_name}: Could not read policy — {e.response['Error']['Code']}")

    # Add the permission
    try:
        lam.add_permission(
            FunctionName=function_name,
            StatementId=statement_id,
            Action="lambda:InvokeFunction",
            Principal="s3.amazonaws.com",
            SourceArn=source_arn,
            SourceAccount=account_id,
        )
        ok(f"{function_name}: S3 invoke permission added ({statement_id})")
        return True
    except ClientError as e:
        code = e.response["Error"]["Code"]
        if code == "ResourceConflictException":
            ok(f"{function_name}: S3 invoke permission already exists (conflict — already set)")
            return True
        fail(f"{function_name}: Failed to add S3 invoke permission — {code}")
        print(f"    {e.response['Error']['Message']}")
        return False


def apply_lambda_permissions():
    section("Step 2: Ensure Lambda Resource-Based Permissions for S3")

    passed = 0
    failed = 0

    # L2b — new trigger (replacing L1 for audio/)
    if ensure_s3_invoke_permission(L2B_FUNCTION, "s3-audio-invoke"):
        passed += 1
    else:
        failed += 1

    # L6 — new direct S3 trigger (replacing unfiltered EventBridge rule)
    if ensure_s3_invoke_permission(L6_FUNCTION, "s3-transcriptions-invoke"):
        passed += 1
    else:
        failed += 1

    return failed == 0


# ── Step 3: Fix EventBridge Rules Targeting L6 ────────────────────────────────
def find_eventbridge_rules_for_l6():
    """List all EventBridge rules that have L6 as a target."""
    account_id = get_account_id()
    l6_arn = f"arn:aws:lambda:{REGION}:{account_id}:function:{L6_FUNCTION}"

    matched = []
    try:
        paginator = events.get_paginator("list_rules")
        for page in paginator.paginate():
            for rule in page.get("Rules", []):
                rule_name = rule["Name"]
                try:
                    targets = events.list_targets_by_rule(Rule=rule_name)
                    for target in targets.get("Targets", []):
                        if target.get("Arn") == l6_arn:
                            matched.append(rule)
                            break
                except ClientError:
                    pass
    except ClientError as e:
        warn(f"Could not list EventBridge rules: {e.response['Error']['Code']}")

    return matched


CORRECT_PREFIX = "transcriptions/"
CORRECT_SUFFIX = ".json"


def analyze_rule(rule):
    """
    Analyze an EventBridge rule's key filter and return a status dict:
      is_s3        — rule sources from aws.s3
      has_prefix   — has transcriptions/ prefix in an effective AND condition
      has_suffix   — has .json suffix condition
      is_and       — prefix+suffix are combined with $and (correct form)
      needs_fix    — True if rule will fire for S3 writes outside transcriptions/
      issue        — human-readable description of the problem
      fixed_key    — the corrected key filter to apply (only present if needs_fix)
    """
    result = {
        "is_s3": False, "has_prefix": False, "has_suffix": False,
        "is_and": False, "needs_fix": False, "issue": "",
    }

    try:
        pattern = json.loads(rule.get("EventPattern", "{}"))
    except (json.JSONDecodeError, TypeError):
        result["issue"] = "unparseable EventPattern"
        return result

    source = pattern.get("source", [])
    if isinstance(source, str):
        source = [source]
    if "aws.s3" not in source:
        return result  # not an S3 rule — not our concern

    result["is_s3"] = True
    key_filter = pattern.get("detail", {}).get("object", {}).get("key", [])

    # ── Check for $and operator (correct combined form) ───────────────────────
    for entry in key_filter:
        if isinstance(entry, dict) and "$and" in entry:
            result["is_and"] = True
            and_conds = entry["$and"]
            result["has_prefix"] = any(
                isinstance(c, dict) and c.get("prefix", "").startswith(CORRECT_PREFIX)
                for c in and_conds
            )
            result["has_suffix"] = any(isinstance(c, dict) and "suffix" in c for c in and_conds)
            if not result["has_prefix"]:
                result["needs_fix"] = True
                result["issue"] = "$and present but missing transcriptions/ prefix"
                result["fixed_key"] = [{"$and": [{"prefix": CORRECT_PREFIX}, {"suffix": CORRECT_SUFFIX}]}]
            return result

    # ── Plain OR list ─────────────────────────────────────────────────────────
    has_prefix = any(
        isinstance(e, dict) and e.get("prefix", "").startswith(CORRECT_PREFIX)
        for e in key_filter
    )
    has_suffix = any(isinstance(e, dict) and "suffix" in e for e in key_filter)

    result["has_prefix"] = has_prefix
    result["has_suffix"] = has_suffix

    if not key_filter:
        result["needs_fix"] = True
        result["issue"] = "no key filter — fires for ALL S3 writes"
        result["fixed_key"] = [{"prefix": CORRECT_PREFIX}]
    elif has_prefix and has_suffix:
        # OR condition: fires for transcriptions/* OR *.json — catches metadata/*.json, etc.
        # EventBridge does not support $and within a single field value array,
        # so fix by using prefix-only. L6 checks the suffix internally.
        result["needs_fix"] = True
        result["issue"] = (
            "prefix+suffix are OR conditions — fires for any .json write "
            "(including metadata/, transcriptions_regional/)"
        )
        result["fixed_key"] = [{"prefix": CORRECT_PREFIX}]
    elif has_suffix and not has_prefix:
        result["needs_fix"] = True
        result["issue"] = "suffix-only filter — fires for all .json writes"
        result["fixed_key"] = [{"prefix": CORRECT_PREFIX}]
    elif not has_prefix:
        result["needs_fix"] = True
        result["issue"] = "missing transcriptions/ prefix filter"
        result["fixed_key"] = [{"prefix": CORRECT_PREFIX}]
    # else: has_prefix only (no suffix to create OR) — correct

    return result


def clean_eventbridge_rules():
    section("Step 3: Fix EventBridge Rules Targeting L6")

    info(f"Searching for EventBridge rules targeting {L6_FUNCTION}...")
    rules = find_eventbridge_rules_for_l6()

    if not rules:
        ok("No EventBridge rules found targeting L6 — nothing to fix")
        return True

    info(f"Found {len(rules)} EventBridge rule(s) targeting L6:\n")
    analyses = []
    for rule in rules:
        a = analyze_rule(rule)
        analyses.append((rule, a))

        flag = f"  *** NEEDS FIX: {a['issue']} ***" if a["needs_fix"] else "  (OK)"
        key_filter = json.loads(rule.get("EventPattern", "{}")).get("detail", {}).get("object", {}).get("key", [])
        print(f"    Rule:      {rule['Name']}  (state: {rule.get('State', 'UNKNOWN')}){flag}")
        print(f"    Key filter: {json.dumps(key_filter)}")
        if a["needs_fix"]:
            print(f"    Fix:       key → {json.dumps(a['fixed_key'])}")
        print()

    rules_to_fix = [(r, a) for r, a in analyses if a["needs_fix"]]

    if not rules_to_fix:
        ok("All EventBridge rules targeting L6 already have correct key filters")
        return True

    print(f"  {len(rules_to_fix)} rule(s) will be updated.\n")
    try:
        confirm = input("  Update these rules? [y/N]: ").strip().lower()
    except (KeyboardInterrupt, EOFError):
        print()
        warn("Skipped — EventBridge rules unchanged. L6 will still receive wasted invocations.")
        return False

    if confirm not in ("y", "yes"):
        warn("Skipped — EventBridge rules unchanged.")
        return False

    passed = 0
    failed = 0

    for rule, a in rules_to_fix:
        rule_name = rule["Name"]
        try:
            pattern = json.loads(rule.get("EventPattern", "{}"))
            pattern.setdefault("detail", {}).setdefault("object", {})["key"] = a["fixed_key"]

            events.put_rule(
                Name=rule_name,
                EventPattern=json.dumps(pattern),
                State=rule.get("State", "ENABLED"),
            )
            ok(f"Updated '{rule_name}' — key filter: {json.dumps(a['fixed_key'])}")
            passed += 1
        except ClientError as e:
            fail(f"Failed to update rule {rule_name}: {e.response['Error']['Code']}")
            print(f"    {e.response['Error']['Message']}")
            failed += 1

    return failed == 0


# ── Main ───────────────────────────────────────────────────────────────────────
def main():
    print("=" * 60)
    print("  Update Trigger Configuration — Fraud Analytics Pipeline")
    print("=" * 60)
    print(f"  Bucket: {S3_BUCKET}")
    print(f"  Region: {REGION}")

    results = {
        "s3_notifications":   apply_s3_notifications(),
        "lambda_permissions": apply_lambda_permissions(),
        "eventbridge_cleanup": clean_eventbridge_rules(),
    }

    section("Summary")
    all_ok = True
    for step, passed in results.items():
        icon = CHECK if passed else CROSS
        status = "OK" if passed else "FAILED / SKIPPED"
        print(f"  {icon} {step.replace('_', ' ').title()}: {status}")
        if not passed:
            all_ok = False

    print()
    if all_ok:
        print("  All trigger configuration updates applied successfully.")
    else:
        print("  Some steps failed or were skipped — review output above.")
    print()

    if not all_ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
