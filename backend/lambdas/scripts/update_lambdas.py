"""
Update Lambda functions with latest code.
Run from cmd:  python update_lambdas.py

For L2b (gemini-transcription-fraud-analysis):
  Reads TRANSCRIPTION_MODEL from deploy.py CONFIG.
  If "sarvam", pip-installs sarvamai into the zip so the SDK is available
  at runtime — same bundling logic as deploy_l2b.py.
  All other Lambdas are zipped as usual (lambda_function.py only).
"""

import os
import sys
import tempfile
import zipfile
import subprocess

# Fix Windows console encoding
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from deploy import CONFIG

REGION = CONFIG["REGION"]

# L2b needs sarvamai bundled when TRANSCRIPTION_MODEL=sarvam
TRANSCRIPTION_MODEL = CONFIG.get("TRANSCRIPTION_MODEL", "gemini").lower()

LAMBDAS = [
    ("L1",  "start-transcription-fraud-analysis",     "start-transcription-fraud-analysis"),
    ("L2",  "enhance-and-save-fraud-analysis",         "enhance-and-save-fraud-analysis"),
    ("L2b", "gemini-transcription-fraud-analysis",     "gemini-transcription-fraud-analysis"),
    ("L3",  "receive-and-upload-fraud-analysis",       "receive-and-upload-fraud-analysis"),
    ("L4",  "get-results-fraud-analysis",              "get-results-fraud-analysis"),
    ("L5",  "call-analysis-fraud-analysis",            "call-analysis-fraud-analysis"),
    ("L6",  "compliance-check-fraud-analysis",         "compliance-check-fraud-analysis"),
    ("L7",  "regional-analysis-fraud-analysis",        "regional-analysis-fraud-analysis"),
    ("L8",  "generate-presigned-url-fraud-analysis",   "generate-presigned-url-fraud-analysis"),
    ("L9",  "get-full-fraud-analysis",                 "get-full-fraud-analysis"),
    ("L10", "get-list-fraud-analysis",                 "get-list-fraud-analysis"),
]

LAMBDA_MAP = {label: (fn, folder) for label, fn, folder in LAMBDAS}

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAMBDAS_DIR  = os.path.join(PROJECT_ROOT, "lambdas")

# Labels whose Lambda needs the sarvamai SDK bundled (only when using Sarvam mode)
SARVAM_LABELS = {"L2b"}


def zip_lambda(folder_name, bundle_sarvamai=False):
    folder   = os.path.join(LAMBDAS_DIR, folder_name)
    source   = os.path.join(folder, "lambda_function.py")
    zip_path = os.path.join(folder, "function.zip")

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(source, "lambda_function.py")

        if bundle_sarvamai:
            print("    Bundling sarvamai SDK (linux/x86_64 wheels)...")
            with tempfile.TemporaryDirectory() as tmp:
                subprocess.run(
                    [
                        sys.executable, "-m", "pip", "install", "sarvamai",
                        "--platform",       "manylinux2014_x86_64",
                        "--python-version", "311",
                        "--implementation", "cp",
                        "--only-binary",    ":all:",
                        "-t", tmp, "-q",
                    ],
                    check=True,
                )
                for root, _dirs, files in os.walk(tmp):
                    for fname in files:
                        full = os.path.join(root, fname)
                        rel  = os.path.relpath(full, tmp)
                        zf.write(full, rel)
            print("    sarvamai bundled")

    size_kb = os.path.getsize(zip_path) / 1024
    print(f"    Zipped {folder_name}/lambda_function.py ({size_kb:.1f} KB)")
    return zip_path


def run(cmd):
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    result = subprocess.run(cmd, shell=True, capture_output=True, env=env)
    stdout = result.stdout.decode("utf-8", errors="replace").strip()
    stderr = result.stderr.decode("utf-8", errors="replace").strip()
    return result.returncode, stdout, stderr


def update_lambda_code(label):
    if label not in LAMBDA_MAP:
        print(f"  Unknown label: {label}")
        return False

    function_name, folder_name = LAMBDA_MAP[label]
    print(f"\n  [{label}] {function_name}")

    # L2b needs sarvamai in the zip when Sarvam mode is active
    needs_sarvamai = label in SARVAM_LABELS and TRANSCRIPTION_MODEL == "sarvam"
    if needs_sarvamai:
        print(f"    TRANSCRIPTION_MODEL=sarvam — sarvamai will be bundled")

    zip_path = zip_lambda(folder_name, bundle_sarvamai=needs_sarvamai)

    code, _, stderr = run(
        'aws lambda update-function-code '
        f'--function-name {function_name} '
        f'--zip-file fileb://"{zip_path}" '
        f'--region {REGION}'
    )

    if code != 0:
        print(f"    FAILED: {stderr[:200]}")
        return False

    print("    Code updated.")
    return True


def main():
    print("=" * 55)
    print("  Lambda Code Update")
    print("=" * 55)
    print(f"  Transcription model: {TRANSCRIPTION_MODEL.upper()}")
    if TRANSCRIPTION_MODEL == "sarvam":
        print("  L2b will include sarvamai SDK in zip (~30s extra)")
    print()
    print("  Which lambdas to update?")
    print("    a        — all (L1–L10 + L2b)")
    print("    L2,L5,L7 — specific (comma-separated labels)")
    print()
    choice = input("  Select: ").strip()

    if choice.upper() == "A":
        targets = [label for label, _, _ in LAMBDAS]
    else:
        targets = [x.strip() for x in choice.split(",") if x.strip()]

    if not targets:
        print("  Nothing selected. Exiting.")
        return

    passed = 0
    failed = 0

    for label in targets:
        ok = update_lambda_code(label)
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
