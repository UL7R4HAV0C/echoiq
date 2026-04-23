import json
import os
import urllib.parse

import boto3
from botocore.config import Config

AWS_REGION = os.environ["AWS_REGION"]
S3_BUCKET = os.environ["S3_BUCKET"]
INPUT_PREFIX = os.environ["INPUT_PREFIX"]
OUTPUT_PREFIX = os.environ["OUTPUT_PREFIX"]
PROMPT_ARN = os.environ["PROMPT_ARN"]
PROMPT_VERSION = os.environ["PROMPT_VERSION"]
MAX_RETRIES = int(os.environ.get("MAX_RETRIES", "3"))

s3 = boto3.client("s3", region_name=AWS_REGION)
bedrock_agent = boto3.client("bedrock-agent", region_name=AWS_REGION)
bedrock_runtime = boto3.client(
    "bedrock-runtime",
    region_name=AWS_REGION,
    config=Config(read_timeout=90, connect_timeout=10)
)


def lambda_handler(event, context):
    """
    Lambda 6: Compliance Check

    Triggered by: S3 ObjectCreated in transcriptions/

    Responsibilities:
    - Read transcription JSON from S3
    - Fetch compliance prompt from Bedrock Prompt Management
    - Audit the call using Claude via Bedrock
    - Save compliance results to compliance/
    """
    print("Received event:", json.dumps(event))

    records = event.get("Records")
    if records:
        s3_records = records
    else:
        detail = event.get("detail", {})
        bucket_name = detail.get("bucket", {}).get("name")
        object_key = detail.get("object", {}).get("key")
        if not bucket_name or not object_key:
            print("No supported S3 or EventBridge payload found, skipping")
            return {"statusCode": 200, "body": "No supported records"}
        s3_records = [{
            "s3": {
                "bucket": {"name": bucket_name},
                "object": {"key": object_key}
            }
        }]

    for record in s3_records:
        bucket = record["s3"]["bucket"]["name"]
        key = urllib.parse.unquote_plus(record["s3"]["object"]["key"])

        if bucket != S3_BUCKET:
            print(f"SKIP:WRONG_BUCKET bucket={bucket} expected={S3_BUCKET}")
            continue

        if not key.startswith(INPUT_PREFIX):
            print(f"Skipping {key} - not in {INPUT_PREFIX}")
            continue

        if not key.endswith(".json"):
            print(f"Skipping {key} - not a JSON file")
            continue

        try:
            process_file(bucket, key)
        except Exception as exc:
            print(f"Error processing {key}: {str(exc)}")
            raise

    return {"statusCode": 200, "body": "Processing complete"}


def process_file(bucket, key):
    """Process a single transcription file for compliance auditing."""
    print(f"Processing: s3://{bucket}/{key}")

    base_name = key.split("/")[-1].rsplit(".", 1)[0]
    output_key = f"{OUTPUT_PREFIX}{base_name}.json"

    # Idempotency: skip if output already exists
    try:
        s3.head_object(Bucket=bucket, Key=output_key)
        print(f"Output already exists: {output_key}. Skipping.")
        return
    except s3.exceptions.ClientError as e:
        if e.response["Error"]["Code"] != "404":
            raise

    response = s3.get_object(Bucket=bucket, Key=key)
    data = json.loads(response["Body"].read().decode("utf-8"))

    alert_id = data.get("alert_id", "")
    file_name = data.get("file_name", "")
    transcript = data.get("transcription", "")
    total_duration = data.get("total_duration", "00:00")
    speaker_count = data.get("speaker_count")
    communication_quality = data.get("communication_quality")
    language_code = data.get("language_code", "")
    translation_en = data.get("translation_en", "")

    if not transcript:
        print(f"No transcript found in {key}, skipping")
        return

    if speaker_count is None:
        speaker_count = count_speakers(transcript)

    compliance = audit_call(transcript, total_duration, speaker_count,
                            communication_quality, language_code, translation_en)

    # Overwrite model's arithmetic with exact computed score
    score = compute_compliance_score(compliance)
    compliance["overall_score"] = score
    perf = compliance.get("analyst_performance", {})
    perf["rating"] = compute_rating(score)
    compliance["analyst_performance"] = perf

    save_compliance(bucket, key, alert_id, file_name, data, compliance)

    print(f"Successfully audited: {key}")


def get_prompt_template():
    """Fetch the compliance prompt template from Bedrock Prompt Management."""
    response = bedrock_agent.get_prompt(
        promptIdentifier=PROMPT_ARN,
        promptVersion=PROMPT_VERSION
    )

    variants = response.get("variants", [])
    if not variants:
        raise Exception("No variants found in prompt")

    default_variant = variants[0]
    template_config = default_variant.get("templateConfiguration", {})
    text_config = template_config.get("text", {})

    return {
        "template": text_config.get("text", ""),
        "model_id": default_variant.get("modelId", ""),
        "inference_config": default_variant.get("inferenceConfiguration", {}).get("text", {})
    }


def render_template(template, variables):
    """Render the prompt template with variables."""
    rendered = template
    for key, value in variables.items():
        placeholder = "{{" + key + "}}"
        rendered = rendered.replace(placeholder, str(value))
    return rendered


def count_speakers(transcript):
    """Count unique speaker labels from the enhanced transcript payload."""
    segments = transcript.get("segments", []) if isinstance(transcript, dict) else []
    speakers = {
        segment.get("speaker")
        for segment in segments
        if segment.get("speaker")
    }
    return len(speakers)


def audit_call(transcript, total_duration, speaker_count, communication_quality=None,
               language_code="", translation_en=""):
    """Audit the call transcript for compliance using Claude via Bedrock."""
    prompt_config = get_prompt_template()

    # For regional calls use the English translation — skip the native script.
    # translation_en is a full mirror of transcription (same segments, audio_flags included)
    # so Claude always receives English regardless of call language.
    effective_transcript = translation_en if translation_en else transcript
    transcript_str = json.dumps(effective_transcript, ensure_ascii=False, indent=2)

    communication_quality_str = (
        json.dumps(communication_quality, ensure_ascii=False)
        if communication_quality else "null"
    )

    variables = {
        "transcription": transcript_str,
        "total_duration": total_duration,
        "speaker_count": speaker_count,
        "communication_quality": communication_quality_str,
        "translation_en": "null",
        "language_code": language_code or "null"
    }
    rendered_prompt = render_template(prompt_config["template"], variables)

    model_id = prompt_config["model_id"]
    inference_config = prompt_config["inference_config"]

    if not model_id:
        raise ValueError(
            "Bedrock prompt is missing modelId. Re-deploy or update the compliance prompt "
            "with modelId=global.anthropic.claude-sonnet-4-5-20250929-v1:0."
        )

    messages = [
        {
            "role": "user",
            "content": [{"text": rendered_prompt}]
        }
    ]
    inference_params = {
        "temperature": inference_config.get("temperature", 0),
        "maxTokens": inference_config.get("maxTokens", 16384)
    }

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = bedrock_runtime.converse(
                modelId=model_id,
                messages=messages,
                inferenceConfig=inference_params
            )
            response_text = response["output"]["message"]["content"][0]["text"].strip()
            break
        except Exception as e:
            print(f"Bedrock attempt {attempt}/{MAX_RETRIES} failed: {str(e)}")
            if attempt == MAX_RETRIES:
                raise

    # Strip markdown code fences if present (e.g. ```json ... ```)
    cleaned = response_text
    if cleaned.startswith("```"):
        newline = cleaned.find("\n")
        if newline != -1:
            cleaned = cleaned[newline + 1:]
    if cleaned.endswith("```"):
        cleaned = cleaned[:cleaned.rfind("```")].rstrip()
    cleaned = cleaned.strip()

    try:
        compliance = json.loads(cleaned)
    except json.JSONDecodeError:
        compliance = {"raw_response": response_text, "parse_error": True}

    return compliance


CATEGORY_WEIGHTS = {
    "Opening": 15,
    "Verification": 25,
    "Compliance": 35,
    "Professionalism": 15,
    "Closing": 10,
}


def compute_compliance_score(compliance):
    """Compute overall_score from byCategory using weighted formula.
    Overwrites the model's arithmetic (which is unreliable) with exact math.
    Formula: sum of (score/total × weight) across all categories.
    """
    by_cat = compliance.get("scores", {}).get("byCategory", {})
    weighted_sum = 0.0
    for cat, weight in CATEGORY_WEIGHTS.items():
        cat_data = by_cat.get(cat, {})
        score = cat_data.get("score", 0)
        total = cat_data.get("total", 0)
        if total > 0:
            weighted_sum += (score / total) * weight
    return round(weighted_sum)


def compute_rating(score):
    if score >= 80:
        return "Excellent"
    elif score >= 51:
        return "Good"
    return "Needs Improvement"


def save_compliance(bucket, input_key, alert_id, file_name, original_data, compliance):
    """Save the compliance audit result to S3."""
    base_name = input_key.split("/")[-1].rsplit(".", 1)[0]
    output_key = f"{OUTPUT_PREFIX}{base_name}.json"

    result = {
        "alert_id": alert_id,
        "file_name": file_name,
        "total_duration": original_data.get("total_duration", "00:00"),
        "speaker_count": original_data.get("speaker_count"),
        "compliance": compliance
    }

    s3.put_object(
        Bucket=bucket,
        Key=output_key,
        Body=json.dumps(result, ensure_ascii=False, indent=2),
        ContentType="application/json"
    )

    print(f"Saved compliance result to s3://{bucket}/{output_key}")
