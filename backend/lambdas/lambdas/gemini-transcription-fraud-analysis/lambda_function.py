import os
import json
import uuid
import time
import urllib.parse
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import boto3

# ── Environment ──────────────────────────────────────────────────────────────
AWS_REGION              = os.environ["AWS_REGION"]
S3_BUCKET               = os.environ["S3_BUCKET"]
S3_INPUT_PREFIX         = os.environ["S3_INPUT_PREFIX"]
OUTPUT_PREFIX           = os.environ["OUTPUT_PREFIX"]
GEMINI_API_KEY          = os.environ["GEMINI_API_KEY"]
GEMINI_MODEL_PRO        = os.environ["GEMINI_MODEL_PRO"]
GEMINI_MODEL_FLASH      = os.environ["GEMINI_MODEL_FLASH"]
GEMINI_MODEL_FLASH_LITE = os.environ["GEMINI_MODEL_FLASH_LITE"]
REGIONAL_LANGUAGE_CODES = os.environ.get(
    "REGIONAL_LANGUAGE_CODES", "mr-IN,ta-IN,te-IN,bn-IN,gu-IN,kn-IN,ml-IN,or-IN,pa-IN"
).split(",")
MAX_RETRIES             = int(os.environ.get("MAX_RETRIES", "3"))

SUPPORTED_EXTENSIONS = (".mp3", ".wav", ".mp4", ".m4a", ".flac")

# BCP-47 mapping from Gemini free-text language name → language_code
LANGUAGE_CODE_MAP = {
    "English":   "en-IN",
    "Hindi":     "hi-IN",
    "Marathi":   "mr-IN",
    "Tamil":     "ta-IN",
    "Telugu":    "te-IN",
    "Bengali":   "bn-IN",
    "Gujarati":  "gu-IN",
    "Kannada":   "kn-IN",
    "Malayalam": "ml-IN",
    "Odia":      "or-IN",
    "Punjabi":   "pa-IN",
}

s3 = boto3.client("s3", region_name=AWS_REGION)


# ── Entry point ───────────────────────────────────────────────────────────────

def lambda_handler(event, context):
    """
    EchoIQ gemini_transcription Lambda.

    Triggered by: S3 ObjectCreated on audio/ prefix.

    Calls:
      1. Gemini Flash (audio) → communication_quality (collections-framed audio signals)
      2. Gemini Flash (audio) → transcription + diarization + audio_flag + language detection
      3. Gemini Flash-Lite (text) → translation to English (regional calls only)

    Writes transcriptions/<base_name>.json which triggers voice_features + dialect_demographics.
    """
    print("Received event:", json.dumps(event))

    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        key    = urllib.parse.unquote_plus(record["s3"]["object"]["key"])

        if bucket != S3_BUCKET:
            print(f"SKIP:WRONG_BUCKET bucket={bucket} expected={S3_BUCKET}")
            continue

        if not key.startswith(S3_INPUT_PREFIX):
            print(f"Skipping {key} — not in {S3_INPUT_PREFIX}")
            continue

        if not key.lower().endswith(SUPPORTED_EXTENSIONS):
            print(f"Skipping {key} — unsupported extension")
            continue

        try:
            process_file(bucket, key)
        except Exception as e:
            print(f"ERROR:TRANSCRIPTION_FAILED key={key} error={str(e)}")
            raise

    return {"statusCode": 200, "body": "Processing complete"}


# ── Core processing ───────────────────────────────────────────────────────────

def process_file(bucket, key):
    print(f"Processing: s3://{bucket}/{key}")

    if is_already_processed(bucket, key):
        print(f"Already processed: {key}. Skipping.")
        return

    alert_id, original_filename, base_name = parse_audio_key(key)
    output_key = f"{OUTPUT_PREFIX}{base_name}.json"

    if output_already_exists(bucket, output_key):
        print(f"Output already exists: {output_key}. Skipping.")
        return

    response    = s3.get_object(Bucket=bucket, Key=key)
    audio_bytes = response["Body"].read()
    mime_type   = get_mime_type(key)

    file_uri = None
    try:
        file_uri  = gemini_upload_file(audio_bytes, mime_type)
        file_name = file_uri.rstrip("/").split("/")[-1]
        gemini_wait_active(file_name)
        print(f"Gemini file ready: {file_uri}")

        # Call 1: audio signals (collections-framed)
        communication_quality = None
        language_detected     = None
        try:
            communication_quality = get_communication_quality(file_uri, mime_type)
            if communication_quality:
                language_detected = communication_quality.get("language_detected")
        except Exception as e:
            print(f"METRIC:SIGNAL_FAILURE key={key} error={str(e)}")
            # Non-fatal — continue

        language_code, is_regional = resolve_language(language_detected)
        detect_language_in_prompt  = language_detected is None

        # Call 2: transcription + diarization (+ language detection if needed)
        transcription_result = get_transcription(
            file_uri, mime_type,
            communication_quality,
            detect_language_in_prompt
        )
        if detect_language_in_prompt and "language_code" in transcription_result:
            raw_lang = transcription_result.pop("language_code", None)
            language_code, is_regional = resolve_language_from_code(raw_lang)

        segments = transcription_result.get("transcription", {}).get("segments", [])

        if not segments:
            print(f"SKIP:BLANK_AUDIO key={key}")
            tag_as_processed(bucket, key)
            return

        total_duration = segments[-1]["end_time"] if segments else "00:00"
        speakers       = {seg["speaker"] for seg in segments}

        # Call 3: translation (regional only, text-only, cheapest model)
        translation_en = None
        if is_regional:
            try:
                translation_en = get_translation(segments, language_code)
                trans_segs  = len(segments)
                transl_segs = len(translation_en.get("segments", []))
                if trans_segs != transl_segs:
                    print(
                        f"ERROR:SEGMENT_MISMATCH "
                        f"transcription={trans_segs} translation_en={transl_segs} — proceeding"
                    )
            except Exception as e:
                print(f"WARN:TRANSLATION_FAILED key={key} error={str(e)} — saving without translation_en")

        result = {
            "alert_id":              alert_id,
            "file_name":             original_filename,
            "total_duration":        total_duration,
            "language_code":         language_code,
            "speaker_count":         len(speakers),
            "segment_count":         len(segments),
            "communication_quality": communication_quality,
            "transcription":         {"segments": segments},
        }
        if translation_en:
            result["translation_en"] = translation_en

        s3.put_object(
            Bucket=bucket,
            Key=output_key,
            Body=json.dumps(result, ensure_ascii=False, indent=2),
            ContentType="application/json"
        )
        print(f"Saved to s3://{bucket}/{output_key}")

        tag_as_processed(bucket, key)

    finally:
        if file_uri:
            gemini_delete_file(file_uri)


# ── Idempotency ───────────────────────────────────────────────────────────────

def is_already_processed(bucket, key):
    try:
        response = s3.get_object_tagging(Bucket=bucket, Key=key)
        for tag in response.get("TagSet", []):
            if tag["Key"] == "transcribed" and tag["Value"] == "true":
                return True
        return False
    except s3.exceptions.ClientError as e:
        if e.response["Error"]["Code"] == "NoSuchKey":
            print(f"Audio file {key} not found in S3. Skipping.")
            return True
        raise


def output_already_exists(bucket, output_key):
    try:
        s3.head_object(Bucket=bucket, Key=output_key)
        return True
    except s3.exceptions.ClientError as e:
        if e.response["Error"]["Code"] == "404":
            return False
        raise


def tag_as_processed(bucket, key):
    s3.put_object_tagging(
        Bucket=bucket,
        Key=key,
        Tagging={"TagSet": [{"Key": "transcribed", "Value": "true"}]}
    )
    print(f"Tagged as processed: {key}")


# ── Gemini File API ───────────────────────────────────────────────────────────

def gemini_upload_file(audio_bytes, mime_type):
    boundary = uuid.uuid4().hex
    meta     = json.dumps({"file": {"display_name": "echoiq_call"}}).encode("utf-8")
    body = (
        f"--{boundary}\r\nContent-Type: application/json; charset=utf-8\r\n\r\n"
        .encode("utf-8") + meta +
        f"\r\n--{boundary}\r\nContent-Type: {mime_type}\r\n\r\n"
        .encode("utf-8") + audio_bytes +
        f"\r\n--{boundary}--".encode("utf-8")
    )
    url = f"https://generativelanguage.googleapis.com/upload/v1beta/files?key={GEMINI_API_KEY}"
    req = Request(
        url, data=body,
        headers={
            "Content-Type": f"multipart/related; boundary={boundary}",
            "X-Goog-Upload-Protocol": "multipart"
        },
        method="POST"
    )
    with urlopen(req, timeout=180) as resp:
        result = json.loads(resp.read().decode("utf-8"))
    return result["file"]["uri"]


def gemini_wait_active(file_name, max_polls=10, interval=3):
    url = f"https://generativelanguage.googleapis.com/v1beta/files/{file_name}?key={GEMINI_API_KEY}"
    for attempt in range(max_polls):
        req = Request(url, method="GET")
        with urlopen(req, timeout=30) as resp:
            info = json.loads(resp.read().decode("utf-8"))
        state = info.get("state", "")
        if state == "ACTIVE":
            return
        if state == "FAILED":
            raise RuntimeError(f"Gemini file {file_name} entered FAILED state")
        print(f"Gemini file state={state}, polling ({attempt + 1}/{max_polls})...")
        time.sleep(interval)
    raise RuntimeError(f"Gemini file {file_name} did not become ACTIVE after {max_polls} polls")


def gemini_delete_file(file_uri):
    try:
        file_name = file_uri.rstrip("/").split("/")[-1]
        url = f"https://generativelanguage.googleapis.com/v1beta/files/{file_name}?key={GEMINI_API_KEY}"
        req = Request(url, method="DELETE")
        with urlopen(req, timeout=30):
            pass
    except Exception:
        pass


# ── Gemini inference ──────────────────────────────────────────────────────────

def call_gemini(payload, model):
    """Call Gemini generateContent with retry on 429/503. Returns parsed JSON dict."""
    result = None
    for attempt in range(1, MAX_RETRIES + 1):
        active_url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent?key={GEMINI_API_KEY}"
        )
        req = Request(active_url, data=json.dumps(payload).encode("utf-8"),
                      headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urlopen(req, timeout=840) as resp:
                result = json.loads(resp.read().decode("utf-8"))
            break
        except HTTPError as e:
            try:
                raw = e.read().decode("utf-8")
                error_body = " ".join(raw.split())
            except Exception:
                error_body = "(unreadable)"
            if e.code in (429, 503) and attempt < MAX_RETRIES:
                wait = 20 * attempt
                print(f"GEMINI_HTTP_ERROR code={e.code} attempt={attempt}/{MAX_RETRIES} retry_in={wait}s model={model} body={error_body[:300]}")
                time.sleep(wait)
            else:
                print(f"GEMINI_HTTP_ERROR code={e.code} attempt={attempt}/{MAX_RETRIES} model={model} body={error_body[:300]}")
                raise

    if result is None:
        raise RuntimeError("Gemini call returned no result after retries")

    candidate = result.get("candidates", [{}])[0]
    finish_reason = candidate.get("finishReason", "UNKNOWN")
    if finish_reason not in ("STOP", ""):
        print(f"WARN:GEMINI_FINISH_REASON finishReason={finish_reason}")

    content = candidate.get("content", {})
    parts   = content.get("parts", [])
    if not parts:
        print(f"ERROR:GEMINI_NO_PARTS response_keys={list(result.keys())} "
              f"candidate_keys={list(candidate.keys())} finishReason={finish_reason}")
        raise ValueError(f"Gemini response has no parts. finishReason={finish_reason}")

    text = parts[0].get("text", "").strip()
    if text.startswith("{"):
        return json.loads(text)
    start = text.find("{")
    end   = text.rfind("}") + 1
    if start != -1 and end > start:
        return json.loads(text[start:end])
    raise ValueError(f"Could not parse Gemini response as JSON. Preview: {text[:300]}")


# ── Call 1: Audio Signals (collections framing) ──────────────────────────────

def get_communication_quality(file_uri, mime_type):
    prompt = (
        "You are analysing a recorded Indian debt-collections call between a collections agent and a borrower.\n\n"
        "## Context\n"
        "The agent is asking the borrower about overdue payment on a loan or credit-card account. "
        "Emotional tone matters: the borrower may be distressed, evasive, hostile, cooperative, ashamed, confused, or resigned.\n\n"
        "## Your role\n"
        "Report ONLY audio signals that cannot be derived from the transcript text. "
        "Do not make emotion judgements — downstream models do that. You flag paralinguistic cues with timestamps.\n\n"
        "## Signal categories — evaluate ONLY these seven:\n\n"
        "CALL CLARITY: Overall audio quality.\n\n"
        "AGENT INTERRUPTIONS: Integer count — agent cuts off borrower mid-sentence.\n\n"
        "CUSTOMER INTERRUPTIONS: Integer count — borrower cuts off agent mid-sentence.\n\n"
        "BACKGROUND VOICES: true only if a third-party voice is clearly audible in the background, "
        "especially when timed to coach the borrower's answers. "
        "Do NOT flag ambient TV/radio or an acknowledged family helper.\n\n"
        "CUSTOMER STRESS: Overall borrower voice stress level. Distress is common on collections calls — "
        "calm is normal; mild is expected; high is a noteworthy signal.\n\n"
        "RESPONSE LATENCY: A 3+ second pause before the borrower answers a direct question. "
        "Skip pauses where the borrower said they were checking a document.\n\n"
        "EMOTIONAL AUDIO CUES: crying, sighing, nervous laughter, loud exhalations — "
        "include timestamp range and exact audible words if any.\n\n"
        "TONE SHIFTS: major emotional transitions in the borrower (calm→agitated, cooperative→resigned). "
        "Include timestamp range and a 1-sentence description.\n\n"
        "## Output\n"
        "Return ONLY a raw JSON object — no markdown, no extra text.\n"
        "{\n"
        '  "callClarity": "Clear | Moderate | Poor",\n'
        '  "agentInterruptions": <integer>,\n'
        '  "customerInterruptions": <integer>,\n'
        '  "backgroundVoices": <true | false>,\n'
        '  "customerStress": "calm | mild | high",\n'
        '  "responseLatencyRisk": "none | low | high",\n'
        '  "emotionalAudioCues": "null, or short string with timestamp+cue (e.g. \'crying at 01:45\')",\n'
        '  "toneShifts": "null, or short string describing transition with timestamp",\n'
        '  "language_detected": {\n'
        '    "primary_language": "dominant language",\n'
        '    "languages_detected": ["list"],\n'
        '    "agent_language": "string",\n'
        '    "customer_language": "string",\n'
        '    "code_switching": <true | false>\n'
        '  }\n'
        "}"
    )

    payload = {
        "contents": [{
            "parts": [
                {"file_data": {"mime_type": mime_type, "file_uri": file_uri}},
                {"text": prompt}
            ]
        }],
        "generationConfig": {"temperature": 0}
    }
    return call_gemini(payload, GEMINI_MODEL_FLASH)


# ── Call 2: Transcription (collections framing) ──────────────────────────────

def build_transcription_prompt(communication_quality, detect_language):
    cq_str = json.dumps(communication_quality, ensure_ascii=False) if communication_quality else "null"

    prompt = (
        "You are transcribing a recorded Indian debt-collections call.\n\n"
        "## Task 1: Transcription\n"
        "- Each continuous speaker turn = one segment.\n"
        "- Timestamps in MM:SS format.\n"
        "- Inaudible → [inaudible]. Partial audible → quote what you can hear, replace rest with [inaudible].\n"
        "- Preserve original script — Devanagari for Hindi/Marathi, Tamil script for Tamil, etc. "
        "Do NOT transliterate. Natural Hinglish code-switching is preserved.\n"
        "- Banking/loan terms stay as-is: EMI, UPI, NEFT, RTGS, OTP, KYC, cheque, khata, passbook.\n"
        "- Ambiguous monetary amounts (hajar vs lakh) → [amount unclear].\n\n"
        "## Task 2: Speaker labels\n"
        "- 'Agent' — the collections agent (introduces themselves with the lender/collections team name).\n"
        "- 'Borrower' — the account holder whose payment is overdue.\n"
        "- 'grandson' / 'granddaughter' / 'son' / 'daughter' / 'wife' / 'husband' / 'father' / 'mother' — family members.\n"
        "- 'ivr' — automated system at call start/end.\n"
        "- 'third_party' — anyone else on the line not identifiable as above.\n"
        "- 'unknown' — role cannot be determined.\n"
        "- Use the SAME label for a speaker across the whole call.\n\n"
        "## Task 3: PII masking\n"
        "- Account/khata number (10-12 digits in context) → XXXX + last 4 digits (e.g. XXXX4321)\n"
        "- Mobile/phone number (10-digit or +91) → XXXXXX + last 4 digits\n"
        "- CIF/Customer ID → CIF****\n"
        "- Do NOT mask: amounts, dates, reference numbers, OTPs.\n\n"
    )

    if communication_quality and communication_quality != "null":
        prompt += (
            "## Task 4: Audio flag annotation\n"
            "Using the audio signals below, add `audio_flag` to specific segments where relevant:\n"
            "- If `responseLatencyRisk` is 'high': flag the segment where the borrower paused before answering.\n"
            "- If `emotionalAudioCues` or `toneShifts` name a timestamp: flag the nearest segment.\n"
            "- If `backgroundVoices` is true: flag the segment where the background voice is audible.\n"
            "- Keep flags short and factual. Most segments will NOT have a flag.\n\n"
            f"Audio signals:\n{cq_str}\n\n"
        )

    if detect_language:
        prompt += (
            "## Task 5: Language detection\n"
            "Identify the primary language. Include `language_code` in the response as BCP-47 "
            "(en-IN, hi-IN, ta-IN, mr-IN, te-IN, bn-IN, gu-IN, kn-IN, ml-IN, or-IN, pa-IN).\n\n"
        )

    prompt += (
        "## Output\n"
        "Return ONLY a raw JSON object. No markdown.\n"
        "{\n"
    )
    if detect_language:
        prompt += '  "language_code": "en-IN",\n'
    prompt += (
        '  "transcription": {\n'
        '    "segments": [\n'
        '      {"speaker": "Agent", "text": "...", "start_time": "00:00", "end_time": "00:05"}\n'
        '    ]\n'
        '  }\n'
        "}\n\n"
        "Return ONLY the raw JSON object."
    )
    return prompt


def get_transcription(file_uri, mime_type, communication_quality, detect_language):
    prompt = build_transcription_prompt(communication_quality, detect_language)
    payload = {
        "contents": [{
            "parts": [
                {"file_data": {"mime_type": mime_type, "file_uri": file_uri}},
                {"text": prompt}
            ]
        }],
        "generationConfig": {"temperature": 0}
    }
    result = call_gemini(payload, GEMINI_MODEL_FLASH)

    if "transcription" not in result:
        raise ValueError(
            f"Gemini transcription response missing 'transcription' key. Got: {list(result.keys())}"
        )

    segments = result.get("transcription", {}).get("segments", [])
    if segments is None:
        result["transcription"]["segments"] = []

    print(f"Gemini returned {len(segments)} transcription segments")
    return result


# ── Call 3: Translation (regional only, text-only) ───────────────────────────

def get_translation(segments, language_code):
    segments_json = json.dumps(segments, ensure_ascii=False, indent=2)
    prompt = (
        f"You are translating a debt-collections call transcript from {language_code} to English.\n\n"
        "Translate each segment to accurate, literal English that preserves the exact meaning.\n"
        "Prioritise accuracy over fluency.\n\n"
        "Rules:\n"
        "- Return the SAME number of segments as the input, in the same order.\n"
        "- Each output segment must have the same speaker, start_time, end_time as the input.\n"
        "- Copy `audio_flag` from input segment to output segment if present.\n"
        "- Preserve PII masking as-is: XXXX4321 stays XXXX4321, XXXXXX5678 stays XXXXXX5678.\n"
        "- Preserve banking terms as-is: EMI, UPI, NEFT, RTGS, OTP, KYC, khata, passbook, cheque.\n"
        "- Return ONLY a raw JSON object. No markdown.\n\n"
        "Input segments:\n"
        f"{segments_json}\n\n"
        'Output format: {"segments": [{"speaker": "Agent", "text": "English translation", "start_time": "00:00", "end_time": "00:05"}]}\n\n'
        "Return ONLY the raw JSON object."
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0}
    }
    result = call_gemini(payload, GEMINI_MODEL_FLASH_LITE)
    if "segments" not in result:
        raise ValueError(f"Translation response missing 'segments' key. Got: {list(result.keys())}")
    return result


# ── Language helpers ──────────────────────────────────────────────────────────

def resolve_language(language_detected):
    if not language_detected:
        return "en-IN", False

    primary = language_detected.get("primary_language", "")
    language_code = map_language_to_code(primary)
    is_regional   = language_code in REGIONAL_LANGUAGE_CODES
    return language_code, is_regional


def resolve_language_from_code(raw_code):
    if not raw_code:
        return "en-IN", False
    language_code = raw_code.strip()
    is_regional   = language_code in REGIONAL_LANGUAGE_CODES
    return language_code, is_regional


def map_language_to_code(primary_language):
    if not primary_language:
        return "en-IN"
    normalised = primary_language.strip().title()
    code = LANGUAGE_CODE_MAP.get(normalised)
    if code is None:
        print(f"WARN:UNMAPPED_LANGUAGE primary_language={primary_language!r} — defaulting to en-IN")
        return "en-IN"
    return code


# ── Utilities ─────────────────────────────────────────────────────────────────

def parse_audio_key(audio_key):
    full_name = audio_key.split("/")[-1]
    base_name = full_name.rsplit(".", 1)[0]
    if "__" in full_name:
        alert_id, original_filename = full_name.split("__", 1)
    else:
        alert_id          = base_name
        original_filename = full_name
    return alert_id, original_filename, base_name


def get_mime_type(audio_key):
    ext = audio_key.lower().rsplit(".", 1)[-1]
    return {
        "mp3":  "audio/mpeg",
        "mp4":  "audio/mp4",
        "m4a":  "audio/mp4",
        "wav":  "audio/wav",
        "flac": "audio/flac",
    }.get(ext, "audio/mpeg")
