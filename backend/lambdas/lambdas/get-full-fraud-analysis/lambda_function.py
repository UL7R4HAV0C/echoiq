import os
import json
import boto3

REGION = os.environ["REGION"]
S3_BUCKET = os.environ["S3_BUCKET"]
METADATA_PREFIX = os.environ["METADATA_PREFIX"]
TRANSCRIPTIONS_PREFIX = os.environ["TRANSCRIPTIONS_PREFIX"]
ANALYSIS_PREFIX = os.environ["ANALYSIS_PREFIX"]
AUDIO_PREFIX = os.environ["AUDIO_PREFIX"]
CLEANED_AUDIO_PREFIX = os.environ.get("CLEANED_AUDIO_PREFIX", "audio_cleaned/")
VOICE_FEATURES_PREFIX = "voice_features/"

s3 = boto3.client("s3", region_name=REGION)


def lambda_handler(event, context):
    """
    EchoIQ_get_full — API Gateway handler.

    Endpoints:
      GET /full/{alert_id}      — merged metadata + transcription + call_analysis + audio URL
      GET /fusion/evaluation    — fusion evaluation JSON (AUC table etc.)
    """
    print("Received event:", json.dumps(event))

    if event.get("rawPath", "").rstrip("/") == "/fusion/evaluation":
        try:
            body = s3.get_object(Bucket=S3_BUCKET, Key="fusion/evaluation.json")["Body"].read()
            return {
                "statusCode": 200,
                "headers": {"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"},
                "body": body.decode("utf-8"),
            }
        except s3.exceptions.NoSuchKey:
            return {
                "statusCode": 503,
                "headers": {"Access-Control-Allow-Origin": "*"},
                "body": json.dumps({"error": "Fusion evaluation not yet generated"}),
            }

    try:
        path_params = event.get("pathParameters") or {}
        alert_id = path_params.get("alert_id") or path_params.get("call_id")

        if not alert_id:
            return api_response(400, {"error": "alert_id is required"})

        return get_full(alert_id)

    except Exception as e:
        print(f"ERROR:GET_FULL_FAILED error={str(e)}")
        return api_response(500, {"error": f"Internal error: {str(e)}"})


def find_file_by_alert_id(prefix, alert_id):
    search_prefix = f"{prefix}{alert_id}__"
    result = s3.list_objects_v2(Bucket=S3_BUCKET, Prefix=search_prefix, MaxKeys=1)
    contents = result.get("Contents", [])
    if not contents:
        return None
    return contents[0]["Key"]


def get_audio_url(alert_id, file_name):
    audio_key = f"{AUDIO_PREFIX}{alert_id}__{file_name}"
    return f"https://{S3_BUCKET}.s3.{REGION}.amazonaws.com/{audio_key}"


def get_cleaned_audio_url(alert_id, file_name):
    """Mirror key scheme, but voice_features writes WAV. Returns None if no cleaned file exists yet."""
    base = file_name.rsplit(".", 1)[0] if "." in file_name else file_name
    cleaned_key = f"{CLEANED_AUDIO_PREFIX}{alert_id}__{base}.wav"
    try:
        s3.head_object(Bucket=S3_BUCKET, Key=cleaned_key)
        return f"https://{S3_BUCKET}.s3.{REGION}.amazonaws.com/{cleaned_key}"
    except s3.exceptions.ClientError:
        return None


def read_s3_json(key):
    obj = s3.get_object(Bucket=S3_BUCKET, Key=key)
    return json.loads(obj["Body"].read().decode("utf-8"))


def get_full(alert_id):
    transcription_key = find_file_by_alert_id(TRANSCRIPTIONS_PREFIX, alert_id)
    if not transcription_key:
        print(f"SKIP:MISSING_TRANSCRIPTION alert_id={alert_id}")
        return api_response(404, {"error": f"Transcription not found for alert_id: {alert_id}"})

    try:
        transcription_data = read_s3_json(transcription_key)
    except Exception as e:
        print(f"ERROR:GET_FULL_FAILED alert_id={alert_id} source=transcription error={str(e)}")
        return api_response(500, {"error": f"Failed to read transcription: {str(e)}"})

    transcription_data.pop("o_transcription", None)
    transcription_data.pop("translation_en", None)
    transcription_data.pop("language_code", None)

    file_name = transcription_data.get("file_name", "")
    result = {
        "alert_id": transcription_data.get("alert_id", alert_id),
        "file_name": file_name,
        "total_duration": transcription_data.get("total_duration", ""),
    }
    if file_name:
        result["audio_url"] = get_audio_url(alert_id, file_name)
        result["cleaned_audio_url"] = get_cleaned_audio_url(alert_id, file_name)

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
            print(f"ERROR:GET_FULL_FAILED alert_id={alert_id} source=metadata error={str(e)}")

    result["speaker_count"] = transcription_data.get("speaker_count")
    result["segment_count"] = transcription_data.get("segment_count")
    result["communication_quality"] = transcription_data.get("communication_quality")
    result["transcription"] = transcription_data.get("transcription")

    analysis_key = find_file_by_alert_id(ANALYSIS_PREFIX, alert_id)
    if analysis_key:
        try:
            analysis_data = read_s3_json(analysis_key)
            result["analysis"] = analysis_data.get("analysis")
            result["dialect"] = analysis_data.get("dialect")
            result["demographics"] = analysis_data.get("demographics")
        except Exception as e:
            print(f"ERROR:GET_FULL_FAILED alert_id={alert_id} source=analysis error={str(e)}")
            result["analysis"] = None
    else:
        result["analysis"] = None

    vf_key = find_file_by_alert_id(VOICE_FEATURES_PREFIX, alert_id)
    if vf_key:
        try:
            vf_data = read_s3_json(vf_key)
            result["voice_features"] = vf_data.get("per_turn_features")
        except Exception as e:
            print(f"ERROR:GET_FULL_FAILED alert_id={alert_id} source=voice_features error={str(e)}")
            result["voice_features"] = None
    else:
        result["voice_features"] = None

    return api_response(200, result)


def api_response(status_code, body):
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
