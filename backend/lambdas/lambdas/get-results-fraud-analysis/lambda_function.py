import os
import json
import boto3

REGION = os.environ["REGION"]
S3_BUCKET = os.environ["S3_BUCKET"]
TRANSCRIPTIONS_PREFIX = os.environ["TRANSCRIPTIONS_PREFIX"]
ANALYSIS_PREFIX = os.environ["ANALYSIS_PREFIX"]
AUDIO_PREFIX = os.environ["AUDIO_PREFIX"]
CLEANED_AUDIO_PREFIX = os.environ.get("CLEANED_AUDIO_PREFIX", "audio_cleaned/")

s3 = boto3.client("s3", region_name=REGION)


def lambda_handler(event, context):
    """
    EchoIQ_get_results — API Gateway handler.

    Endpoints:
      GET /results/{alert_id}  — enhanced transcription + audio URL
      GET /analysis/{alert_id} — call_analysis (emotion + fusion + agent guidance) + audio URL
    """
    print("Received event:", json.dumps(event))

    try:
        path = event.get("path", "")
        resource = event.get("resource", "")
        path_params = event.get("pathParameters") or {}
        alert_id = path_params.get("alert_id") or path_params.get("call_id")

        if not alert_id:
            return response(400, {"error": "alert_id is required"})

        is_analysis = "/analysis" in path or "/analysis" in resource

        if is_analysis:
            return get_analysis(alert_id)
        return get_transcription(alert_id)

    except Exception as e:
        print(f"Error: {str(e)}")
        return response(500, {"error": f"Internal error: {str(e)}"})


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
    base = file_name.rsplit(".", 1)[0] if "." in file_name else file_name
    cleaned_key = f"{CLEANED_AUDIO_PREFIX}{alert_id}__{base}.wav"
    try:
        s3.head_object(Bucket=S3_BUCKET, Key=cleaned_key)
        return f"https://{S3_BUCKET}.s3.{REGION}.amazonaws.com/{cleaned_key}"
    except s3.exceptions.ClientError:
        return None


def get_transcription(alert_id):
    s3_key = find_file_by_alert_id(TRANSCRIPTIONS_PREFIX, alert_id)

    if not s3_key:
        return response(404, {"error": f"Transcription not found for alert_id: {alert_id}"})

    try:
        obj = s3.get_object(Bucket=S3_BUCKET, Key=s3_key)
        data = json.loads(obj["Body"].read().decode("utf-8"))

        data.pop("o_transcription", None)
        data.pop("translation_en", None)
        data.pop("language_code", None)

        file_name = data.get("file_name", "")
        if file_name:
            data["audio_url"] = get_audio_url(alert_id, file_name)
            data["cleaned_audio_url"] = get_cleaned_audio_url(alert_id, file_name)

        return response(200, data)

    except Exception as e:
        print(f"Error reading transcription: {str(e)}")
        return response(500, {"error": f"Failed to read transcription: {str(e)}"})


def get_analysis(alert_id):
    s3_key = find_file_by_alert_id(ANALYSIS_PREFIX, alert_id)

    if not s3_key:
        return response(404, {"error": f"Analysis not found for alert_id: {alert_id}"})

    try:
        obj = s3.get_object(Bucket=S3_BUCKET, Key=s3_key)
        data = json.loads(obj["Body"].read().decode("utf-8"))

        file_name = data.get("file_name", "")
        if file_name:
            data["audio_url"] = get_audio_url(alert_id, file_name)
            data["cleaned_audio_url"] = get_cleaned_audio_url(alert_id, file_name)

        return response(200, data)

    except Exception as e:
        print(f"Error reading analysis: {str(e)}")
        return response(500, {"error": f"Failed to read analysis: {str(e)}"})


def response(status_code, body):
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type,x-api-key",
            "Access-Control-Allow-Methods": "GET,OPTIONS"
        },
        "body": json.dumps(body, ensure_ascii=False)
    }
