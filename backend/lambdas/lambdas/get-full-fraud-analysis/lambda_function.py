import os
import json
import boto3

REGION = os.environ["REGION"]
S3_BUCKET = os.environ["S3_BUCKET"]
METADATA_PREFIX = os.environ["METADATA_PREFIX"]
TRANSCRIPTIONS_PREFIX = os.environ["TRANSCRIPTIONS_PREFIX"]
ANALYSIS_PREFIX = os.environ["ANALYSIS_PREFIX"]
COMPLIANCE_PREFIX = os.environ["COMPLIANCE_PREFIX"]
AUDIO_PREFIX = os.environ["AUDIO_PREFIX"]

s3 = boto3.client("s3", region_name=REGION)


def lambda_handler(event, context):
    """
    Lambda 9: Get Full Result

    Triggered by: API Gateway GET /full/{alert_id}

    Reads metadata/, transcriptions/, call_analysis/, compliance/ from S3
    and merges into a single unified JSON response for the frontend.
    """
    print("Received event:", json.dumps(event))

    try:
        path_params = event.get("pathParameters") or {}
        # BUG-010 pattern: defensive fallback for legacy call_id path param name
        alert_id = path_params.get("alert_id") or path_params.get("call_id")

        if not alert_id:
            return api_response(400, {"error": "alert_id is required"})

        return get_full(alert_id)

    except Exception as e:
        print(f"ERROR:L9_FULL_FAILED error={str(e)}")
        return api_response(500, {"error": f"Internal error: {str(e)}"})


def find_file_by_alert_id(prefix, alert_id):
    """Find a JSON file in S3 matching the alert_id prefix.
    Requires s3:ListBucket on bucket root (BUG-005/028 pattern).
    """
    search_prefix = f"{prefix}{alert_id}__"
    result = s3.list_objects_v2(Bucket=S3_BUCKET, Prefix=search_prefix, MaxKeys=1)
    contents = result.get("Contents", [])
    if not contents:
        return None
    return contents[0]["Key"]


def get_audio_url(alert_id, file_name):
    """Construct the public S3 URL for the audio file.
    Constructed at query time — BUG-013 workaround (audio_url not stored in S3).
    Matches L4's guard: only set when file_name is non-empty.
    """
    audio_key = f"{AUDIO_PREFIX}{alert_id}__{file_name}"
    return f"https://{S3_BUCKET}.s3.{REGION}.amazonaws.com/{audio_key}"


def read_s3_json(key):
    """Read and parse a JSON file from S3."""
    obj = s3.get_object(Bucket=S3_BUCKET, Key=key)
    return json.loads(obj["Body"].read().decode("utf-8"))


def get_full(alert_id):
    """Fetch and merge all 4 S3 data sources for the given alert_id."""

    # ── Transcription (required) ──────────────────────────────────────────
    transcription_key = find_file_by_alert_id(TRANSCRIPTIONS_PREFIX, alert_id)
    if not transcription_key:
        print(f"SKIP:MISSING_TRANSCRIPTION alert_id={alert_id}")
        return api_response(404, {"error": f"Transcription not found for alert_id: {alert_id}"})

    try:
        transcription_data = read_s3_json(transcription_key)
    except Exception as e:
        print(f"ERROR:L9_FULL_FAILED alert_id={alert_id} source=transcription error={str(e)}")
        return api_response(500, {"error": f"Failed to read transcription: {str(e)}"})

    # Strip internal fields (BUG-029 pattern)
    transcription_data.pop("o_transcription", None)
    transcription_data.pop("translation_en", None)
    transcription_data.pop("language_code", None)

    # Base result from transcription
    file_name = transcription_data.get("file_name", "")
    result = {
        "alert_id": transcription_data.get("alert_id", alert_id),
        "file_name": file_name,
        "total_duration": transcription_data.get("total_duration", ""),
    }
    # Only set audio_url when file_name is present — matches L4's guard (BUG-013)
    if file_name:
        result["audio_url"] = get_audio_url(alert_id, file_name)

    # ── Metadata (optional — fields absent if file missing) ───────────────
    metadata_key = find_file_by_alert_id(METADATA_PREFIX, alert_id)
    if metadata_key:
        try:
            metadata = read_s3_json(metadata_key)
            for field in [
                "call_type", "call_time", "call_id", "customer_id",
                "account_number", "customer_mobile", "analyst_id",
                "disposition_code", "recording_file", "account_holder_name",
            ]:
                if field in metadata:
                    result[field] = metadata[field]
        except Exception as e:
            print(f"ERROR:L9_FULL_FAILED alert_id={alert_id} source=metadata error={str(e)}")
            # Non-fatal: continue without metadata

    # ── Transcription fields ──────────────────────────────────────────────
    result["speaker_count"] = transcription_data.get("speaker_count")
    result["segment_count"] = transcription_data.get("segment_count")
    result["communication_quality"] = transcription_data.get("communication_quality")
    result["transcription"] = transcription_data.get("transcription")

    # ── Analysis (optional — null if not ready) ───────────────────────────
    analysis_key = find_file_by_alert_id(ANALYSIS_PREFIX, alert_id)
    if analysis_key:
        try:
            analysis_data = read_s3_json(analysis_key)
            result["analysis"] = analysis_data.get("analysis")
        except Exception as e:
            print(f"ERROR:L9_FULL_FAILED alert_id={alert_id} source=analysis error={str(e)}")
            result["analysis"] = None
    else:
        result["analysis"] = None

    # ── Compliance (optional — null if not ready) ─────────────────────────
    compliance_key = find_file_by_alert_id(COMPLIANCE_PREFIX, alert_id)
    if compliance_key:
        try:
            compliance_data = read_s3_json(compliance_key)
            result["compliance"] = compliance_data.get("compliance")
        except Exception as e:
            print(f"ERROR:L9_FULL_FAILED alert_id={alert_id} source=compliance error={str(e)}")
            result["compliance"] = None
    else:
        result["compliance"] = None

    return api_response(200, result)


def api_response(status_code, body):
    """Create API Gateway response with CORS headers."""
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type,x-api-key",
            "Access-Control-Allow-Methods": "GET,OPTIONS",
        },
        "body": json.dumps(body, ensure_ascii=False),
    }
