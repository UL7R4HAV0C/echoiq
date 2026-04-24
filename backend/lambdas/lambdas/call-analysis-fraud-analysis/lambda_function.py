"""EchoIQ_call_analysis — Claude Opus 4.7 emotion analysis + agent guidance.

Triggered by S3 ObjectCreated on voice_features/. Reads matching keys from:
  transcriptions/
  voice_features/
  dialect_demographics/

If any input is missing, returns success early — Lambda will re-fire when it arrives.
Fusion is offline-only (Phase 3 static frontend) — not used in the live path.
"""
from __future__ import annotations

import json
import os
import urllib.parse
from typing import Any

import boto3
from botocore.config import Config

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
DISTRESS_THRESHOLD = float(os.environ.get("DISTRESS_THRESHOLD", "0.80"))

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
    print("Received event:", json.dumps(event))
    keys = _extract_keys(event)
    for key in keys:
        if not key.endswith(".json"):
            continue
        if not (key.startswith(INPUT_PREFIX) or key.startswith(DIALECT_PREFIX)):
            print(f"SKIP key={key} — not from voice_features/ or dialect_demographics/")
            continue
        try:
            process_file(key)
        except Exception as e:
            print(f"ERROR key={key} error={e}")
            raise
    return {"statusCode": 200}


def _extract_keys(event):
    """Handle both S3-direct and EventBridge S3 event shapes."""
    keys = []
    for record in event.get("Records", []):
        k = record.get("s3", {}).get("object", {}).get("key")
        if k:
            keys.append(urllib.parse.unquote_plus(k))
    detail = event.get("detail") or {}
    k = detail.get("object", {}).get("key")
    if k:
        keys.append(urllib.parse.unquote_plus(k))
    return keys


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
        base_guidance = AGENT_GUIDANCE_RULES.get(turn.get("emotion"), "Continue professionally.")
        turn["agent_guidance"] = " ".join(base_guidance.split()[:20])

    # Distress escalation — deterministic, computed in Lambda (not Claude).
    # PS bonus challenge: distress intensity crosses 0.80 mid-call → supervisor flag.
    # Condition: Distress is dominant (probability >= 0.50) AND distress_intensity >= threshold.
    supervisor_alert = None
    for turn in claude_out.get("turns", []):
        probs = turn.get("probabilities") or {}
        distress_prob = float(probs.get("Distress") or 0.0)
        distress_intensity = float(turn.get("distress_intensity") or 0.0)
        if distress_prob >= 0.50 and distress_intensity >= DISTRESS_THRESHOLD:
            turn["distress_flag"] = True
            if supervisor_alert is None:
                supervisor_alert = {
                    "turn_index": turn.get("turn_index"),
                    "timestamp": turn.get("start_time"),
                    "distress_score": round(distress_intensity, 3),
                    "reason": f"Distress probability {distress_prob:.2f} >= 0.50 and distress_intensity {distress_intensity:.2f} >= threshold {DISTRESS_THRESHOLD}",
                }
    summary = claude_out.setdefault("summary", {})
    summary["distress_escalation"] = supervisor_alert is not None
    if supervisor_alert is not None:
        summary["supervisor_alert"] = supervisor_alert
        print(f"DISTRESS_ESCALATION_TRIGGERED turn={supervisor_alert['turn_index']} score={supervisor_alert['distress_score']}")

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
                inferenceConfig={"maxTokens": 16384},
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
