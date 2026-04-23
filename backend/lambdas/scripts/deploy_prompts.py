"""
Bedrock Prompt Deployment — Fraud Analysis
===========================================
Creates enhance-transcript and fraud-analysis prompts in Bedrock Prompt Management.
Run from cmd: python deploy_prompts.py
"""

import subprocess
import json
import os
import sys

# Fix Windows console encoding — prevents UnicodeEncodeError for non-ASCII chars
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

REGION = "ap-south-1"
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR   = os.path.join(PROJECT_ROOT, "config")
PROMPTS_DIR  = os.path.join(CONFIG_DIR, "prompts")
DOCS_DIR     = os.path.join(PROJECT_ROOT, "docs")

# Hardcoded Bedrock prompt IDs
PROMPTS = [
    ("1", "fraud-compliance",    "I5KDHUTF94",  "compliance-prompt.json"),
    ("2", "fraud-analysis",      "K783CCACNI",  "fraud-analysis-prompt.json"),
    ("3", "enhance-transcript",  "OVCBH9J98F",  "enhance-transcript-prompt.json"),
]


def run(cmd, description):
    print(f"\n  {description}...")
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    result = subprocess.run(cmd, shell=True, capture_output=True, env=env)
    stdout = result.stdout.decode("utf-8", errors="replace").strip() if result.stdout else ""
    stderr = result.stderr.decode("utf-8", errors="replace").strip() if result.stderr else ""
    if result.returncode != 0:
        print(f"  FAILED: {stderr[:300]}")
        return None
    print("  Done.")
    return stdout


def run_json(cmd, description):
    output = run(cmd, description)
    if output:
        try:
            return json.loads(output)
        except json.JSONDecodeError:
            print("  Could not parse response.")
    return None


def deploy_prompt(config_file):
    """Deploy a single Bedrock prompt from config file."""
    file_path = os.path.join(PROMPTS_DIR, config_file)
    with open(file_path, "r", encoding="utf-8") as f:
        config = json.load(f)

    name = config["name"]
    description = config["description"]
    default_variant = config["defaultVariant"]
    variants = config["variants"]

    # Write variants to a temp file (avoids shell escaping issues)
    temp_file = os.path.join(CONFIG_DIR, f"_temp_{config_file}")
    with open(temp_file, "w", encoding="utf-8") as f:
        json.dump(variants, f, ensure_ascii=True)

    output = run_json(
        'aws bedrock-agent create-prompt '
        f'--name "{name}" '
        f'--description "{description}" '
        f'--default-variant "{default_variant}" '
        f'--variants file://"{temp_file}" '
        f'--region {REGION}',
        f"Creating prompt: {name}"
    )

    # Cleanup temp file
    if os.path.exists(temp_file):
        os.remove(temp_file)

    if output:
        prompt_id = output.get("id", "")
        prompt_arn = output.get("arn", "")
        prompt_name = output.get("name", "")
        return {"id": prompt_id, "arn": prompt_arn, "name": prompt_name}

    return None


def deploy_markdown_prompt(name, description, variables, prompt_file):
    """Deploy a Bedrock prompt from a markdown template file."""
    with open(prompt_file, "r", encoding="utf-8") as f:
        prompt_text = f.read()

    variants = [
        {
            "name": "default",
            "modelId": "global.anthropic.claude-sonnet-4-5-20250929-v1:0",
            "templateType": "TEXT",
            "inferenceConfiguration": {
                "text": {
                    "temperature": 0,
                    "maxTokens": 16384
                }
            },
            "templateConfiguration": {
                "text": {
                    "inputVariables": [{"name": var_name} for var_name in variables],
                    "text": prompt_text
                }
            }
        }
    ]

    temp_file = os.path.join(CONFIG_DIR, f"_temp_{name}.json")
    with open(temp_file, "w", encoding="utf-8") as f:
        json.dump(variants, f, ensure_ascii=True)

    output = run_json(
        'aws bedrock-agent create-prompt '
        f'--name "{name}" '
        f'--description "{description}" '
        '--default-variant "default" '
        f'--variants file://"{temp_file}" '
        f'--region {REGION}',
        f"Creating prompt: {name}"
    )

    if os.path.exists(temp_file):
        os.remove(temp_file)

    if output:
        return {
            "id": output.get("id", ""),
            "arn": output.get("arn", ""),
            "name": output.get("name", "")
        }

    return None


def update_prompt(prompt_id, config_file):
    """Update an existing Bedrock prompt DRAFT from config file."""
    file_path = os.path.join(PROMPTS_DIR, config_file)
    with open(file_path, "r", encoding="utf-8") as f:
        config = json.load(f)

    name = config["name"]
    description = config["description"]
    default_variant = config["defaultVariant"]
    variants = config["variants"]

    temp_file = os.path.join(CONFIG_DIR, f"_temp_{config_file}")
    with open(temp_file, "w", encoding="utf-8") as f:
        json.dump(variants, f, ensure_ascii=True)

    output = run_json(
        'aws bedrock-agent update-prompt '
        f'--prompt-identifier "{prompt_id}" '
        f'--name "{name}" '
        f'--description "{description}" '
        f'--default-variant "{default_variant}" '
        f'--variants file://"{temp_file}" '
        f'--region {REGION}',
        f"Updating prompt: {name} ({prompt_id})"
    )

    if os.path.exists(temp_file):
        os.remove(temp_file)

    if output:
        return {
            "id": output.get("id", prompt_id),
            "arn": output.get("arn", ""),
            "name": output.get("name", name)
        }

    return None


def main():
    print("\n" + "=" * 55)
    print("  Bedrock Prompt Deployment — Fraud Analysis")
    print("=" * 55)
    print(f"  Region: {REGION}")
    print()
    print("  Options:")
    print("    c  — Create new prompts (first-time deployment)")
    print("    u  — Update existing prompts (already deployed)")
    print()
    choice = input("  Select [c/u]: ").strip().lower()

    if choice not in ("c", "u"):
        print("  Invalid option. Exiting.")
        return

    results = {}

    if choice == "u":
        print()
        print("  Which prompts to update?")
        for num, name, pid, _ in PROMPTS:
            print(f"    {num}  — {name} ({pid})")
        print("    all — all three")
        print()
        sel = input("  Select: ").strip().lower()

        if sel == "all":
            targets = PROMPTS
        else:
            chosen = {x.strip() for x in sel.split(",")}
            targets = [p for p in PROMPTS if p[0] in chosen]

        if not targets:
            print("  Nothing selected. Exiting.")
            return

        print()
        for _, name, pid, config_file in targets:
            r = update_prompt(pid, config_file)
            if r:
                results[name] = r

    else:
        # Create new prompts
        for _, name, _, config_file in PROMPTS:
            r = deploy_prompt(config_file)
            if r:
                results[name] = r

    # Summary
    print("\n" + "=" * 55)
    print("  RESULTS")
    print("=" * 55)
    for _, name, _, _ in PROMPTS:
        r = results.get(name)
        if r:
            print(f"\n  {name}:")
            print(f"    ID:  {r['id']}")
            print(f"    ARN: {r['arn']}")
    print()


if __name__ == "__main__":
    main()
