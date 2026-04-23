import os
import json
import boto3

REGION = os.environ["REGION"]
S3_BUCKET = os.environ["S3_BUCKET"]
TRANSCRIPTIONS_PREFIX = os.environ["TRANSCRIPTIONS_PREFIX"]
ANALYSIS_PREFIX = os.environ["ANALYSIS_PREFIX"]
COMPLIANCE_PREFIX = os.environ["COMPLIANCE_PREFIX"]
AUDIO_PREFIX = os.environ["AUDIO_PREFIX"]

s3 = boto3.client("s3", region_name=REGION)


def lambda_handler(event, context):
    """
    Lambda 4: Get Results

    Triggered by: API Gateway (GET request)

    Endpoints:
    - GET /results/{alert_id}   — Returns enhanced transcription (o_transcription stripped) + audio URL
    - GET /analysis/{alert_id}  — Returns fraud analytics + audio URL
    - GET /compliance/{alert_id} — Returns compliance audit + audio URL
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
        is_compliance = "/compliance" in path or "/compliance" in resource

        if is_analysis:
            return get_analysis(alert_id)
        if is_compliance:
            return get_compliance(alert_id)
        else:
            return get_transcription(alert_id)

    except Exception as e:
        print(f"Error: {str(e)}")
        return response(500, {"error": f"Internal error: {str(e)}"})


def find_file_by_alert_id(prefix, alert_id):
    """Find a JSON file in S3 matching the alert_id prefix."""
    search_prefix = f"{prefix}{alert_id}__"
    result = s3.list_objects_v2(Bucket=S3_BUCKET, Prefix=search_prefix, MaxKeys=1)

    contents = result.get("Contents", [])
    if not contents:
        return None

    return contents[0]["Key"]


def get_audio_url(alert_id, file_name):
    """Construct the public S3 URL for the audio file."""
    audio_key = f"{AUDIO_PREFIX}{alert_id}__{file_name}"
    return f"https://{S3_BUCKET}.s3.{REGION}.amazonaws.com/{audio_key}"


def get_transcription(alert_id):
    """Get transcription result for a alert_id, stripping o_transcription."""
    s3_key = find_file_by_alert_id(TRANSCRIPTIONS_PREFIX, alert_id)

    if not s3_key:
        return response(404, {"error": f"Transcription not found for alert_id: {alert_id}"})

    try:
        obj = s3.get_object(Bucket=S3_BUCKET, Key=s3_key)
        data = json.loads(obj["Body"].read().decode("utf-8"))

        # Strip internal fields
        data.pop("o_transcription", None)
        data.pop("translation_en", None)
        data.pop("language_code", None)

        # Add audio URL
        file_name = data.get("file_name", "")
        if file_name:
            data["audio_url"] = get_audio_url(alert_id, file_name)

        return response(200, data)

    except Exception as e:
        print(f"Error reading transcription: {str(e)}")
        return response(500, {"error": f"Failed to read transcription: {str(e)}"})


def get_analysis(alert_id):
    """Get fraud analysis result for a alert_id."""
    s3_key = find_file_by_alert_id(ANALYSIS_PREFIX, alert_id)

    if not s3_key:
        return response(404, {"error": f"Analysis not found for alert_id: {alert_id}"})

    try:
        obj = s3.get_object(Bucket=S3_BUCKET, Key=s3_key)
        data = json.loads(obj["Body"].read().decode("utf-8"))

        # Add audio URL
        file_name = data.get("file_name", "")
        if file_name:
            data["audio_url"] = get_audio_url(alert_id, file_name)

        return response(200, data)

    except Exception as e:
        print(f"Error reading analysis: {str(e)}")
        return response(500, {"error": f"Failed to read analysis: {str(e)}"})


def get_compliance(alert_id):
    """Get compliance result for an alert_id."""
    s3_key = find_file_by_alert_id(COMPLIANCE_PREFIX, alert_id)

    if not s3_key:
        return response(404, {"error": f"Compliance not found for alert_id: {alert_id}"})

    try:
        obj = s3.get_object(Bucket=S3_BUCKET, Key=s3_key)
        data = json.loads(obj["Body"].read().decode("utf-8"))

        file_name = data.get("file_name", "")
        if file_name:
            data["audio_url"] = get_audio_url(alert_id, file_name)

        return response(200, data)

    except Exception as e:
        print(f"Error reading compliance: {str(e)}")
        return response(500, {"error": f"Failed to read compliance: {str(e)}"})


def response(status_code, body):
    """Create API Gateway response with CORS headers."""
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
