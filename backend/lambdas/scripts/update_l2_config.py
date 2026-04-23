"""
Update Lambda 2 (enhance-and-save) environment variables and memory.
Run after adding GEMINI_API_KEY to deploy.py CONFIG.

Run from cmd:  python update_l2_config.py
"""

import sys
import os
import json
import subprocess

# Fix Windows console encoding
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

# ── Import CONFIG from deploy.py ──────────────────────────
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from deploy import CONFIG

REGION          = CONFIG["REGION"]
ACCOUNT         = CONFIG["ACCOUNT_ID"]
BUCKET          = CONFIG["S3_BUCKET"]
FUNCTION_NAME   = "enhance-and-save-fraud-analysis"
ENHANCE_ARN     = f"arn:aws:bedrock:{REGION}:{ACCOUNT}:prompt/{CONFIG['ENHANCE_PROMPT_ID']}"


def run(cmd, description):
    print(f"\n  {description}...")
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    result = subprocess.run(cmd, shell=True, capture_output=True, env=env)
    stdout = result.stdout.decode("utf-8", errors="replace").strip()
    stderr = result.stderr.decode("utf-8", errors="replace").strip()
    if result.returncode != 0:
        print(f"  FAILED: {stderr[:300]}")
        return False
    print("  Done.")
    return True


def main():
    print("=" * 55)
    print("  Update L2 Config — enhance-and-save")
    print("=" * 55)
    print(f"  Region:        {REGION}")
    print(f"  Function:      {FUNCTION_NAME}")
    print("  Memory:        512 MB")
    print("  Timeout:       300s")
    print(f"  Gemini Model:  {CONFIG['GEMINI_MODEL']}")
    gemini_key = CONFIG["GEMINI_API_KEY"]
    print(f"  Gemini Key:    {gemini_key[:8]}{'*' * (len(gemini_key) - 8) if len(gemini_key) > 8 else ''}")
    print()

    if not gemini_key:
        print("  ERROR: GEMINI_API_KEY is empty in deploy.py CONFIG. Add it first.")
        sys.exit(1)

    env_vars = {
        "S3_BUCKET": BUCKET,
        "OUTPUT_PREFIX": CONFIG["TRANSCRIPTIONS_PREFIX"],
        "REGIONAL_OUTPUT_PREFIX": CONFIG["TRANSCRIPTIONS_REGIONAL_PREFIX"],
        "REGIONAL_LANGUAGE_CODES": CONFIG["REGIONAL_LANGUAGE_CODES"],
        "ENHANCE_PROMPT_ARN": ENHANCE_ARN,
        "ENHANCE_PROMPT_VERSION": "DRAFT",
        "MAX_RETRIES": str(CONFIG["MAX_RETRIES"]),
        "GEMINI_API_KEY": gemini_key,
        "GEMINI_MODEL": CONFIG["GEMINI_MODEL"],
    }

    # Write to temp JSON file — avoids CLI parsing issues with commas in values
    temp_env = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_temp_l2_env.json")
    with open(temp_env, "w", encoding="utf-8") as f:
        json.dump({"Variables": env_vars}, f)

    ok = run(
        'aws lambda update-function-configuration '
        f'--function-name {FUNCTION_NAME} '
        f'--environment file://"{temp_env}" '
        '--memory-size 512 '
        '--timeout 300 '
        f'--region {REGION}',
        "Updating L2 env vars and memory"
    )

    if os.path.exists(temp_env):
        os.remove(temp_env)

    print()
    if ok:
        print("  L2 config updated successfully.")
    else:
        print("  L2 config update failed.")
        sys.exit(1)


if __name__ == "__main__":
    main()
