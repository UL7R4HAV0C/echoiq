import os
import json
import re
import base64
import boto3
from urllib.parse import urlparse
from urllib.request import urlopen, Request
from urllib.error import URLError, HTTPError

AWS_REGION             = os.environ["AWS_REGION"]
S3_BUCKET              = os.environ["S3_BUCKET"]
S3_INPUT_PREFIX        = os.environ["S3_INPUT_PREFIX"]
METADATA_PREFIX        = os.environ["METADATA_PREFIX"]
TRANSCRIPTIONS_PREFIX  = os.environ["TRANSCRIPTIONS_PREFIX"]   # transcriptions/
TEXT_ANALYSIS_LAMBDA   = os.environ["TEXT_ANALYSIS_LAMBDA"]    # EchoIQ_text_analysis

s3             = boto3.client("s3",     region_name=AWS_REGION)
lambda_client  = boto3.client("lambda", region_name=AWS_REGION)

ALERT_ID_PATTERN = re.compile(r'^[a-zA-Z0-9_-]+$')
SUPPORTED_EXTENSIONS = ['.mp3', '.wav', '.mp4', '.m4a', '.flac']
MAX_DOWNLOAD_SIZE = 500 * 1024 * 1024  # 500 MB

# Characters that cause URL encoding ambiguity in S3 event keys:
# + is sent as literal + in S3 events, which unquote_plus decodes as space → key mismatch
# # is interpreted as a URL fragment delimiter
# % can cause double-encoding
_UNSAFE_KEY_CHARS = str.maketrans({'+': '-', '#': '-', '%': '-'})

METADATA_FIELDS = [
    "call_type", "call_time", "call_id", "customer_id",
    "account_number", "customer_mobile", "analyst_id",
    "disposition_code", "recording_file", "account_holder_name",
]


def lambda_handler(event, context):
    """
    Lambda 3: Receive and Upload

    Routes:
    - POST /upload                — upload audio (url or base64) + optional metadata
    - POST /metadata/{alert_id}   — save metadata for a presigned-URL upload
    - POST /upload-transcription  — upload a pre-existing transcript (text-only path)
    """
    print("Received event:", json.dumps(event))

    try:
        path = (event.get("resource") or event.get("rawPath") or event.get("path") or "").rstrip("/")

        if path == "/upload":
            return handle_upload(event)
        elif path == "/metadata/{alert_id}" or path.startswith("/metadata/"):
            return handle_metadata(event)
        elif path == "/upload-transcription":
            return handle_upload_transcription(event)
        else:
            return error_response(404, "NOT_FOUND", "Endpoint not found")

    except Exception as e:
        print(f"Error: {str(e)}")
        return error_response(500, "INTERNAL_ERROR", f"Internal error: {str(e)}")


def handle_upload_transcription(event):
    """Handle POST /upload-transcription — save a pre-existing transcript and kick off text analysis.

    Expected body:
    {
      "alert_id":      "ALT001",                      // required
      "segments":      [...],                          // required — [{speaker, text, start_time, end_time}]
      "language_code": "en-IN",                        // optional, defaults to en-IN
      // optional call metadata
      "call_type": "...", "call_time": "...", "account_holder_name": "...", ...
    }
    """
    body = parse_request_body(event)
    if not body:
        return error_response(400, "INVALID_REQUEST", "Missing or invalid request body")

    alert_id = body.get("alert_id", "").strip()
    if not alert_id:
        return error_response(400, "MISSING_ALERT_ID", "alert_id is required")
    if not ALERT_ID_PATTERN.match(alert_id):
        return error_response(400, "INVALID_ALERT_ID",
            "alert_id must contain only alphanumeric characters, hyphens, and underscores")

    segments = (body.get("transcription") or {}).get("segments")
    if not segments or not isinstance(segments, list):
        return error_response(400, "MISSING_SEGMENTS", "transcription.segments array is required")

    language_code = body.get("language_code") or (body.get("transcription") or {}).get("language_code") or "en-IN"
    total_duration = segments[-1].get("end_time", "00:00") if segments else "00:00"
    base_name = f"{alert_id}__transcript"

    # Check for duplicate
    trx_key = f"{TRANSCRIPTIONS_PREFIX}{base_name}.json"
    try:
        s3.head_object(Bucket=S3_BUCKET, Key=trx_key)
        return error_response(409, "DUPLICATE_ALERT_ID", "A transcript with this alert_id already exists")
    except s3.exceptions.ClientError:
        pass

    transcription_json = {
        "alert_id":      alert_id,
        "file_name":     "",
        "total_duration": total_duration,
        "language_code": language_code,
        "speaker_count": len({seg.get("speaker") for seg in segments}),
        "segment_count": len(segments),
        "communication_quality": None,
        "transcription": {"segments": segments},
    }
    s3.put_object(
        Bucket=S3_BUCKET, Key=trx_key,
        Body=json.dumps(transcription_json, ensure_ascii=False).encode("utf-8"),
        ContentType="application/json",
    )
    print(f"Saved transcript → s3://{S3_BUCKET}/{trx_key}")

    # Save optional metadata fields
    metadata = {k: body[k] for k in METADATA_FIELDS if k in body}
    if metadata:
        meta_key = f"{METADATA_PREFIX}{base_name}.json"
        s3.put_object(
            Bucket=S3_BUCKET, Key=meta_key,
            Body=json.dumps(metadata, ensure_ascii=False).encode("utf-8"),
            ContentType="application/json",
        )
        print(f"Saved metadata → s3://{S3_BUCKET}/{meta_key}")

    # Invoke text_analysis Lambda asynchronously
    lambda_client.invoke(
        FunctionName=TEXT_ANALYSIS_LAMBDA,
        InvocationType="Event",
        Payload=json.dumps({"alert_id": alert_id, "base_name": base_name}).encode("utf-8"),
    )
    print(f"Invoked {TEXT_ANALYSIS_LAMBDA} async for alert_id={alert_id}")

    return {
        "statusCode": 200,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type,x-api-key",
            "Access-Control-Allow-Methods": "POST,OPTIONS",
        },
        "body": json.dumps({
            "success":   True,
            "message":   "Transcript received. Analysis in progress.",
            "alert_id":  alert_id,
        }),
    }


def handle_upload(event):
    """Handle POST /upload — audio upload with optional metadata."""
    body = parse_request_body(event)

    if not body:
        return error_response(400, "INVALID_REQUEST", "Missing or invalid request body")

    alert_id = body.get("alert_id")

    if not alert_id:
        return error_response(400, "MISSING_ALERT_ID", "alert_id is required")

    if not ALERT_ID_PATTERN.match(alert_id):
        return error_response(400, "INVALID_ALERT_ID",
            "alert_id must contain only alphanumeric characters, hyphens, and underscores")

    if is_duplicate(alert_id):
        return error_response(409, "DUPLICATE_ALERT_ID",
            "A recording with this alert_id already exists")

    metadata = {k: body[k] for k in METADATA_FIELDS if k in body}

    if "audio_url" in body:
        return handle_audio_url(body["audio_url"], body.get("filename"), alert_id, metadata)

    elif "audio_data" in body:
        return handle_audio_data(body["audio_data"], body.get("filename"), alert_id, metadata)

    else:
        return error_response(400, "MISSING_AUDIO", "Request must contain 'audio_url' or 'audio_data'")


def handle_metadata(event):
    """Handle POST /metadata/{alert_id} — save metadata for a presigned-URL upload."""
    path_params = event.get("pathParameters") or {}
    alert_id = path_params.get("alert_id", "").strip()

    if not alert_id:
        return error_response(400, "MISSING_ALERT_ID", "alert_id is required")

    if not ALERT_ID_PATTERN.match(alert_id):
        return error_response(400, "INVALID_ALERT_ID",
            "alert_id must contain only alphanumeric characters, hyphens, and underscores")

    # Verify the audio file exists
    audio_key = find_audio_key(alert_id)
    if not audio_key:
        return error_response(404, "ALERT_NOT_FOUND",
            f"No audio file found for alert_id: {alert_id}. Upload the audio file first.")

    body = parse_request_body(event)
    if not body:
        return error_response(400, "INVALID_REQUEST", "Missing or invalid request body")

    metadata = {k: body[k] for k in METADATA_FIELDS if k in body}
    if not metadata:
        return error_response(400, "MISSING_METADATA",
            f"At least one metadata field is required. Valid fields: {', '.join(METADATA_FIELDS)}")

    # Derive filename stem from the existing audio key: audio/{alert_id}__{filename}
    audio_filename = audio_key[len(S3_INPUT_PREFIX):]
    filename = audio_filename.split("__", 1)[1] if "__" in audio_filename else "recording.mp3"

    save_metadata(alert_id, filename, metadata)

    return {
        "statusCode": 200,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type,x-api-key",
            "Access-Control-Allow-Methods": "POST,OPTIONS",
        },
        "body": json.dumps({
            "success": True,
            "message": "Metadata saved successfully",
            "alert_id": alert_id,
            "fields_saved": list(metadata.keys()),
        }),
    }


def find_audio_key(alert_id):
    """Find the audio file key for a given alert_id."""
    prefix = f"{S3_INPUT_PREFIX}{alert_id}__"
    result = s3.list_objects_v2(Bucket=S3_BUCKET, Prefix=prefix, MaxKeys=1)
    contents = result.get("Contents", [])
    if not contents:
        return None
    return contents[0]["Key"]


def parse_request_body(event):
    """Parse the request body from API Gateway event."""
    body = event.get("body")

    if not body:
        return None

    if isinstance(body, str):
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return None

    return body


def is_duplicate(alert_id):
    """Check if a recording with this alert_id already exists in S3."""
    prefix = f"{S3_INPUT_PREFIX}{alert_id}__"
    result = s3.list_objects_v2(Bucket=S3_BUCKET, Prefix=prefix, MaxKeys=1)
    return result.get("KeyCount", 0) > 0


def handle_audio_url(audio_url, filename, alert_id, metadata):
    """Download audio from URL and upload to S3."""
    print(f"Downloading audio from: {audio_url}")

    if not audio_url.startswith(("http://", "https://")):
        return error_response(400, "INVALID_URL", "audio_url must be http or https")

    try:
        req = Request(audio_url)
        response = urlopen(req, timeout=120)

        # Check Content-Length before downloading
        content_length = response.headers.get("Content-Length")
        if content_length and int(content_length) > MAX_DOWNLOAD_SIZE:
            return error_response(413, "FILE_TOO_LARGE", "File exceeds 500 MB limit")

        audio_bytes = response.read(MAX_DOWNLOAD_SIZE + 1)
        if len(audio_bytes) > MAX_DOWNLOAD_SIZE:
            return error_response(413, "FILE_TOO_LARGE", "File exceeds 500 MB limit")

        if not filename:
            filename = extract_filename_from_url(audio_url)

        if "/" in filename or "\\" in filename or ".." in filename:
            return error_response(400, "INVALID_FILENAME",
                "Filename cannot contain path separators or '..'")

        filename = filename.translate(_UNSAFE_KEY_CHARS)
        upload_to_s3(audio_bytes, filename, alert_id)
        save_metadata(alert_id, filename, metadata)

        return success_response("File received successfully", alert_id)

    except (URLError, HTTPError) as e:
        print(f"Failed to download audio: {str(e)}")
        return error_response(400, "DOWNLOAD_FAILED", f"Failed to download audio: {str(e)}")


def handle_audio_data(audio_data, filename, alert_id, metadata):
    """Decode base64 audio and upload to S3."""
    print("Processing base64 audio data")

    try:
        audio_bytes = base64.b64decode(audio_data)

        if not filename:
            filename = "recording.mp3"

        if "/" in filename or "\\" in filename or ".." in filename:
            return error_response(400, "INVALID_FILENAME",
                "Filename cannot contain path separators or '..'")

        filename = filename.translate(_UNSAFE_KEY_CHARS)
        upload_to_s3(audio_bytes, filename, alert_id)
        save_metadata(alert_id, filename, metadata)

        return success_response("File received successfully", alert_id)

    except Exception as e:
        print(f"Failed to process audio data: {str(e)}")
        return error_response(400, "INVALID_AUDIO_DATA", f"Failed to process audio data: {str(e)}")


def upload_to_s3(audio_bytes, filename, alert_id):
    """Upload audio bytes to S3 with alert_id prefix."""
    if not any(filename.lower().endswith(ext) for ext in SUPPORTED_EXTENSIONS):
        filename = f"{filename}.mp3"

    s3_key = f"{S3_INPUT_PREFIX}{alert_id}__{filename}"
    content_type = get_content_type(filename)

    print(f"Uploading to s3://{S3_BUCKET}/{s3_key}")

    s3.put_object(
        Bucket=S3_BUCKET,
        Key=s3_key,
        Body=audio_bytes,
        ContentType=content_type
    )

    print(f"Upload complete: {s3_key}")
    return s3_key


def save_metadata(alert_id, filename, metadata):
    """Save optional metadata fields to metadata/ prefix. Non-fatal if empty or fails."""
    if not metadata:
        return

    filename_stem = filename.rsplit(".", 1)[0]
    key = f"{METADATA_PREFIX}{alert_id}__{filename_stem}.json"

    try:
        s3.put_object(
            Bucket=S3_BUCKET,
            Key=key,
            Body=json.dumps(metadata, ensure_ascii=False),
            ContentType="application/json"
        )
        print(f"Saved metadata to s3://{S3_BUCKET}/{key}")
    except Exception as e:
        print(f"WARNING: Failed to save metadata for {alert_id}: {str(e)}")
        # Non-fatal — audio upload already succeeded


def extract_filename_from_url(url):
    """Extract filename from URL path."""
    parsed = urlparse(url)
    path = parsed.path
    filename = path.split("/")[-1]

    if not filename or "." not in filename:
        filename = "recording.mp3"

    return filename


def get_content_type(filename):
    """Get content type based on file extension."""
    ext = filename.lower().split(".")[-1]
    content_types = {
        "mp3": "audio/mpeg",
        "wav": "audio/wav",
        "mp4": "audio/mp4",
        "m4a": "audio/mp4",
        "flac": "audio/flac"
    }
    return content_types.get(ext, "audio/mpeg")


def success_response(message, alert_id):
    """Create a success API Gateway response."""
    return {
        "statusCode": 200,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type,x-api-key",
            "Access-Control-Allow-Methods": "POST,OPTIONS"
        },
        "body": json.dumps({
            "success": True,
            "message": message,
            "alert_id": alert_id
        })
    }


def error_response(status_code, error_code, error_message):
    """Create an error API Gateway response."""
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type,x-api-key",
            "Access-Control-Allow-Methods": "POST,OPTIONS"
        },
        "body": json.dumps({
            "success": False,
            "error_code": error_code,
            "error_message": error_message
        })
    }
