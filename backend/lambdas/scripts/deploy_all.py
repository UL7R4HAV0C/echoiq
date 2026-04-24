"""Create or update all 9 EchoIQ Lambdas with EchoIQ_ prefix, env vars, IAM role.

Reads from backend/.env: LAMBDA_ROLE_ARN, AWS_ACCOUNT_ID, GEMINI_API_KEY, GEMINI_MODEL_PRO,
GEMINI_MODEL_FLASH, GEMINI_MODEL_FLASH_LITE, BEDROCK_EMOTION_PROMPT_ARN, BEDROCK_EMOTION_PROMPT_VERSION,
BEDROCK_MODEL_ID.

Run from repo root (PowerShell):
  python backend/lambdas/scripts/deploy_all.py
"""
import io
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import boto3

REGION = "ap-south-1"
BUCKET = "echoiq-demo-bucket"


def _load_env():
    """Load backend/.env into os.environ if present."""
    env_file = Path(__file__).resolve().parent.parent.parent / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()

ROLE_ARN = os.environ["LAMBDA_ROLE_ARN"]
ACCOUNT = os.environ["AWS_ACCOUNT_ID"]

lmbd = boto3.client("lambda", region_name=REGION)

LAMBDAS_DIR = Path(__file__).resolve().parent.parent / "lambdas"

COMMON_ENV = {
    "REGION": REGION,  # AWS_REGION is auto-provided by Lambda; REGION is for API Lambdas that read it explicitly
    "S3_BUCKET": BUCKET,
    "MAX_RETRIES": "3",
}


def zip_dir(path: Path) -> bytes:
    req = path / "requirements.txt"
    with tempfile.TemporaryDirectory() as build_s:
        build = Path(build_s)
        if req.exists():
            subprocess.check_call([
                sys.executable, "-m", "pip", "install",
                "--platform", "manylinux2014_x86_64",
                "--target", str(build),
                "--implementation", "cp",
                "--python-version", "3.11",
                "--only-binary=:all:",
                "--upgrade",
                "-r", str(req),
            ])
        for f in path.rglob("*"):
            if not f.is_file() or "__pycache__" in str(f) or f.name == "requirements.txt":
                continue
            dst = build / f.relative_to(path)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(f, dst)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in build.rglob("*"):
                if f.is_file():
                    zf.write(f, f.relative_to(build))
        return buf.getvalue()


CONFIGS = [
    {
        "name": "EchoIQ_receive_and_upload",
        "dir": "receive-and-upload-fraud-analysis",
        "type": "zip",
        "env": {
            "S3_INPUT_PREFIX": "audio/",
            "METADATA_PREFIX": "metadata/",
            "TRANSCRIPTIONS_PREFIX": "transcriptions/",
            "TEXT_ANALYSIS_LAMBDA": "EchoIQ_text_analysis",
        },
        "timeout": 60,
    },
    {
        "name": "EchoIQ_presigned_url",
        "dir": "generate-presigned-url-fraud-analysis",
        "type": "zip",
        "env": {"S3_INPUT_PREFIX": "audio/", "URL_EXPIRY": "900"},
        "timeout": 30,
    },
    {
        "name": "EchoIQ_gemini_transcription",
        "dir": "gemini-transcription-fraud-analysis",
        "type": "zip",
        "env": {
            "S3_INPUT_PREFIX": "audio/",
            "OUTPUT_PREFIX": "transcriptions/",
            "GEMINI_API_KEY": os.environ["GEMINI_API_KEY"],
            "GEMINI_MODEL_PRO": os.environ["GEMINI_MODEL_PRO"],
            "GEMINI_MODEL_FLASH": os.environ["GEMINI_MODEL_FLASH"],
            "GEMINI_MODEL_FLASH_LITE": os.environ["GEMINI_MODEL_FLASH_LITE"],
            "GEMINI_MODEL_FLASH_STABLE": os.environ["GEMINI_MODEL_FLASH_STABLE"],
            "OPENAI_API_KEY": os.environ["OPENAI_API_KEY"],
            "OPENAI_MODEL_AUDIO": os.environ["OPENAI_MODEL_AUDIO"],
            "OPENAI_MODEL_TEXT": os.environ["OPENAI_MODEL_TEXT"],
            "OPENAI_MODEL_AUDIO_STABLE": os.environ["OPENAI_MODEL_AUDIO_STABLE"],
            "OPENAI_MODEL_TEXT_STABLE": os.environ["OPENAI_MODEL_TEXT_STABLE"],
        },
        "timeout": 900,
        "memory": 1024,
    },
    {
        "name": "EchoIQ_voice_features",
        "dir": "voice-features",
        "type": "container",
        "image_uri": f"{ACCOUNT}.dkr.ecr.{REGION}.amazonaws.com/echoiq-voice-features:latest",
        "env": {
            "AUDIO_PREFIX": "audio/",
            "TRX_PREFIX": "transcriptions/",
            "OUTPUT_PREFIX": "voice_features/",
            "CLEANED_AUDIO_PREFIX": "audio_cleaned/",
            "TARGET_SR": "16000",
        },
        "timeout": 900,
        "memory": 3008,
    },
    {
        "name": "EchoIQ_dialect_demographics",
        "dir": "dialect-demographics",
        "type": "zip",
        "env": {
            "AUDIO_PREFIX": "audio/",
            "TRX_PREFIX": "transcriptions/",
            "OUTPUT_PREFIX": "dialect_demographics/",
            "GEMINI_API_KEY": os.environ["GEMINI_API_KEY"],
            "GEMINI_MODEL_PRO": os.environ["GEMINI_MODEL_PRO"],
            "GEMINI_MODEL_FLASH": os.environ["GEMINI_MODEL_FLASH"],
            "GEMINI_MODEL_PRO_STABLE": os.environ["GEMINI_MODEL_PRO_STABLE"],
            "GEMINI_MODEL_FLASH_STABLE": os.environ["GEMINI_MODEL_FLASH_STABLE"],
            "OPENAI_API_KEY": os.environ["OPENAI_API_KEY"],
            "OPENAI_MODEL_AUDIO": os.environ["OPENAI_MODEL_AUDIO"],
            "OPENAI_MODEL_TEXT": os.environ["OPENAI_MODEL_TEXT"],
            "OPENAI_MODEL_AUDIO_STABLE": os.environ["OPENAI_MODEL_AUDIO_STABLE"],
            "OPENAI_MODEL_TEXT_STABLE": os.environ["OPENAI_MODEL_TEXT_STABLE"],
        },
        "timeout": 900,
        "memory": 1024,
    },
    {
        "name": "EchoIQ_call_analysis",
        "dir": "call-analysis-fraud-analysis",
        "type": "zip",
        "env": {
            "INPUT_PREFIX": "voice_features/",
            "TRX_PREFIX": "transcriptions/",
            "DIALECT_PREFIX": "dialect_demographics/",
            "OUTPUT_PREFIX": "call_analysis/",
            "PROMPT_ARN": os.environ["BEDROCK_EMOTION_PROMPT_ARN"],
            "PROMPT_VERSION": os.environ["BEDROCK_EMOTION_PROMPT_VERSION"],
            "BEDROCK_MODEL_ID": os.environ["BEDROCK_MODEL_ID"],
        },
        "timeout": 900,
        "memory": 1024,
    },
    {
        "name": "EchoIQ_get_results",
        "dir": "get-results-fraud-analysis",
        "type": "zip",
        "env": {"TRANSCRIPTIONS_PREFIX": "transcriptions/", "ANALYSIS_PREFIX": "call_analysis/",
                "AUDIO_PREFIX": "audio/", "CLEANED_AUDIO_PREFIX": "audio_cleaned/"},
        "timeout": 30,
    },
    {
        "name": "EchoIQ_get_full",
        "dir": "get-full-fraud-analysis",
        "type": "zip",
        "env": {"TRANSCRIPTIONS_PREFIX": "transcriptions/", "ANALYSIS_PREFIX": "call_analysis/",
                "AUDIO_PREFIX": "audio/", "CLEANED_AUDIO_PREFIX": "audio_cleaned/",
                "METADATA_PREFIX": "metadata/"},
        "timeout": 30,
    },
    {
        "name": "EchoIQ_get_list",
        "dir": "get-list-fraud-analysis",
        "type": "zip",
        "env": {"TRANSCRIPTIONS_PREFIX": "transcriptions/", "ANALYSIS_PREFIX": "call_analysis/",
                "METADATA_PREFIX": "metadata/"},
        "timeout": 60,
        "memory": 512,
    },
    {
        "name": "EchoIQ_text_analysis",
        "dir": "text-analysis",
        "type": "zip",
        "env": {
            "TRX_PREFIX": "transcriptions/",
            "OUTPUT_PREFIX": "call_analysis/",
            "PROMPT_ARN": os.environ["BEDROCK_EMOTION_PROMPT_ARN"],
            "PROMPT_VERSION": os.environ["BEDROCK_EMOTION_PROMPT_VERSION"],
            "BEDROCK_MODEL_ID": os.environ["BEDROCK_MODEL_ID"],
        },
        "timeout": 900,
        "memory": 1024,
    },
]


def deploy_one(cfg):
    env = {**COMMON_ENV, **cfg["env"]}
    timeout = cfg.get("timeout", 60)
    memory = cfg.get("memory", 512)

    try:
        lmbd.get_function(FunctionName=cfg["name"])
        # UPDATE path — explicitly does NOT touch the IAM role. Role is assigned once at
        # creation time and managed solely by setup_ecr_and_iam.py. Re-running this script
        # never rebinds or alters role attachment → no IAM drift across deploys.
        if cfg["type"] == "container":
            lmbd.update_function_code(FunctionName=cfg["name"], ImageUri=cfg["image_uri"])
        else:
            lmbd.update_function_code(
                FunctionName=cfg["name"],
                ZipFile=zip_dir(LAMBDAS_DIR / cfg["dir"]),
            )
        lmbd.get_waiter("function_updated").wait(FunctionName=cfg["name"])
        lmbd.update_function_configuration(
            FunctionName=cfg["name"],
            Environment={"Variables": env},
            Timeout=timeout,
            MemorySize=memory,
        )
        print(f"UPDATED {cfg['name']}")
    except lmbd.exceptions.ResourceNotFoundException:
        common = dict(
            FunctionName=cfg["name"],
            Role=ROLE_ARN,
            Timeout=timeout,
            MemorySize=memory,
            Environment={"Variables": env},
        )
        if cfg["type"] == "container":
            lmbd.create_function(**common, PackageType="Image",
                                 Code={"ImageUri": cfg["image_uri"]})
        else:
            lmbd.create_function(
                **common,
                Runtime="python3.11",
                Handler="lambda_function.lambda_handler",
                Code={"ZipFile": zip_dir(LAMBDAS_DIR / cfg["dir"])},
            )
        print(f"CREATED {cfg['name']}")


if __name__ == "__main__":
    import sys

    targets = [a.lower() for a in sys.argv[1:]]
    if targets:
        selected = [
            c for c in CONFIGS
            if any(t in c["name"].lower() or t in c["dir"].lower() for t in targets)
        ]
        if not selected:
            names = "\n  ".join(c["name"] for c in CONFIGS)
            print(f"No Lambdas matched {targets}. Known:\n  {names}")
            sys.exit(1)
        print(f"Deploying {len(selected)} of {len(CONFIGS)} Lambdas: "
              f"{', '.join(c['name'] for c in selected)}")
    else:
        selected = CONFIGS
        print(f"Deploying all {len(CONFIGS)} Lambdas.")

    for c in selected:
        deploy_one(c)
    print("\nDone.")
