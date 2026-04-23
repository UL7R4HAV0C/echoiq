import os
import json
import boto3

REGION = os.environ["REGION"]
S3_BUCKET = os.environ["S3_BUCKET"]
METADATA_PREFIX = os.environ.get("METADATA_PREFIX", "metadata/")
TRANSCRIPTIONS_PREFIX = os.environ.get("TRANSCRIPTIONS_PREFIX", "transcriptions/")
ANALYSIS_PREFIX = os.environ.get("ANALYSIS_PREFIX", "call_analysis/")
COMPLIANCE_PREFIX = os.environ.get("COMPLIANCE_PREFIX", "compliance/")

s3 = boto3.client("s3", region_name=REGION)


def lambda_handler(event, context):
    """
    Lambda 10: List + Summary

    GET /list    — paginated, filtered list of fraud cases
    GET /summary — aggregate stats across all cases
    """
    print("Received event:", json.dumps(event))

    try:
        path = (event.get("resource") or event.get("path") or "").rstrip("/")

        if path == "/list":
            return handle_list(event)
        elif path == "/summary":
            return handle_summary(event)
        else:
            return api_response(404, {"error": "Not found"})

    except Exception as e:
        print(f"ERROR:L10_FAILED error={str(e)}")
        return api_response(500, {"error": f"Internal error: {str(e)}"})


def load_all_cases():
    """Scan transcriptions/ prefix and build summary items for all cases."""
    paginator = s3.get_paginator("list_objects_v2")
    cases = []

    for page in paginator.paginate(Bucket=S3_BUCKET, Prefix=TRANSCRIPTIONS_PREFIX):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            if not key.endswith(".json"):
                continue
            filename = key[len(TRANSCRIPTIONS_PREFIX):]
            if "__" not in filename:
                continue
            alert_id = filename.split("__")[0]
            case = build_case(alert_id, key)
            if case:
                cases.append(case)

    return cases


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


def read_s3_json(key):
    obj = s3.get_object(Bucket=S3_BUCKET, Key=key)
    return json.loads(obj["Body"].read().decode("utf-8"))


def build_case(alert_id, transcription_key):
    """Build a list summary item for the given alert_id."""
    try:
        transcription_data = read_s3_json(transcription_key)
    except Exception as e:
        print(f"ERROR:L10_READ_FAILED alert_id={alert_id} source=transcription error={str(e)}")
        return None

    total_duration = transcription_data.get("total_duration", "")
    cq = transcription_data.get("communication_quality") or {}
    customer_stress = cq.get("customerStress", "")
    background_voices = cq.get("backgroundVoices", False)
    suspicious_audio_risk = cq.get("suspiciousAudioRisk", "")

    # Metadata (optional)
    call_direction = ""
    call_time = ""
    account_holder_name = ""
    metadata_key = find_file_by_alert_id(METADATA_PREFIX, alert_id)
    if metadata_key:
        try:
            metadata = read_s3_json(metadata_key)
            # metadata uses call_type for inbound/outbound; expose as call_direction (always lowercase)
            call_direction = metadata.get("call_type", "").lower()
            call_time = metadata.get("call_time", "")
            account_holder_name = metadata.get("account_holder_name", "")
        except Exception as e:
            print(f"ERROR:L10_READ_FAILED alert_id={alert_id} source=metadata error={str(e)}")

    # Analysis (optional)
    risk_score = 0
    risk_level = ""
    customer_name = ""
    transaction_amount = ""
    transaction_channel = ""
    analyst_name = ""
    sentiment_classification = ""
    languages_detected = []
    red_flags_count = 0

    analysis_key = find_file_by_alert_id(ANALYSIS_PREFIX, alert_id)
    if analysis_key:
        try:
            analysis_data = read_s3_json(analysis_key)
            analysis = analysis_data.get("analysis") or {}
            overview = analysis.get("overview") or {}
            voice_analytics = analysis.get("voice_analytics") or {}
            resolution = analysis.get("resolution") or {}

            risk_assessment = overview.get("risk_assessment") or {}
            risk_score = risk_assessment.get("risk_score", 0)
            risk_level = risk_assessment.get("risk_level", "")

            customer_details = overview.get("customer_details") or {}
            customer_name = customer_details.get("name", "")

            transaction_details = overview.get("transaction_details") or {}
            transaction_amount = transaction_details.get("amount", "")
            transaction_channel = transaction_details.get("channel", "")

            case_handler = resolution.get("case_handler") or {}
            analyst_name = case_handler.get("analyst_name", "")

            sentiment_classification = voice_analytics.get("sentiment_classification", "")
            lang_analysis = voice_analytics.get("language_analysis") or {}
            languages_detected = lang_analysis.get("languages_detected", [])
            red_flags = voice_analytics.get("red_flags") or []
            red_flags_count = len(red_flags)
        except Exception as e:
            print(f"ERROR:L10_READ_FAILED alert_id={alert_id} source=analysis error={str(e)}")

    # Compliance (optional)
    compliance_score = 0
    compliance_key = find_file_by_alert_id(COMPLIANCE_PREFIX, alert_id)
    if compliance_key:
        try:
            compliance_data = read_s3_json(compliance_key)
            compliance = compliance_data.get("compliance") or {}
            compliance_score = compliance.get("overall_score", 0)
        except Exception as e:
            print(f"ERROR:L10_READ_FAILED alert_id={alert_id} source=compliance error={str(e)}")

    return {
        "alert_id": alert_id,
        "call_direction": call_direction,
        "call_time": call_time,
        "account_holder_name": account_holder_name or customer_name or None,
        "total_duration": total_duration,
        "risk_score": risk_score,
        "risk_level": risk_level,
        "customer_name": customer_name,
        "transaction_amount": transaction_amount,
        "transaction_channel": transaction_channel,
        "analyst_name": analyst_name,
        "sentiment_classification": sentiment_classification,
        "languages_detected": languages_detected,
        "red_flags_count": red_flags_count,
        "compliance_score": compliance_score,
        "customer_stress": customer_stress,
        "background_voices": background_voices,
        "suspicious_audio_risk": suspicious_audio_risk,
    }


def handle_list(event):
    qs = event.get("queryStringParameters") or {}

    try:
        page = max(1, int(qs.get("page", 1)))
    except (ValueError, TypeError):
        page = 1

    try:
        page_size = int(qs.get("page_size", 25))
        if page_size not in (10, 25, 50, 100):
            page_size = 25
    except (ValueError, TypeError):
        page_size = 25

    call_direction = (qs.get("call_direction") or "").lower()
    risk_level = (qs.get("risk_level") or "").upper()
    search = (qs.get("search") or "").lower()

    cases = load_all_cases()

    if call_direction:
        cases = [c for c in cases if c["call_direction"].lower() == call_direction]
    if risk_level:
        cases = [c for c in cases if c["risk_level"].upper() == risk_level]
    if search:
        cases = [c for c in cases if (
            search in c["alert_id"].lower() or
            search in c["customer_name"].lower() or
            search in c["analyst_name"].lower()
        )]

    total = len(cases)
    start = (page - 1) * page_size
    items = cases[start:start + page_size]

    return api_response(200, {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": items,
    })


def handle_summary(event):
    cases = load_all_cases()

    total_cases = len(cases)
    by_risk_level = {"LOW": 0, "MEDIUM": 0, "HIGH": 0, "CRITICAL": 0}
    by_call_direction = {"inbound": 0, "outbound": 0}
    risk_scores = []
    compliance_scores = []

    for c in cases:
        rl = c["risk_level"].upper()
        if rl in by_risk_level:
            by_risk_level[rl] += 1

        cd = c["call_direction"].lower()
        if cd in by_call_direction:
            by_call_direction[cd] += 1

        if c["risk_score"]:
            risk_scores.append(c["risk_score"])
        if c["compliance_score"]:
            compliance_scores.append(c["compliance_score"])

    avg_risk_score = round(sum(risk_scores) / len(risk_scores), 1) if risk_scores else 0
    avg_compliance_score = round(sum(compliance_scores) / len(compliance_scores), 1) if compliance_scores else 0

    return api_response(200, {
        "total_cases": total_cases,
        "by_risk_level": by_risk_level,
        "by_call_direction": by_call_direction,
        "avg_risk_score": avg_risk_score,
        "avg_compliance_score": avg_compliance_score,
    })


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
