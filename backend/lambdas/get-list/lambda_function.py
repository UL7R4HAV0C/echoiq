import os
import json
import boto3
from collections import Counter

REGION = os.environ["REGION"]
S3_BUCKET = os.environ["S3_BUCKET"]
METADATA_PREFIX = os.environ["METADATA_PREFIX"]
TRANSCRIPTIONS_PREFIX = os.environ["TRANSCRIPTIONS_PREFIX"]
ANALYSIS_PREFIX = os.environ["ANALYSIS_PREFIX"]

s3 = boto3.client("s3", region_name=REGION)


def lambda_handler(event, context):
    """
    EchoIQ_get_list — API Gateway handler.

    GET /list    — paginated list of calls (EchoIQ summary fields per call)
    GET /summary — aggregate stats across all calls
    """
    print("Received event:", json.dumps(event))

    try:
        path = (event.get("rawPath") or event.get("resource") or event.get("path") or "").rstrip("/")

        if path == "/list":
            return handle_list(event)
        elif path == "/summary":
            return handle_summary(event)
        else:
            return api_response(404, {"error": "Not found"})

    except Exception as e:
        print(f"ERROR:GET_LIST_FAILED error={str(e)}")
        return api_response(500, {"error": f"Internal error: {str(e)}"})


def load_all_cases():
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
    try:
        transcription_data = read_s3_json(transcription_key)
    except Exception as e:
        print(f"ERROR:READ_FAILED alert_id={alert_id} source=transcription error={str(e)}")
        return None

    total_duration = transcription_data.get("total_duration", "")
    language_code = transcription_data.get("language_code", "")
    cq = transcription_data.get("communication_quality") or {}
    customer_stress = cq.get("customerStress", "")
    background_voices = cq.get("backgroundVoices", False)

    call_type = ""
    call_time = ""
    account_holder_name = ""
    metadata = {}
    metadata_key = find_file_by_alert_id(METADATA_PREFIX, alert_id)
    if metadata_key:
        try:
            metadata = read_s3_json(metadata_key)
            call_type = metadata.get("call_type", "").lower()
            call_time = metadata.get("call_time", "")
            account_holder_name = metadata.get("account_holder_name", "")
        except Exception as e:
            print(f"ERROR:READ_FAILED alert_id={alert_id} source=metadata error={str(e)}")

    dominant_emotion = ""
    overall_sentiment = ""
    distress_escalation = False
    coaching_flags_count = 0
    dialect_group = ""
    demographics_segment = ""

    analysis_key = find_file_by_alert_id(ANALYSIS_PREFIX, alert_id)
    if analysis_key:
        try:
            analysis_data = read_s3_json(analysis_key)
            analysis = analysis_data.get("analysis") or {}
            summary = analysis.get("summary") or {}
            overall_sentiment = summary.get("overall_sentiment", "")
            distress_escalation = bool(summary.get("distress_escalation", False))
            coaching_flags_count = len(summary.get("coaching_flags") or [])

            turns = analysis.get("turns") or []
            if turns:
                emotions = [t.get("fused_emotion") or t.get("emotion") for t in turns if (t.get("fused_emotion") or t.get("emotion"))]
                if emotions:
                    dominant_emotion = Counter(emotions).most_common(1)[0][0]

            dialect = analysis_data.get("dialect") or {}
            dialect_group = dialect.get("dialect_group", "")

            demographics = analysis_data.get("demographics") or {}
            occupation = (demographics.get("occupation_segment") or {}).get("label", "")
            demographics_segment = occupation
        except Exception as e:
            print(f"ERROR:READ_FAILED alert_id={alert_id} source=analysis error={str(e)}")

    return {
        "alert_id": alert_id,
        "call_type": call_type,
        "call_time": call_time,
        "account_holder_name": account_holder_name,
        "total_duration": total_duration,
        "language_code": language_code,
        "dominant_emotion": dominant_emotion,
        "overall_sentiment": overall_sentiment,
        "distress_escalation": distress_escalation,
        "coaching_flags_count": coaching_flags_count,
        "dialect_group": dialect_group,
        "demographics_segment": demographics_segment,
        "customer_stress": customer_stress,
        "background_voices": background_voices,
        "metadata": metadata,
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

    call_type = (qs.get("call_type") or "").lower()
    emotion = (qs.get("emotion") or "")
    search = (qs.get("search") or "").lower()

    cases = load_all_cases()

    if call_type:
        cases = [c for c in cases if c["call_type"].lower() == call_type]
    if emotion:
        cases = [c for c in cases if c["dominant_emotion"] == emotion]
    if search:
        cases = [c for c in cases if (
            search in c["alert_id"].lower() or
            search in (c["account_holder_name"] or "").lower()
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
    by_emotion = Counter()
    by_sentiment = Counter()
    by_call_type = Counter()
    distress_count = 0

    for c in cases:
        if c["dominant_emotion"]:
            by_emotion[c["dominant_emotion"]] += 1
        if c["overall_sentiment"]:
            by_sentiment[c["overall_sentiment"]] += 1
        if c["call_type"]:
            by_call_type[c["call_type"]] += 1
        if c["distress_escalation"]:
            distress_count += 1

    return api_response(200, {
        "total_cases": total_cases,
        "by_emotion": dict(by_emotion),
        "by_sentiment": dict(by_sentiment),
        "by_call_type": dict(by_call_type),
        "distress_escalation_count": distress_count,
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
