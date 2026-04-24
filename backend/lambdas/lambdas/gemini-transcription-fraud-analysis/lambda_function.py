"""EchoIQ_gemini_transcription — Gemini Flash communication_quality + transcription + translation.

Triggered by S3 ObjectCreated on audio/ prefix. Writes transcriptions/<base>.json which triggers
voice_features (S3) + dialect_demographics (EventBridge).

Calls (all via google-genai SDK, matching the dialect_demographics pattern):
  1. Gemini Flash (audio) → communication_quality
  2. Gemini Flash (audio) → transcription + diarization + language detection
  3. Gemini Flash-Lite (text) → translation to English (regional calls only)
"""
import base64
import json
import os
import time
import urllib.parse

import boto3
from google import genai
from google.genai import types
from openai import OpenAI

AWS_REGION              = os.environ["AWS_REGION"]
S3_BUCKET               = os.environ["S3_BUCKET"]
S3_INPUT_PREFIX         = os.environ["S3_INPUT_PREFIX"]
OUTPUT_PREFIX           = os.environ["OUTPUT_PREFIX"]
GEMINI_API_KEY          = os.environ["GEMINI_API_KEY"]
GEMINI_MODEL_PRO          = os.environ["GEMINI_MODEL_PRO"]
GEMINI_MODEL_FLASH        = os.environ["GEMINI_MODEL_FLASH"]
GEMINI_MODEL_FLASH_LITE   = os.environ["GEMINI_MODEL_FLASH_LITE"]
GEMINI_MODEL_FLASH_STABLE = os.environ["GEMINI_MODEL_FLASH_STABLE"]
OPENAI_API_KEY            = os.environ["OPENAI_API_KEY"]
OPENAI_MODEL_AUDIO        = os.environ["OPENAI_MODEL_AUDIO"]
OPENAI_MODEL_TEXT         = os.environ["OPENAI_MODEL_TEXT"]
OPENAI_MODEL_AUDIO_STABLE = os.environ["OPENAI_MODEL_AUDIO_STABLE"]
OPENAI_MODEL_TEXT_STABLE  = os.environ["OPENAI_MODEL_TEXT_STABLE"]
REGIONAL_LANGUAGE_CODES = os.environ.get(
    "REGIONAL_LANGUAGE_CODES", "mr-IN,ta-IN,te-IN,bn-IN,gu-IN,kn-IN,ml-IN,or-IN,pa-IN"
).split(",")
MAX_RETRIES               = int(os.environ.get("MAX_RETRIES", "3"))

SUPPORTED_EXTENSIONS = (".mp3", ".wav", ".mp4", ".m4a", ".flac")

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
_client = genai.Client(api_key=GEMINI_API_KEY)
_openai = OpenAI(api_key=OPENAI_API_KEY)

# ── Fallback tier chains (see docs/architecture.md / brainstorm 2026-04-23) ──
AUDIO_TIERS = [
    ("openai", OPENAI_MODEL_AUDIO,        2),
    ("gemini", GEMINI_MODEL_FLASH,        2),
    ("openai", OPENAI_MODEL_AUDIO_STABLE, 1),
    ("gemini", GEMINI_MODEL_FLASH_STABLE, 1),
]
TEXT_TIERS = [
    ("openai", OPENAI_MODEL_TEXT,        2),
    ("gemini", GEMINI_MODEL_FLASH_LITE,  2),
    ("openai", OPENAI_MODEL_TEXT_STABLE, 1),
]


# ── Entry point ───────────────────────────────────────────────────────────────

def lambda_handler(event, context):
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

    ext = key.rsplit(".", 1)[-1]
    local = f"/tmp/{base_name}.{ext}"
    s3.download_file(bucket, key, local)

    uploaded = None
    try:
        uploaded = _client.files.upload(file=local)
        _wait_active(uploaded.name)
        print(f"Gemini file ready: {uploaded.name}")

        communication_quality = None
        language_detected     = None
        try:
            communication_quality = get_communication_quality(uploaded, local, ext)
            if communication_quality:
                language_detected = communication_quality.get("language_detected")
        except Exception as e:
            print(f"METRIC:SIGNAL_FAILURE key={key} error={str(e)}")

        language_code, is_regional = resolve_language(language_detected)
        detect_language_in_prompt  = language_detected is None

        transcription_result = get_transcription(
            uploaded, local, ext, communication_quality, detect_language_in_prompt
        )
        if detect_language_in_prompt and "language_code" in transcription_result:
            raw_lang = transcription_result.pop("language_code", None)
            language_code, is_regional = resolve_language_from_code(raw_lang)

        segments = transcription_result.get("transcription", {}).get("segments", [])

        if not segments:
            print(f"WARN:EMPTY_SEGMENTS key={key} — collections prompt returned no segments, retrying with generic prompt")
            transcription_result = get_transcription_generic(uploaded, local, ext)
            segments = transcription_result.get("transcription", {}).get("segments", [])
            if "language_code" in transcription_result:
                raw_lang = transcription_result.pop("language_code", None)
                language_code, is_regional = resolve_language_from_code(raw_lang)

        if not segments:
            print(f"WARN:TRULY_EMPTY key={key} — generic prompt also returned no segments, leaving untagged for retry")
            return

        total_duration = segments[-1]["end_time"] if segments else "00:00"
        speakers       = {seg["speaker"] for seg in segments}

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
        if uploaded is not None:
            try:
                _client.files.delete(name=uploaded.name)
            except Exception:
                pass
        try:
            os.remove(local)
        except Exception:
            pass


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


# ── Gemini SDK helpers ────────────────────────────────────────────────────────

def _wait_active(file_name, max_polls=20, interval=3):
    for attempt in range(max_polls):
        refreshed = _client.files.get(name=file_name)
        state = refreshed.state.name
        if state == "ACTIVE":
            return
        if state == "FAILED":
            raise RuntimeError(f"Gemini file {file_name} entered FAILED state")
        print(f"Gemini file state={state}, polling ({attempt + 1}/{max_polls})...")
        time.sleep(interval)
    raise RuntimeError(f"Gemini file {file_name} did not become ACTIVE after {max_polls} polls")


def _call_llm(tiers, prompt, file_obj=None, local_path=None, audio_format=None):
    """Walk through tier list until one succeeds. Returns parsed JSON dict.

    tiers:        list of (provider, model, attempts) tuples.
    prompt:       text prompt (same body works for both Gemini and OpenAI).
    file_obj:     Gemini uploaded file (required for audio calls on Gemini tier).
    local_path:   path to audio on /tmp (required for audio calls on OpenAI tier).
    audio_format: "mp3" / "wav" / etc. (required for audio calls on OpenAI tier).
    """
    last_err = None
    for provider, model, attempts in tiers:
        for attempt in range(1, attempts + 1):
            try:
                if provider == "gemini":
                    contents = [file_obj, prompt] if file_obj is not None else [prompt]
                    resp = _client.models.generate_content(
                        model=model,
                        contents=contents,
                        config=types.GenerateContentConfig(temperature=0),
                    )
                    text = (resp.text or "").strip()
                else:  # openai
                    if local_path:
                        audio_b64 = base64.b64encode(open(local_path, "rb").read()).decode()
                        messages = [{
                            "role": "user",
                            "content": [
                                {"type": "input_audio", "input_audio": {"data": audio_b64, "format": audio_format}},
                                {"type": "text", "text": prompt},
                            ],
                        }]
                        resp = _openai.chat.completions.create(
                            model=model,
                            modalities=["text"],
                            messages=messages,
                        )
                    else:
                        resp = _openai.chat.completions.create(
                            model=model,
                            messages=[{"role": "user", "content": prompt}],
                            response_format={"type": "json_object"},
                        )
                    text = (resp.choices[0].message.content or "").strip()
                result = _strip_and_parse(text)
                print(f"LLM_SUCCESS provider={provider} model={model} attempt={attempt}")
                return result
            except Exception as e:
                last_err = e
                print(f"LLM_ERROR provider={provider} model={model} attempt={attempt}/{attempts} error={str(e)[:300]}")
                if attempt < attempts:
                    wait = 10 * attempt if provider == "openai" else 20 * attempt
                    time.sleep(wait)
        print(f"LLM_TIER_EXHAUSTED provider={provider} model={model}")
    raise RuntimeError(f"All tiers exhausted. last_err={last_err}")


def _strip_and_parse(text):
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    text = text.strip()
    if text.startswith("{"):
        return json.loads(text)
    start, end = text.find("{"), text.rfind("}") + 1
    if start != -1 and end > start:
        return json.loads(text[start:end])
    raise ValueError(f"Could not parse Gemini response as JSON. Preview: {text[:300]}")


# ── Call 1: Audio Signals (collections framing) ──────────────────────────────

def get_communication_quality(file_obj, local_path, audio_format):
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
    return _call_llm(AUDIO_TIERS, prompt, file_obj=file_obj, local_path=local_path, audio_format=audio_format)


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


def get_transcription(file_obj, local_path, audio_format, communication_quality, detect_language):
    prompt = build_transcription_prompt(communication_quality, detect_language)
    result = _call_llm(AUDIO_TIERS, prompt, file_obj=file_obj, local_path=local_path, audio_format=audio_format)

    if "transcription" not in result:
        raise ValueError(
            f"Gemini transcription response missing 'transcription' key. Got: {list(result.keys())}"
        )

    segments = result.get("transcription", {}).get("segments", [])
    if segments is None:
        result["transcription"]["segments"] = []

    print(f"Gemini returned {len(segments)} transcription segments")
    return result


# ── Call 2b: Generic transcription fallback (non-collections audio) ───────────

def get_transcription_generic(file_obj, local_path, audio_format):
    """Fallback when the collections-framed prompt returns empty segments.
    Uses a neutral prompt with no assumed speaker roles so interview/test audio works too.
    """
    prompt = (
        "Transcribe every spoken turn in this audio recording.\n\n"
        "Rules:\n"
        "- Each continuous speaker turn = one segment.\n"
        "- Timestamps in MM:SS format.\n"
        "- Label speakers as Speaker1, Speaker2, etc. consistently throughout.\n"
        "- Inaudible sections → [inaudible].\n"
        "- Preserve the original script (Devanagari, Tamil, etc.) — do NOT transliterate.\n"
        "- If only one speaker is present, use Speaker1 for all turns.\n"
        "- Include language_code as BCP-47 (en-IN, hi-IN, mr-IN, ta-IN, te-IN, bn-IN, gu-IN, kn-IN, ml-IN, or-IN, pa-IN).\n\n"
        "Return ONLY a raw JSON object. No markdown.\n"
        "{\n"
        '  "language_code": "hi-IN",\n'
        '  "transcription": {\n'
        '    "segments": [\n'
        '      {"speaker": "Speaker1", "text": "...", "start_time": "00:00", "end_time": "00:05"}\n'
        '    ]\n'
        '  }\n'
        "}\n\n"
        "Return ONLY the raw JSON object."
    )
    result = _call_llm(AUDIO_TIERS, prompt, file_obj=file_obj, local_path=local_path, audio_format=audio_format)
    if "transcription" not in result:
        result = {"transcription": {"segments": []}}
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
    result = _call_llm(TEXT_TIERS, prompt)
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
