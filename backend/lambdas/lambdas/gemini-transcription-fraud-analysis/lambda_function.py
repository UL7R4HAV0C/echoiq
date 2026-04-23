import os
import json
import uuid
import time
import shutil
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
GEMINI_MODEL            = os.environ["GEMINI_MODEL"]
GEMINI_SIGNALS_MODEL    = os.environ.get("GEMINI_SIGNALS_MODEL", os.environ["GEMINI_MODEL"])
GEMINI_FALLBACK_MODEL   = os.environ.get("GEMINI_FALLBACK_MODEL", "")
L1_FUNCTION_NAME        = os.environ["L1_FUNCTION_NAME"]
REGIONAL_LANGUAGE_CODES = os.environ.get(
    "REGIONAL_LANGUAGE_CODES", "mr-IN,ta-IN,te-IN,bn-IN,gu-IN,kn-IN,ml-IN,or-IN,pa-IN"
).split(",")
MAX_RETRIES             = int(os.environ.get("MAX_RETRIES", "3"))

# TRANSCRIPTION_MODEL: "gemini" (default) or "sarvam"
# When "sarvam": Call 2 (transcription) and Call 3 (translation) use Sarvam APIs.
# Call 1 (audio signals via Gemini) always runs regardless of this flag.
TRANSCRIPTION_MODEL = os.environ.get("TRANSCRIPTION_MODEL", "gemini").lower()
SARVAM_API_KEY      = os.environ.get("SARVAM_API_KEY", "")
# saaras:v3 is the default — it handles code-mix (Hinglish/mixed-language) calls.
# Use saarika:v2.5 for pure-language calls where latency matters more than code-mix accuracy.
SARVAM_STT_MODEL    = os.environ.get("SARVAM_STT_MODEL", "saaras:v3")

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

s3     = boto3.client("s3",     region_name=AWS_REGION)
lambda_client = boto3.client("lambda", region_name=AWS_REGION)


# ── Entry point ───────────────────────────────────────────────────────────────

def lambda_handler(event, context):
    """
    Lambda 2b: Gemini Transcription

    Triggered by: S3 ObjectCreated on audio/ prefix

    Responsibilities:
    - Call Gemini for audio signals (communication_quality)
    - Call Gemini for transcription (transcription.segments + translation_en for regional)
    - Save result to transcriptions/ — triggers L5 and L6
    - On Gemini failure: invoke L1 to fall back to Transcribe pipeline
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
            print(f"ERROR:L2B_FAILED key={key} error={str(e)}")
            raise

    return {"statusCode": 200, "body": "Processing complete"}


# ── Core processing ───────────────────────────────────────────────────────────

def process_file(bucket, key):
    """Main processing flow for one audio file."""
    print(f"Processing: s3://{bucket}/{key}")

    # Idempotency: skip if already processed
    if is_already_processed(bucket, key):
        print(f"Already processed: {key}. Skipping.")
        return

    # Secondary idempotency: skip if output already written
    alert_id, original_filename, base_name = parse_audio_key(key)
    output_key = f"{OUTPUT_PREFIX}{base_name}.json"

    if output_already_exists(bucket, output_key):
        print(f"Output already exists: {output_key}. Skipping.")
        return

    response    = s3.get_object(Bucket=bucket, Key=key)
    audio_bytes = response["Body"].read()
    mime_type   = get_mime_type(key)

    print(f"TRANSCRIPTION_MODEL={TRANSCRIPTION_MODEL}")

    file_uri = None
    try:
        # Gemini file upload (needed for Call 1 audio signals).
        # In Sarvam mode, upload failure is non-fatal — we skip signals and continue with Sarvam STT.
        try:
            file_uri  = gemini_upload_file(audio_bytes, mime_type)
            file_name = file_uri.rstrip("/").split("/")[-1]
            gemini_wait_active(file_name)
            print(f"Gemini file ready: {file_uri}")
        except Exception as e:
            print(f"ERROR:L2B_UPLOAD_FAILED key={key} error={str(e)}")
            if TRANSCRIPTION_MODEL != "sarvam":
                invoke_l1_fallback(bucket, key)
                return
            print("Gemini upload failed — skipping audio signals, proceeding with Sarvam STT")

        # Call 1: audio signals (always Gemini — skipped if Gemini upload failed)
        communication_quality = None
        language_detected     = None
        if file_uri:
            try:
                communication_quality = get_communication_quality(file_uri, mime_type)
                if communication_quality:
                    language_detected = communication_quality.get("language_detected")
            except Exception as e:
                print(f"METRIC:L2B_SIGNAL_FAILURE key={key} error={str(e)}")
                # Non-fatal — continue to transcription

        language_code, is_regional = resolve_language(language_detected)
        detect_language_in_prompt  = language_detected is None

        # Call 2: transcription — Gemini or Sarvam
        try:
            if TRANSCRIPTION_MODEL == "sarvam":
                hint_code = None if detect_language_in_prompt else language_code
                transcription_result, sarvam_lang = sarvam_transcribe(
                    audio_bytes, mime_type, hint_code
                )
                if detect_language_in_prompt and sarvam_lang:
                    language_code, is_regional = resolve_language_from_code(sarvam_lang)
            else:
                transcription_result = get_transcription(
                    file_uri, mime_type,
                    communication_quality,
                    detect_language_in_prompt
                )
                # If Call 2 returned language_code (fallback detection), re-resolve
                if detect_language_in_prompt and "language_code" in transcription_result:
                    raw_lang = transcription_result.pop("language_code", None)
                    language_code, is_regional = resolve_language_from_code(raw_lang)
        except Exception as e:
            print(f"ERROR:L2B_TRANSCRIPTION_FAILED key={key} error={str(e)}")
            invoke_l1_fallback(bucket, key)
            return

        segments = transcription_result.get("transcription", {}).get("segments", [])

        if not segments:
            print(f"SKIP:BLANK_AUDIO key={key}")
            tag_as_processed(bucket, key)
            return

        total_duration = segments[-1]["end_time"] if segments else "00:00"
        speakers       = {seg["speaker"] for seg in segments}

        # Call 3: translation (regional only)
        translation_en = None
        if is_regional:
            try:
                if TRANSCRIPTION_MODEL == "sarvam":
                    translation_en = sarvam_translate_segments(segments, language_code)
                else:
                    translation_en = get_translation(segments, language_code)
                trans_segs  = len(segments)
                transl_segs = len(translation_en.get("segments", []))
                if trans_segs != transl_segs:
                    print(
                        f"ERROR:L2B_SEGMENT_MISMATCH "
                        f"transcription={trans_segs} translation_en={transl_segs} — proceeding"
                    )
            except Exception as e:
                print(f"WARN:L2B_TRANSLATION_FAILED key={key} error={str(e)} — saving without translation_en")

        # Build output JSON (identical format regardless of transcription model)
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

        # Tag only after successful save
        tag_as_processed(bucket, key)

    finally:
        if file_uri:
            gemini_delete_file(file_uri)


# ── Idempotency ───────────────────────────────────────────────────────────────

def is_already_processed(bucket, key):
    """Check transcribed=true tag on audio file."""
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
    """Check if output JSON already exists in transcriptions/."""
    try:
        s3.head_object(Bucket=bucket, Key=output_key)
        return True
    except s3.exceptions.ClientError as e:
        if e.response["Error"]["Code"] == "404":
            return False
        raise


def tag_as_processed(bucket, key):
    """Tag audio file as processed."""
    s3.put_object_tagging(
        Bucket=bucket,
        Key=key,
        Tagging={"TagSet": [{"Key": "transcribed", "Value": "true"}]}
    )
    print(f"Tagged as processed: {key}")


# ── Gemini File API ───────────────────────────────────────────────────────────

def gemini_upload_file(audio_bytes, mime_type):
    """Upload audio to Gemini File API. Returns file URI."""
    boundary = uuid.uuid4().hex
    meta     = json.dumps({"file": {"display_name": "fraud_call"}}).encode("utf-8")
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
    """Poll Gemini File API until file state is ACTIVE. Raises on timeout."""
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
    """Delete uploaded Gemini file (best-effort cleanup)."""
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
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={GEMINI_API_KEY}"
    )
    result = None
    for attempt in range(1, MAX_RETRIES + 1):
        active_model = model
        if attempt == MAX_RETRIES and GEMINI_FALLBACK_MODEL:
            active_model = GEMINI_FALLBACK_MODEL
            print(f"GEMINI_FALLBACK attempt={attempt} switching to fallback model={active_model}")
        active_url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{active_model}:generateContent?key={GEMINI_API_KEY}"
        )
        req = Request(active_url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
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
                print(f"GEMINI_HTTP_ERROR code={e.code} attempt={attempt}/{MAX_RETRIES} retry_in={wait}s model={active_model} body={error_body[:300]}")
                time.sleep(wait)
            else:
                print(f"GEMINI_HTTP_ERROR code={e.code} attempt={attempt}/{MAX_RETRIES} model={active_model} body={error_body[:300]}")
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


# ── Call 1: Audio Signals ─────────────────────────────────────────────────────

def get_communication_quality(file_uri, mime_type):
    """
    Call Gemini for audio signals (communication_quality + language_detected).
    Reuses the same prompt as old L2 get_communication_quality_from_gemini.
    Raises on failure — caller handles as non-blocking.
    """
    prompt = (
        "You are analyzing a recorded Indian bank fraud investigation call.\n\n"
        "## Call Context\n"
        "These calls come from an Indian bank's fraud prevention unit. Three common archetypes:\n\n"
        "ACCOUNT TAKEOVER: A fraudster impersonates the genuine account holder to authorize "
        "a high-value NEFT/RTGS/UPI transfer to a new beneficiary. "
        "The impersonator typically knows the account number but struggles with personal "
        "details like full name, DOB, registered mobile, or recent OTP usage. "
        "Watch for flat/rehearsed delivery and 3–7 second pauses on basic identity questions.\n\n"
        "MULE ACCOUNT (Money Laundering): A bank analyst calls a suspected mule account holder "
        "to verify large pass-through transactions (e.g. ₹3–5 lakh received and forwarded "
        "within 24–48 hours). The account holder is often coerced. A handler may be present "
        "and audible in the background, whispering instructions in Hindi or the local language "
        "— often timed just before or during the customer's answer "
        "(e.g. 'keh do ki cheques hain' = 'tell them it's cheques', "
        "'bol do nahin pata' = 'say you don't know'). "
        "The coaching may happen before the analyst even finishes the question.\n\n"
        "VICTIM COMPLAINT (Inbound): A fraud victim calls to report a loss — "
        "UPI QR scam (fake 'scan to receive' QR codes on OLX/marketplace), OTP phishing, "
        "impersonation of delivery agents or army officers, or unauthorized account access. "
        "The victim is distressed, upset, and may be crying or speaking rapidly. "
        "This is expected and must not be flagged as suspicious.\n\n"
        "## Call Direction\n"
        "Inbound: customer called the bank — typically a victim complaint. "
        "Distress, urgency, and emotional speech are normal.\n"
        "Outbound: bank analyst called the customer to verify suspicious activity. "
        "Innocent customers may sound nervous when told their account flagged fraud — "
        "do not confuse legitimate anxiety with deceptive behavior.\n\n"
        "## Your Role\n"
        "Report ONLY audio signals that cannot be derived from the transcript text. "
        "Do not make fraud judgments. A downstream AI system interprets your signals.\n\n"
        "## EXCLUSIONS — do NOT flag these as suspicious:\n"
        "- A family member or caregiver explicitly invited or acknowledged by the analyst "
        "('can someone help you?', 'is a family member available?') "
        "or introduced by the customer and accepted by the analyst. "
        "Their voice is expected and legitimate.\n"
        "- An elderly or vulnerable customer whose helper joined at the analyst's suggestion — "
        "best practice, not a red flag.\n"
        "- Distress, crying, shaky voice on an inbound victim complaint call.\n"
        "- Pauses when the customer explicitly says they are consulting a document "
        "('let me check my passbook', 'ek second dekh raha hoon', 'I have the paper here', "
        "'looking at my statement'). Reading pauses are normal.\n"
        "- Natural Hindi-English code-switching (Hinglish). Indian customers routinely "
        "mix languages mid-sentence — this is not evasion.\n"
        "- A young adult's relaxed or casual tone — not everyone is formal with a bank.\n"
        "- Normal nervousness or formality when speaking to a bank's fraud team.\n\n"
        "## Signal Categories — evaluate ONLY these six:\n\n"
        "RESPONSE LATENCY: A pause of 3 or more seconds before answering a direct "
        "verification question (name, DOB, registered mobile number, last 4 digits of account, "
        "KYC address, most recent OTP or transaction), where a genuine account holder answers "
        "from memory in under 2 seconds. "
        "Do NOT flag: pauses while consulting a document the customer named; pauses after "
        "an ambiguous or multi-part question; pauses on outbound calls where the customer "
        "expresses surprise or asks for clarification before answering.\n\n"
        "BACKGROUND VOICES: A third party whispering or speaking audibly during or just "
        "before the customer forms their answer — particularly when the coaching is timed "
        "to the analyst's question, suggesting the customer is not answering from their "
        "own knowledge. Key indicators: the third-party voice appears before the "
        "analyst finishes asking; the customer's answer begins immediately after the whisper; "
        "the background voice is in a different language or register than the main call. "
        "Do NOT flag: ambient TV/radio; a family member whose presence was acknowledged; "
        "the customer re-reading the question aloud; background noise without speech.\n\n"
        "VOICE DELIVERY: Halting, syllable-by-syllable recitation of personal details "
        "(name, address, DOB, account details) as if reading from a cheat sheet rather than "
        "recalling naturally. Authentic recall has rhythm and natural phrasing; coached "
        "recitation sounds mechanical, overly deliberate, or has micro-pauses between words.\n\n"
        "DEAD AIR: Unexplained silence of 5 or more seconds during identity verification "
        "or when asked about specific transactions, with no audible sound of page-turning, "
        "typing, or document handling to account for the gap.\n\n"
        "PHYSIOLOGICAL STRESS: Voice trembling, pitch shifts, or vocal strain inconsistent "
        "with call context. On inbound victim calls, distress is EXPECTED — do not flag. "
        "On outbound verification calls, note an unnaturally flat, calm, or rehearsed tone "
        "when asked about suspicious high-value transactions — this can indicate a coached "
        "impersonator who is not emotionally engaged with 'their own' account activity.\n\n"
        "VOICE AUTHENTICITY: Voice inconsistent with the claimed identity — "
        "apparent profile does not match the account holder's stated background, gender mismatch, "
        "or implausible fluency (e.g. someone claiming to be an elderly rural account "
        "holder but speaking in polished urban English with no regional accent; "
        "or a woman's account being discussed in a clearly male voice with no explanation). "
        "Do NOT estimate or state the caller's age — describe the mismatch behaviourally only.\n\n"
        "## backgroundVoices field\n"
        "Return true ONLY if an unidentified, uninvited third party voice is audible — "
        "especially if timed to coach the customer's answers. "
        "Return false if the only additional voice belongs to a family member or helper "
        "whose presence was acknowledged on the call.\n\n"
        "## Output\n"
        "Return ONLY a raw JSON object — no markdown, no code blocks, no extra text.\n"
        "Never add extra keys not defined below — return ONLY these fields.\n"
        "{\n"
        "  \"callClarity\": \"Clear | Moderate | Poor\",\n"
        "  \"agentInterruptions\": <integer>,\n"
        "  \"customerInterruptions\": <integer>,\n"
        "  \"backgroundVoices\": <true | false>,\n"
        "  \"customerStress\": \"calm | mild | high\",\n"
        "  \"responseLatencyRisk\": \"none | low | high\",\n"
        "  \"suspiciousAudioRisk\": \"none | low | high\",\n"
        "  \"suspiciousAudioNote\": \"null if none. If low or high: describe what was heard, "
        "the time range where it occurred (e.g. MM:SS-MM:SS), include the exact words heard if audible, "
        "which signal category it belongs to, and why it is significant in this call context. "
        "Use a time range rather than a single timestamp — the downstream model uses both the range "
        "and the quoted words to find the correct transcript segment.\",\n"
        "  \"language_detected\": {\n"
        "    \"primary_language\": \"the dominant language spoken on the call (e.g. Hindi, Tamil, English)\",\n"
        "    \"languages_detected\": [\"list every language heard — e.g. Hindi, English\"],\n"
        "    \"agent_language\": \"language the agent spoke in\",\n"
        "    \"customer_language\": \"language the customer spoke in\",\n"
        "    \"code_switching\": \"true if either speaker meaningfully switches between two or more languages mid-conversation (not just isolated banking terms like UPI, ATM, OTP — those are loanwords, not code-switching). false if the call is conducted in a single language throughout.\"\n"
        "  }\n"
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
    return call_gemini(payload, GEMINI_SIGNALS_MODEL)


# ── Call 2: Transcription ─────────────────────────────────────────────────────

def build_transcription_prompt(communication_quality, detect_language):
    """Build the Gemini transcription prompt for Call 2."""
    cq_str = json.dumps(communication_quality, ensure_ascii=False) if communication_quality else "null"

    prompt = (
        "You are transcribing a recorded Indian bank fraud investigation call.\n\n"
        "## Call Context\n"
        "These calls come from an Indian bank's fraud prevention unit. Three common archetypes:\n\n"
        "ACCOUNT TAKEOVER: A fraudster impersonates the genuine account holder to authorize "
        "a high-value NEFT/RTGS/UPI transfer to a new beneficiary.\n\n"
        "MULE ACCOUNT (Money Laundering): A bank analyst calls a suspected mule account holder "
        "to verify large pass-through transactions. A handler may be present and whispering "
        "instructions in the background.\n\n"
        "VICTIM COMPLAINT (Inbound): A fraud victim calls to report a loss. "
        "The victim is distressed and may be crying or speaking rapidly — this is normal.\n\n"
        "## Task 1: Transcription\n\n"
        "- Transcribe the audio directly into clean text segments\n"
        "- Each segment represents one continuous speaker turn\n"
        "- Timestamps in MM:SS format (e.g. 00:00, 01:35)\n"
        "- If a segment is inaudible or genuinely unclear: use [inaudible] — "
        "an acknowledged uncertainty is better than an invented word\n"
        "- Write all text in its original script — Devanagari for Hindi and Marathi, "
        "Tamil script for Tamil, Telugu script for Telugu, and so on for all Indian languages. "
        "Do NOT transliterate native-language words into Roman/Latin script. "
        "English words spoken within a Hinglish sentence remain in English — "
        "only the native-language words must appear in their original script\n"
        "- Preserve Hindi-English code-switching (Hinglish) naturally — "
        "do not force translation of mid-sentence language switches\n"
        "- Preserve standard banking terms as-is: UPI, NEFT, RTGS, OTP, passbook, cheque, khata\n"
        "- For monetary amounts: if similar-sounding words could mean different magnitudes "
        "(e.g. hajar vs. lakh), write [amount unclear] rather than committing to a specific figure\n\n"
        "## Task 2: Speaker Labels\n\n"
        "Assign the most specific label possible to each speaker. Use the same label "
        "for a speaker throughout — do not change labels mid-conversation.\n\n"
        "Speaker label reference:\n"
        "- analyst: introduces themselves with bank name or employee ID, asks verification "
        "questions, leads the investigation — ALWAYS the analyst\n"
        "- customer: the account holder whose transaction is being discussed — ALWAYS the customer\n"
        "- grandson: younger male family member addressed as 'beta' or equivalent\n"
        "- granddaughter: younger female family member addressed as 'beta' or equivalent\n"
        "- son: male child of customer\n"
        "- daughter: female child of customer\n"
        "- wife: female spouse of customer\n"
        "- husband: male spouse of customer\n"
        "- father: male parent of customer\n"
        "- mother: female parent of customer\n"
        "- ivr: automated voice at start/end of call\n"
        "- coach: background voice whispering instructions timed to the analyst's questions — "
        "use when the coached speaker hesitates then repeats what was whispered\n"
        "- background_voice: voice in background with no meaningful dialogue of its own — "
        "short fragments only. If the fragment repeats the final word(s) of the immediately "
        "preceding segment, it is audio bleed — merge into the preceding segment or discard it, "
        "do NOT create a new background_voice segment for it\n"
        "- third_party: person on the line not identifiable as any other role\n"
        "- unknown: role cannot be determined from the conversation\n\n"
        "Identification rules:\n"
        "1. The person who introduces themselves with a bank name is ALWAYS analyst\n"
        "2. The person whose account is being discussed is ALWAYS customer\n"
        "3. Use the MOST SPECIFIC label possible — prefer grandson over third_party if identifiable\n\n"
        "## Task 3: PII Masking\n\n"
        "- Account/khata number (10-12 digits in context) → XXXX + last 4 digits (e.g. XXXX4321)\n"
        "- Mobile/phone number (10-digit or +91 prefixed) → XXXXXX + last 4 digits (e.g. XXXXXX5678)\n"
        "- CIF/Customer ID (CIF followed by digits) → CIF****\n"
        "- Do NOT mask: amounts, dates, OTPs, reference numbers\n\n"
    )

    if communication_quality and communication_quality != "null":
        prompt += (
            "## Task 4: Audio Flag Annotation\n\n"
            "Using the communication_quality signals below, add an audio_flag field "
            "to the relevant transcript segment:\n"
            "- If responseLatencyRisk=high: add audio_flag to the segment where the customer "
            "paused 3+ seconds before a verification question answer\n"
            "- If suspiciousAudioRisk=low or high: add audio_flag to the segment at the "
            "timestamp range noted in suspiciousAudioNote\n"
            "- Keep the flag brief and factual: e.g. 'response latency before DOB answer', "
            "'background voice before account number answer'\n"
            "- Exception: do NOT add audio_flag if the customer said they were consulting "
            "a document before the delay\n"
            "- Most segments will NOT have an audio_flag\n\n"
            f"Communication Quality (audio signals):\n{cq_str}\n\n"
        )

    if detect_language:
        prompt += (
            "## Task 5: Language Detection\n\n"
            "Identify the primary language spoken on this call. "
            "Include it in the response as 'language_code' using BCP-47 format "
            "(en-IN, hi-IN, ta-IN, mr-IN, te-IN, bn-IN, gu-IN, kn-IN, ml-IN, or-IN, pa-IN).\n\n"
        )

    prompt += (
        "---\n\n"
        "## Output Format\n\n"
        "Return ONLY a raw JSON object. No markdown, no code blocks, no text before or after.\n"
        "Never add extra keys not defined below.\n\n"
        "{\n"
    )
    if detect_language:
        prompt += '  "language_code": "en-IN",\n'
    prompt += (
        '  "transcription": {\n'
        '    "segments": [\n'
        '      {\n'
        '        "speaker": "analyst",\n'
        '        "text": "...",\n'
        '        "start_time": "00:00",\n'
        '        "end_time": "00:05"\n'
        '      }\n'
        '    ]\n'
        '  }'
    )
    prompt += "\n}\n\nReturn ONLY the raw JSON object."
    return prompt


def get_transcription(file_uri, mime_type, communication_quality, detect_language):
    """
    Call Gemini for transcription (Call 2).
    Returns dict with transcription (and optionally language_code).
    Translation is handled separately in Call 3 (get_translation).
    Raises on failure — caller invokes L1 fallback.
    """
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
    result = call_gemini(payload, GEMINI_MODEL)

    if "transcription" not in result:
        raise ValueError(
            f"Gemini transcription response missing 'transcription' key. Got: {list(result.keys())}"
        )

    segments = result.get("transcription", {}).get("segments", [])
    if segments is None:
        result["transcription"]["segments"] = []

    print(f"Gemini returned {len(segments)} transcription segments")
    return result


# ── Call 3: Translation (regional only) ──────────────────────────────────────

def get_translation(segments, language_code):
    """
    Call Gemini to translate transcription segments to English (Call 3).
    Text-only call — no audio file needed. Returns {"segments": [...]} or raises.
    Non-fatal: caller saves without translation_en on failure.
    """
    segments_json = json.dumps(segments, ensure_ascii=False, indent=2)
    prompt = (
        f"You are translating a bank fraud investigation call transcript from {language_code} to English.\n\n"
        "Translate each segment to accurate, literal English that preserves the exact meaning.\n"
        "Prioritise accuracy over fluency.\n\n"
        "Rules:\n"
        "- Return the SAME number of segments as the input, in the same order\n"
        "- Each output segment must have the same speaker, start_time, end_time as the input\n"
        "- Copy audio_flag from input segment to output segment if present\n"
        "- Preserve PII masking as-is: XXXX4321 stays XXXX4321, XXXXXX5678 stays XXXXXX5678\n"
        "- Preserve banking terms as-is: UPI, NEFT, RTGS, OTP, khata, passbook, cheque\n"
        "- Return ONLY a raw JSON object. No markdown, no code blocks, no text before or after.\n\n"
        "Input segments:\n"
        f"{segments_json}\n\n"
        "Output format:\n"
        "{\n"
        '  "segments": [\n'
        '    {\n'
        '      "speaker": "analyst",\n'
        '      "text": "English translation",\n'
        '      "start_time": "00:00",\n'
        '      "end_time": "00:05"\n'
        '    }\n'
        '  ]\n'
        "}\n\n"
        "Return ONLY the raw JSON object."
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0}
    }
    result = call_gemini(payload, GEMINI_MODEL)
    if "segments" not in result:
        raise ValueError(f"Translation response missing 'segments' key. Got: {list(result.keys())}")
    return result


# ── Sarvam Transcription (Call 2 alternative) ────────────────────────────────

def sarvam_transcribe(audio_bytes, mime_type, language_code=None):
    """
    Transcribe audio using the Sarvam batch job API (sarvamai SDK).

    Returns (transcription_result, detected_language_code) where
    transcription_result has the same shape as Gemini's get_transcription():
      {"transcription": {"segments": [...]}}

    Uses saaras:v3 which handles code-mix (Hinglish / mixed-language) calls.
    Audio is written to /tmp, processed by Sarvam, output JSON downloaded
    back to /tmp, then both are cleaned up.

    Sarvam limitations vs Gemini:
    - No PII masking  (account/phone numbers appear unmasked)
    - No audio_flag annotation (requires communication_quality signals from Gemini Call 1)
    - Speaker labels are positional: SPEAKER_0 → analyst, SPEAKER_1 → customer
    """
    from sarvamai import SarvamAI  # installed in Lambda layer

    ext_map    = {"audio/mpeg": "mp3", "audio/mp4": "mp4", "audio/wav": "wav", "audio/flac": "flac"}
    ext        = ext_map.get(mime_type, "mp3")
    run_id     = uuid.uuid4().hex
    tmp_input  = f"/tmp/sarvam_in_{run_id}.{ext}"
    tmp_out    = f"/tmp/sarvam_out_{run_id}"
    os.makedirs(tmp_out, exist_ok=True)

    try:
        with open(tmp_input, "wb") as fh:
            fh.write(audio_bytes)

        client = SarvamAI(api_subscription_key=SARVAM_API_KEY)

        # Always pass "unknown" so saaras:v3 auto-detects and handles code-mix.
        # Passing a specific language code (e.g. hi-IN) locks the model to that
        # language and disables code-mix — English words get transliterated instead
        # of staying in Roman script.
        job = client.speech_to_text_job.create_job(
            model=SARVAM_STT_MODEL,
            language_code="unknown",
            with_diarization=True,
            num_speakers=2,
        )
        print(f"Sarvam job created: {job._job_id} lang=unknown model={SARVAM_STT_MODEL}")

        job.upload_files(file_paths=[tmp_input], timeout=120.0)
        job.start()
        # Leave ~60 s headroom vs Lambda timeout (Lambda max = 900 s)
        job.wait_until_complete(poll_interval=5, timeout=540)

        file_results = job.get_file_results()
        failed = file_results.get("failed", [])
        if failed:
            raise RuntimeError(
                f"Sarvam job failed for {failed[0].get('file_name')}: "
                f"{failed[0].get('error_message', 'unknown error')}"
            )

        job.download_outputs(output_dir=tmp_out)

        # SDK names the output JSON after the input filename (stem + .json)
        stem         = os.path.basename(tmp_input).rsplit(".", 1)[0]
        output_path  = os.path.join(tmp_out, f"{stem}.json")
        if not os.path.exists(output_path):
            # Fallback: take any JSON present
            jsons = [f for f in os.listdir(tmp_out) if f.endswith(".json")]
            if not jsons:
                raise RuntimeError(f"Sarvam output JSON not found in {tmp_out}")
            output_path = os.path.join(tmp_out, jsons[0])

        with open(output_path, "r", encoding="utf-8") as fh:
            sarvam_result = json.load(fh)

        detected_lang = sarvam_result.get("language_code")
        segments      = _sarvam_diarization_to_segments(sarvam_result)
        print(f"Sarvam STT: {len(segments)} segments, detected_lang={detected_lang}")
        return {"transcription": {"segments": segments}}, detected_lang

    finally:
        try:
            os.remove(tmp_input)
        except Exception:
            pass
        try:
            shutil.rmtree(tmp_out, ignore_errors=True)
        except Exception:
            pass


def _sarvam_diarization_to_segments(sarvam_result):
    """Convert Sarvam diarized_transcript entries to our segment format."""
    entries = (sarvam_result.get("diarized_transcript") or {}).get("entries", [])

    if not entries:
        # Fallback: single segment from flat transcript
        transcript = (sarvam_result.get("transcript") or "").strip()
        if not transcript:
            return []
        print("WARN:SARVAM_NO_DIARIZATION — falling back to flat transcript")
        return [{"speaker": "unknown", "text": transcript, "start_time": "00:00", "end_time": "00:00"}]

    # Log the unique speaker IDs Sarvam returned so we can verify the mapping
    seen_ids = sorted({entry.get("speaker_id", "") for entry in entries if entry.get("speaker_id")})
    print(f"Sarvam speaker_ids in output: {seen_ids}")

    segments = []
    for entry in entries:
        text = (entry.get("transcript") or "").strip()
        if not text:
            continue
        segments.append({
            "speaker":    _sarvam_speaker_label(entry.get("speaker_id", "")),
            "text":       text,
            "start_time": _seconds_to_mmss(entry.get("start_time_seconds", 0)),
            "end_time":   _seconds_to_mmss(entry.get("end_time_seconds", 0)),
        })
    return segments


def _sarvam_speaker_label(speaker_id):
    """
    Map Sarvam positional speaker IDs to analyst/customer.
    Sarvam numbers speakers in order of first appearance.
    Handles all known formats:
      '0', '1'           — bare digit strings  (saaras:v3 actual output)
      'SPEAKER_0/1'      — standard format
      'SPEAKER_00/01'    — zero-padded variant
    First speaker = analyst, second speaker = customer.
    """
    # Normalise to bare integer string: '0' or '1'
    raw = speaker_id.strip()
    if raw.upper().startswith("SPEAKER_"):
        suffix = raw[len("SPEAKER_"):]
        raw = str(int(suffix)) if suffix.isdigit() else raw

    return {"0": "analyst", "1": "customer"}.get(raw, "unknown")


def _seconds_to_mmss(seconds):
    """Convert float seconds to MM:SS timestamp string."""
    total = int(seconds or 0)
    return f"{total // 60:02d}:{total % 60:02d}"


# ── Sarvam Translation (Call 3 alternative) ──────────────────────────────────

def sarvam_translate_segments(segments, source_language_code):
    """
    Translate transcript segments to English using the Sarvam text.translate API
    (sarvamai SDK). Returns {"segments": [...]} matching the input structure.

    Each segment is translated individually. [inaudible] segments pass through unchanged.
    mayura:v1 handles formal Indian-language → English translation.
    """
    from sarvamai import SarvamAI  # installed in Lambda layer

    client     = SarvamAI(api_subscription_key=SARVAM_API_KEY)
    translated = []

    for seg in segments:
        text = (seg.get("text") or "").strip()
        if not text or text == "[inaudible]":
            translated.append(seg.copy())
            continue

        response       = client.text.translate(
            input=text,
            source_language_code=source_language_code,
            target_language_code="en-IN",
            speaker_gender="Male",
            mode="formal",
            model="mayura:v1",
            enable_preprocessing=False,
        )
        out_seg         = seg.copy()
        out_seg["text"] = response.translated_text or text
        translated.append(out_seg)

    return {"segments": translated}


# ── Language helpers ──────────────────────────────────────────────────────────

def resolve_language(language_detected):
    """
    Resolve language_code and is_regional from Call 1 language_detected dict.
    Returns (language_code, is_regional). Falls back to en-IN if unmapped.
    """
    if not language_detected:
        return "en-IN", False

    primary = language_detected.get("primary_language", "")
    language_code = map_language_to_code(primary)
    is_regional   = language_code in REGIONAL_LANGUAGE_CODES
    return language_code, is_regional


def resolve_language_from_code(raw_code):
    """
    Resolve language_code and is_regional from a BCP-47 string returned
    by Call 2 when detect_language=True.
    """
    if not raw_code:
        return "en-IN", False
    language_code = raw_code.strip()
    is_regional   = language_code in REGIONAL_LANGUAGE_CODES
    return language_code, is_regional


def map_language_to_code(primary_language):
    """Map Gemini free-text primary_language to BCP-47 code. Defaults to en-IN."""
    if not primary_language:
        return "en-IN"
    normalised = primary_language.strip().title()
    code = LANGUAGE_CODE_MAP.get(normalised)
    if code is None:
        print(f"WARN:L2B_UNMAPPED_LANGUAGE primary_language={primary_language!r} — defaulting to en-IN")
        return "en-IN"
    return code


# ── Fallback ──────────────────────────────────────────────────────────────────

def invoke_l1_fallback(bucket, key):
    """
    Invoke L1 asynchronously to start a Transcribe job.
    L1 expects a standard S3 event envelope.
    """
    print(f"Invoking L1 fallback for: {key}")
    payload = {
        "Records": [{
            "s3": {
                "bucket": {"name": bucket},
                "object": {"key": key}
            }
        }]
    }
    lambda_client.invoke(
        FunctionName=L1_FUNCTION_NAME,
        InvocationType="Event",
        Payload=json.dumps(payload).encode("utf-8")
    )
    print(f"L1 fallback invoked for: {key}")


# ── Utilities ─────────────────────────────────────────────────────────────────

def parse_audio_key(audio_key):
    """
    Extract alert_id, original_filename, and base_name from key like audio/alert123__recording.mp3.
    Returns (alert_id, original_filename, base_name).
    """
    full_name = audio_key.split("/")[-1]
    base_name = full_name.rsplit(".", 1)[0]
    if "__" in full_name:
        alert_id, original_filename = full_name.split("__", 1)
    else:
        alert_id          = base_name
        original_filename = full_name
    return alert_id, original_filename, base_name


def get_mime_type(audio_key):
    """Return MIME type from file extension."""
    ext = audio_key.lower().rsplit(".", 1)[-1]
    return {
        "mp3":  "audio/mpeg",
        "mp4":  "audio/mp4",
        "m4a":  "audio/mp4",
        "wav":  "audio/wav",
        "flac": "audio/flac",
    }.get(ext, "audio/mpeg")
