"""EchoIQ_text_analysis — transcript-only analysis path.

Invoked async by receive-and-upload after POST /upload-transcription.
Reads transcript from transcriptions/, runs Claude Opus 4.7 emotion analysis,
writes to call_analysis/ with dialect=null, voice_features=null, communication_quality=null.
"""
from __future__ import annotations

import json
import os

import boto3
from botocore.config import Config

AWS_REGION         = os.environ["AWS_REGION"]
S3_BUCKET          = os.environ["S3_BUCKET"]
TRX_PREFIX         = os.environ["TRX_PREFIX"]          # transcriptions/
OUTPUT_PREFIX      = os.environ["OUTPUT_PREFIX"]        # call_analysis/
PROMPT_ARN         = os.environ["PROMPT_ARN"]
PROMPT_VERSION     = os.environ["PROMPT_VERSION"]
BEDROCK_MODEL      = os.environ["BEDROCK_MODEL_ID"]
MAX_RETRIES        = int(os.environ.get("MAX_RETRIES", "3"))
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

    alert_id  = event["alert_id"]
    base_name = event.get("base_name", f"{alert_id}__transcript")
    output_key = f"{OUTPUT_PREFIX}{base_name}.json"

    try:
        s3.head_object(Bucket=S3_BUCKET, Key=output_key)
        print(f"SKIP:ALREADY_DONE key={output_key}")
        return {"statusCode": 200}
    except s3.exceptions.ClientError:
        pass

    trx_key  = f"{TRX_PREFIX}{base_name}.json"
    trx_body = s3.get_object(Bucket=S3_BUCKET, Key=trx_key)["Body"].read()
    transcription = json.loads(trx_body)

    segments       = transcription.get("transcription", {}).get("segments", [])
    total_duration = segments[-1]["end_time"] if segments else "00:00"
    language_code  = transcription.get("language_code", "en-IN")

    claude_out = run_claude_emotion(
        transcription={"segments": segments},
        total_duration=total_duration,
        communication_quality=None,
        translation_en=None,
        language_code=language_code,
        voice_features=[],
        dialect_group="unknown",
        demographics={},
    )

    for turn in claude_out.get("turns", []):
        guidance = AGENT_GUIDANCE_RULES.get(turn.get("emotion"), "Continue professionally.")
        turn["agent_guidance"] = guidance

    supervisor_alert = None
    for turn in claude_out.get("turns", []):
        probs              = turn.get("probabilities") or {}
        distress_prob      = float(probs.get("Distress") or 0.0)
        distress_intensity = float(turn.get("distress_intensity") or 0.0)
        if distress_prob >= 0.50 and distress_intensity >= DISTRESS_THRESHOLD:
            turn["distress_flag"] = True
            if supervisor_alert is None:
                supervisor_alert = {
                    "turn_index":    turn.get("turn_index"),
                    "timestamp":     turn.get("start_time"),
                    "distress_score": round(distress_intensity, 3),
                    "reason": (
                        f"Distress probability {distress_prob:.2f} >= 0.50 "
                        f"and distress_intensity {distress_intensity:.2f} >= threshold {DISTRESS_THRESHOLD}"
                    ),
                }

    summary = claude_out.setdefault("summary", {})
    summary["distress_escalation"] = supervisor_alert is not None
    if supervisor_alert is not None:
        summary["supervisor_alert"] = supervisor_alert
        print(f"DISTRESS_ESCALATION_TRIGGERED turn={supervisor_alert['turn_index']} score={supervisor_alert['distress_score']}")

    result = {
        "alert_id":             transcription.get("alert_id", alert_id),
        "file_name":            transcription.get("file_name", ""),
        "total_duration":       total_duration,
        "language_code":        language_code,
        "communication_quality": None,
        "dialect":              None,
        "demographics":         None,
        "analysis":             claude_out,
    }

    s3.put_object(
        Bucket=S3_BUCKET, Key=output_key,
        Body=json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8"),
        ContentType="application/json",
    )
    print(f"SAVED key={output_key}")
    return {"statusCode": 200}


def run_claude_emotion(**variables) -> dict:
    resp     = bedrock_agent.get_prompt(promptIdentifier=PROMPT_ARN, promptVersion=PROMPT_VERSION)
    template = resp["variants"][0]["templateConfiguration"]["text"]["text"]

    rendered = template
    for k, v in variables.items():
        placeholder = "{{" + k + "}}"
        rendered = rendered.replace(
            placeholder,
            json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v,
        )

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            out  = bedrock_runtime.converse(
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
