import os
import json
import re
import boto3
from botocore.config import Config

AWS_REGION = os.environ["AWS_REGION"]
S3_BUCKET = os.environ["S3_BUCKET"]
S3_INPUT_PREFIX = os.environ["S3_INPUT_PREFIX"]
URL_EXPIRY = min(int(os.environ.get("URL_EXPIRY", "900")), 3600)

ALERT_ID_PATTERN = re.compile(r'^[a-zA-Z0-9_-]+$')
SUPPORTED_EXTENSIONS = ['.mp3', '.wav', '.mp4', '.m4a', '.flac']

# Characters that cause URL encoding ambiguity in S3 event keys — replace at key-generation time
_UNSAFE_KEY_CHARS = str.maketrans({'+': '-', '#': '-', '%': '-'})

CONTENT_TYPES = {
    '.mp3': 'audio/mpeg',
    '.wav': 'audio/wav',
    '.mp4': 'audio/mp4',
    '.m4a': 'audio/mp4',
    '.flac': 'audio/flac',
}

# Regional virtual-hosted-style endpoint + sigv4 — avoids S3 307 redirect (global s3.amazonaws.com
# endpoint resolves buckets to their region, which is not compatible with PUT requests that carry a body).
s3 = boto3.client(
    "s3",
    region_name=AWS_REGION,
    endpoint_url=f"https://s3.{AWS_REGION}.amazonaws.com",
    config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
)


def lambda_handler(event, context):
    """
    Lambda 8: Generate Presigned URL

    Triggered by: API Gateway (GET /presigned-url)

    Accepts query parameters:
    - alert_id (required): Unique identifier from client app
    - filename (required): Original filename with supported extension

    Returns a presigned S3 PUT URL for direct upload.
    """
    print("Received event:", json.dumps(event))

    try:
        params = event.get("queryStringParameters") or {}
        alert_id = params.get("alert_id")
        filename = params.get("filename")

        # Validate alert_id
        if not alert_id:
            return error_response(400, "MISSING_ALERT_ID", "alert_id is required")

        if not ALERT_ID_PATTERN.match(alert_id):
            return error_response(400, "INVALID_ALERT_ID",
                "alert_id must contain only alphanumeric characters, hyphens, and underscores")

        # Validate filename
        if not filename:
            return error_response(400, "MISSING_FILENAME", "filename is required")

        if "/" in filename or "\\" in filename or ".." in filename:
            return error_response(400, "INVALID_FILENAME",
                "Filename cannot contain path separators or '..'")

        ext = os.path.splitext(filename.lower())[1]
        if ext not in CONTENT_TYPES:
            return error_response(400, "UNSUPPORTED_FORMAT",
                f"Supported formats: {', '.join(SUPPORTED_EXTENSIONS)}")

        # Check for duplicate
        if is_duplicate(alert_id):
            return error_response(409, "DUPLICATE_ALERT_ID",
                "A recording with this alert_id already exists")

        # Generate presigned URL — sanitize filename before baking it into the S3 key
        filename = filename.translate(_UNSAFE_KEY_CHARS)
        s3_key = f"{S3_INPUT_PREFIX}{alert_id}__{filename}"
        content_type = CONTENT_TYPES[ext]

        presigned_url = s3.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": S3_BUCKET,
                "Key": s3_key,
                "ContentType": content_type,
            },
            ExpiresIn=URL_EXPIRY,
        )

        print(f"Generated presigned URL for: {s3_key} (expires in {URL_EXPIRY}s)")

        return {
            "statusCode": 200,
            "headers": cors_headers("GET,OPTIONS"),
            "body": json.dumps({
                "success": True,
                "presigned_url": presigned_url,
                "s3_key": s3_key,
                "content_type": content_type,
                "expires_in": URL_EXPIRY,
                "alert_id": alert_id,
            })
        }

    except Exception as e:
        print(f"Error: {str(e)}")
        return error_response(500, "INTERNAL_ERROR", f"Internal error: {str(e)}")


def is_duplicate(alert_id):
    """Check if a recording with this alert_id already exists in S3."""
    prefix = f"{S3_INPUT_PREFIX}{alert_id}__"
    result = s3.list_objects_v2(Bucket=S3_BUCKET, Prefix=prefix, MaxKeys=1)
    return result.get("KeyCount", 0) > 0


def cors_headers(methods):
    """Return standard CORS headers."""
    return {
        "Content-Type": "application/json",
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Headers": "Content-Type,x-api-key",
        "Access-Control-Allow-Methods": methods,
    }


def error_response(status_code, error_code, error_message):
    """Create an error API Gateway response."""
    return {
        "statusCode": status_code,
        "headers": cors_headers("GET,OPTIONS"),
        "body": json.dumps({
            "success": False,
            "error_code": error_code,
            "error_message": error_message,
        })
    }
