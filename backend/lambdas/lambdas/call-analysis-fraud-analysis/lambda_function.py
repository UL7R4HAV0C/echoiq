import os
import json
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
    Lambda 5: Fraud Analysis

    Triggered by: S3 ObjectCreated in transcriptions/

    Responsibilities:
    - Read transcription JSON from S3
    - Fetch fraud-analysis prompt from Bedrock Prompt Management
    - Analyze using Claude via Bedrock
    - Save analysis results to call_analysis/
    """
    print("Received event:", json.dumps(event))

    for record in event.get("Records", []):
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
        except Exception as e:
            print(f"Error processing {key}: {str(e)}")
            raise

    return {"statusCode": 200, "body": "Processing complete"}


def process_file(bucket, key):
    """Process a single transcription file for fraud analysis."""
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
    communication_quality = data.get("communication_quality")
    language_code = data.get("language_code", "")
    translation_en = data.get("translation_en", "")

    if not transcript:
        print(f"No transcript found in {key}, skipping")
        return

    analysis = analyze_call(transcript, total_duration, communication_quality,
                            language_code, translation_en)

    save_analysis(bucket, key, alert_id, file_name, data, analysis)

    print(f"Successfully analyzed: {key}")


def get_prompt_template():
    """Fetch the fraud analysis prompt template from Bedrock Prompt Management."""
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


def analyze_call(transcript, total_duration, communication_quality=None,
                 language_code="", translation_en=""):
    """Analyze the call transcript for fraud signals using Claude via Bedrock."""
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
        "communication_quality": communication_quality_str,
        "translation_en": "null",
        "language_code": language_code or "null"
    }
    rendered_prompt = render_template(prompt_config["template"], variables)

    model_id = prompt_config["model_id"]
    inference_config = prompt_config["inference_config"]

    if not model_id:
        raise ValueError(
            "Bedrock prompt is missing modelId. Re-deploy or update the fraud-analysis prompt "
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
        analysis = json.loads(cleaned)
    except json.JSONDecodeError:
        analysis = {"raw_response": response_text, "parse_error": True}

    return analysis


def save_analysis(bucket, input_key, alert_id, file_name, original_data, analysis):
    """Save the fraud analysis result to S3."""
    base_name = input_key.split("/")[-1].rsplit(".", 1)[0]
    output_key = f"{OUTPUT_PREFIX}{base_name}.json"

    result = {
        "alert_id": alert_id,
        "file_name": file_name,
        "total_duration": original_data.get("total_duration", "00:00"),
        "analysis": analysis
    }

    s3.put_object(
        Bucket=bucket,
        Key=output_key,
        Body=json.dumps(result, ensure_ascii=False, indent=2),
        ContentType="application/json"
    )

    print(f"Saved analysis to s3://{bucket}/{output_key}")
