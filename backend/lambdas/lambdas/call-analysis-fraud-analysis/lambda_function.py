"""EchoIQ_call_analysis — Claude Opus 4.7 emotion analysis + LR fusion + agent guidance.

Triggered by S3 ObjectCreated on voice_features/. Reads matching keys from:
  transcriptions/
  voice_features/
  dialect_demographics/

If any input is missing, returns success early — Lambda will re-fire when it arrives.
"""
from __future__ import annotations

import json
import os
import urllib.parse
from typing import Any

import boto3
from botocore.config import Config

from fusion_predict import fuse_turn, EMOTIONS_10

AWS_REGION     = os.environ["AWS_REGION"]
S3_BUCKET      = os.environ["S3_BUCKET"]
INPUT_PREFIX   = os.environ["INPUT_PREFIX"]          # e.g. voice_features/
TRX_PREFIX     = os.environ["TRX_PREFIX"]            # transcriptions/
DIALECT_PREFIX = os.environ["DIALECT_PREFIX"]        # dialect_demographics/
OUTPUT_PREFIX  = os.environ["OUTPUT_PREFIX"]         # call_analysis/
PROMPT_ARN     = os.environ["PROMPT_ARN"]
PROMPT_VERSION = os.environ["PROMPT_VERSION"]
BEDROCK_MODEL  = os.environ["BEDROCK_MODEL_ID"]
MAX_RETRIES    = int(os.environ.get("MAX_RETRIES", "3"))

s3 = boto3.client("s3", region_name=AWS_REGION)
bedrock_agent = boto3.client("bedrock-agent", region_name=AWS_REGION)
bedrock_runtime = boto3.client(
    "bedrock-runtime",
    region_name=AWS_REGION,
    config=Config(read_timeout=120, connect_timeout=10),
)


AGENT_GUIDANCE_RULES = {
    "Distress":    "Shift to empathy mode. Acknowledge hardship before any offer.",
    "Hostility":   "Stay calm. If escalation continues, flag supervisor.",
    "Frustration": "Ease pressure. Offer a pause before next question.",
    "Avoidance":   "Change approach — stop asking, start listening.",
    "Shame":       "Reduce formality. Reassure this is manageable.",
    "Cooperation": "Push gently toward commitment. Close now.",
    "Confusion":   "Simplify immediately. One question at a time.",
    "Relief":      "Close now. Reconfirm the commitment and end warmly.",
    "Resignation": "Last-chance re-engagement. Offer a concrete path.",
    "Deception":   "Flag for supervisor review. Do not confront directly.",
}


def lambda_handler(event, context):
    for record in event.get("Records", []):
        key = urllib.parse.unquote_plus(record["s3"]["object"]["key"])
        if not key.startswith(INPUT_PREFIX) or not key.endswith(".json"):
            continue
        try:
            process_file(key)
        except Exception as e:
            print(f"ERROR key={key} error={e}")
            raise
    return {"statusCode": 200}


def _base_name(key: str) -> str:
    return key.split("/")[-1].rsplit(".", 1)[0]


def _try_get_json(prefix: str, base: str) -> dict | None:
    try:
        body = s3.get_object(Bucket=S3_BUCKET, Key=f"{prefix}{base}.json")["Body"].read()
        return json.loads(body)
    except s3.exceptions.NoSuchKey:
        return None


def process_file(key: str) -> None:
    base = _base_name(key)
    output_key = f"{OUTPUT_PREFIX}{base}.json"

    # Idempotency
    try:
        s3.head_object(Bucket=S3_BUCKET, Key=output_key)
        print(f"SKIP:ALREADY_DONE key={output_key}")
        return
    except s3.exceptions.ClientError:
        pass

    transcription = _try_get_json(TRX_PREFIX, base)
    voice = _try_get_json(INPUT_PREFIX, base)
    dialect_demo = _try_get_json(DIALECT_PREFIX, base)

    missing = [name for name, v in [("transcription", transcription), ("voice", voice), ("dialect_demo", dialect_demo)] if v is None]
    if missing:
        print(f"WAIT:MISSING {missing} for base={base} — Lambda will re-fire when available")
        return

    translation_en = transcription.get("translation_en")
    effective_transcript = translation_en if translation_en else transcription["transcription"]
    segments = effective_transcript["segments"] if isinstance(effective_transcript, dict) else effective_transcript

    voice_features = voice.get("per_turn_features", [])
    dialect_group = dialect_demo["dialect"]["dialect_group"]
    demographics = dialect_demo["demographics"]
    communication_quality = transcription.get("communication_quality")

    claude_out = run_claude_emotion(
        transcription=effective_transcript,
        total_duration=transcription.get("total_duration", "00:00"),
        communication_quality=communication_quality,
        translation_en=translation_en,
        language_code=transcription.get("language_code"),
        voice_features=voice_features,
        dialect_group=dialect_group,
        demographics=demographics,
    )

    for turn in claude_out.get("turns", []):
        idx = turn["turn_index"]
        vf = next((v for v in voice_features if v.get("turn_index") == idx), None)
        if vf is not None:
            fused = fuse_turn(turn["probabilities"], vf)
            if fused is not None:
                turn["fused_probabilities"] = fused
                top = max(fused, key=fused.get)
                turn["fused_emotion"] = top
                turn["fused_intensity"] = float(fused[top])
        base_guidance = AGENT_GUIDANCE_RULES.get(turn.get("fused_emotion") or turn["emotion"], "Continue professionally.")
        turn["agent_guidance"] = " ".join(base_guidance.split()[:20])

    result = {
        "alert_id": transcription.get("alert_id", base),
        "file_name": transcription.get("file_name", base),
        "total_duration": transcription.get("total_duration", "00:00"),
        "language_code": transcription.get("language_code"),
        "communication_quality": communication_quality,
        "dialect": dialect_demo["dialect"],
        "demographics": demographics,
        "analysis": claude_out,
    }
    s3.put_object(
        Bucket=S3_BUCKET, Key=output_key,
        Body=json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8"),
        ContentType="application/json",
    )
    print(f"SAVED key={output_key}")


def run_claude_emotion(**variables) -> dict:
    resp = bedrock_agent.get_prompt(promptIdentifier=PROMPT_ARN, promptVersion=PROMPT_VERSION)
    variant = resp["variants"][0]
    template = variant["templateConfiguration"]["text"]["text"]

    rendered = template
    for k, v in variables.items():
        placeholder = "{{" + k + "}}"
        rendered = rendered.replace(placeholder, json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v)

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            out = bedrock_runtime.converse(
                modelId=BEDROCK_MODEL,
                messages=[{"role": "user", "content": [{"text": rendered}]}],
                inferenceConfig={"temperature": 0.3, "maxTokens": 16384},
            )
            text = out["output"]["message"]["content"][0]["text"].strip()
            return _strip_and_parse(text)
        except Exception as e:
            print(f"CLAUDE_ATTEMPT={attempt}/{MAX_RETRIES} error={e}")
            if attempt == MAX_RETRIES:
                raise


def _strip_and_parse(text: str) -> dict:
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    text = text.strip()
    if text.startswith("{"):
        return json.loads(text)
    start, end = text.find("{"), text.rfind("}") + 1
    if start != -1 and end > start:
        return json.loads(text[start:end])
    raise ValueError(f"Cannot parse Claude output: {text[:300]}")
