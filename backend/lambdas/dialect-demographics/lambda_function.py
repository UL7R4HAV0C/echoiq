"""EchoIQ_dialect_demographics — Gemini Pro + Flash dual-model consensus for dialect + demographics.

Triggered by S3 ObjectCreated on transcriptions/. Reads the matching audio from audio/, calls Gemini
Pro and Flash in sequence, computes consensus, writes JSON to dialect_demographics/.
"""
from __future__ import annotations

import base64
import json
import os
import tempfile
import time
import urllib.parse
from collections import Counter

import boto3
from google import genai
from google.genai import types
from openai import OpenAI

AWS_REGION          = os.environ["AWS_REGION"]
S3_BUCKET           = os.environ["S3_BUCKET"]
AUDIO_PREFIX        = os.environ["AUDIO_PREFIX"]
TRX_PREFIX          = os.environ["TRX_PREFIX"]
OUTPUT_PREFIX       = os.environ["OUTPUT_PREFIX"]
GEMINI_API_KEY            = os.environ["GEMINI_API_KEY"]
GEMINI_MODEL_PRO          = os.environ["GEMINI_MODEL_PRO"]
GEMINI_MODEL_FLASH        = os.environ["GEMINI_MODEL_FLASH"]
GEMINI_MODEL_PRO_STABLE   = os.environ["GEMINI_MODEL_PRO_STABLE"]
GEMINI_MODEL_FLASH_STABLE = os.environ["GEMINI_MODEL_FLASH_STABLE"]
OPENAI_API_KEY            = os.environ["OPENAI_API_KEY"]
OPENAI_MODEL_AUDIO        = os.environ["OPENAI_MODEL_AUDIO"]
OPENAI_MODEL_AUDIO_STABLE = os.environ["OPENAI_MODEL_AUDIO_STABLE"]
MAX_RETRIES               = int(os.environ.get("MAX_RETRIES", "3"))

s3 = boto3.client("s3", region_name=AWS_REGION)
_client = genai.Client(api_key=GEMINI_API_KEY)
_openai = OpenAI(api_key=OPENAI_API_KEY)


def _audio_tiers(gemini_primary: str, gemini_stable: str) -> list:
    """Build a 4-tier audio fallback chain. OpenAI first, Gemini as fallback."""
    return [
        ("openai", OPENAI_MODEL_AUDIO,        2),
        ("gemini", gemini_primary,            2),
        ("openai", OPENAI_MODEL_AUDIO_STABLE, 1),
        ("gemini", gemini_stable,             1),
    ]


DIALECT_GROUPS = [
    "Hindi_UP_Bihar", "Hindi_Rajasthan_MP", "Hindi_Delhi_NCR",
    "Tamil_influenced", "Telugu_influenced", "Bengali_influenced",
    "Marathi_influenced", "Gujarati_influenced", "Kannada_influenced",
    "unknown",
]

DISCLAIMER = (
    "Probabilistic agent guidance only — not a factual determination, "
    "never a basis for differential borrower treatment."
)


def build_prompt() -> str:
    groups = " | ".join(DIALECT_GROUPS)
    return f"""You are analysing an Indian debt-collections call recording.

Return TWO things about the BORROWER (not the agent).

---

## CRITICAL RULE — classify on SPEECH only, never on location mentions

A borrower may say "main Mumbai mein rehta hoon" (I live in Mumbai) or mention any city, state, or address.
IGNORE all of this. People migrate, relocate, and work far from their origins.
Your classification must be based ENTIRELY on how the borrower's speech sounds — phonetics, prosody, consonant articulation, vowel quality — NOT on any place name or self-reported location they mention.

---

## Dialect classification
Pick one of: {groups}

Use ONLY these acoustic and phonetic signals to classify — listen carefully to each:

| Group | Phonetic signals to listen for |
|---|---|
| Hindi_UP_Bihar | Strong retroflex consonants (ट, ड, ण); Bhojpuri-style verb endings (-ta, -is); nasalised vowels; "हs" or "बा" particles; slower deliberate cadence |
| Hindi_Rajasthan_MP | Marwari/Malwi vowel lengthening; distinctive /ɛ/ → /a/ substitution; "थारो/म्हारो" style possessives; soft palatal fricatives |
| Hindi_Delhi_NCR | Dense English code-switching mid-sentence; fast clipped pace; reduced aspiration on stops; "yaar", "bhai", "matlab" filler words; flat prosody |
| Tamil_influenced | Alveolar /t/ and /n/ (not retroflex); strong SOV word order bleeding into Hindi; distinctive syllable-timed rhythm; retroflex /ɭ/ and /ɻ/ in native words |
| Telugu_influenced | Vowel-final consonant clusters; deliberate pacing with vowel elongation before stops; formal register; geminate consonants |
| Bengali_influenced | Soft unaspirated stops (no strong /kh/ /gh/); rising intonation at turn ends; /v/ → /b/ substitution; nasal vowel harmony |
| Marathi_influenced | Final-schwa deletion; nasal vowels; fast staccato cadence; Mumbai Hindi particles ("kay", "na", "re"); /ɭ/ retroflex lateral |
| Gujarati_influenced | Soft breathy voice quality; distinctive /ɛ/ vowels; polite particle "ne/na" after verbs; mid-sentence pitch drop |
| Kannada_influenced | Distinct stress on first syllable; formal honorific endings; /ɭ/ lateral retroflex; deliberate inter-word pauses |
| unknown | Accent is unclear, too short, or signals are contradictory across dimensions |

Each `dialect_markers` entry must name a specific phonetic or prosodic feature you actually heard — e.g. "retroflex /ɳ/ on 'nahi'", "vowel elongation before stops", "Bhojpuri -ta verb ending". Never list a location or city name as a marker.

---

## Demographic inference — all 5 dims, each with confidence + disclaimer
Every dimension MUST include `value`, `confidence` (low | medium | high), and `confidence_note`.
The confidence_note MUST be exactly:
"{DISCLAIMER}"

Dimensions:
- age_bracket:    18-25 | 26-35 | 36-50 | 50+
- gender:         Male | Female | Uncertain
- education:      Primary | Secondary | Graduate | Post-graduate
- urban_rural:    Urban | Semi-urban | Rural
- region:         Infer state of linguistic origin from accent — NOT from any mentioned address or city. If unclear, use "unknown" with low confidence.

---

## Output — raw JSON only, no markdown

{{
  "dialect": {{
    "dialect_group": "Hindi_UP_Bihar",
    "confidence": "medium",
    "dialect_markers": ["list of specific phonetic/prosodic features heard"],
    "notes": "brief free-text notes on the acoustic evidence"
  }},
  "demographics": {{
    "age_bracket":  {{"value": "36-50",     "confidence": "medium", "confidence_note": "{DISCLAIMER}"}},
    "gender":       {{"value": "Male",      "confidence": "high",   "confidence_note": "{DISCLAIMER}"}},
    "education":    {{"value": "Secondary", "confidence": "low",    "confidence_note": "{DISCLAIMER}"}},
    "urban_rural":  {{"value": "Semi-urban","confidence": "medium", "confidence_note": "{DISCLAIMER}"}},
    "region":       {{"value": "Bihar",     "confidence": "medium", "confidence_note": "{DISCLAIMER}"}}
  }}
}}
"""


def lambda_handler(event, context):
    print("Received event:", json.dumps(event))
    keys = _extract_keys(event)
    if not keys:
        print("SKIP:NO_KEYS_IN_EVENT")
        return {"statusCode": 200}
    for key in keys:
        if not key.startswith(TRX_PREFIX) or not key.endswith(".json"):
            print(f"SKIP key={key} — not a transcription JSON")
            continue
        try:
            process_file(key)
        except Exception as e:
            print(f"ERROR key={key} error={e}")
            raise
    return {"statusCode": 200}


def _extract_keys(event):
    """Handle both S3-direct and EventBridge S3 event shapes."""
    keys = []
    for record in event.get("Records", []):
        k = record.get("s3", {}).get("object", {}).get("key")
        if k:
            keys.append(urllib.parse.unquote_plus(k))
    detail = event.get("detail") or {}
    k = detail.get("object", {}).get("key")
    if k:
        keys.append(urllib.parse.unquote_plus(k))
    return keys


def _base_name(key: str) -> str:
    return key.split("/")[-1].rsplit(".", 1)[0]


def process_file(trx_key: str) -> None:
    base = _base_name(trx_key)
    output_key = f"{OUTPUT_PREFIX}{base}.json"

    try:
        s3.head_object(Bucket=S3_BUCKET, Key=output_key)
        return
    except s3.exceptions.ClientError:
        pass

    audio_key = _find_audio_key(base)
    if not audio_key:
        print(f"SKIP:NO_AUDIO base={base}")
        return

    ext = audio_key.rsplit(".", 1)[-1]
    local = f"/tmp/{base}.{ext}"
    s3.download_file(S3_BUCKET, audio_key, local)

    uploaded = _client.files.upload(file=local)
    for _ in range(20):
        refreshed = _client.files.get(name=uploaded.name)
        if refreshed.state.name == "ACTIVE":
            break
        if refreshed.state.name == "FAILED":
            raise RuntimeError("Gemini file upload FAILED")
        time.sleep(2)

    prompt = build_prompt()

    try:
        flash_tiers = _audio_tiers(GEMINI_MODEL_FLASH, GEMINI_MODEL_FLASH_STABLE)
        pro_tiers   = _audio_tiers(GEMINI_MODEL_PRO, GEMINI_MODEL_PRO_STABLE)
        flash_out = _call_llm(flash_tiers, prompt, uploaded, local, ext)
        pro_out   = _call_llm(pro_tiers, prompt, uploaded, local, ext)
    finally:
        try:
            _client.files.delete(name=uploaded.name)
        except Exception:
            pass
        try:
            os.remove(local)
        except Exception:
            pass

    consensus = _consensus(flash_out, pro_out)

    s3.put_object(
        Bucket=S3_BUCKET, Key=output_key,
        Body=json.dumps(consensus, ensure_ascii=False, indent=2).encode("utf-8"),
        ContentType="application/json",
    )
    print(f"SAVED {output_key}")


def _find_audio_key(base: str) -> str | None:
    resp = s3.list_objects_v2(Bucket=S3_BUCKET, Prefix=f"{AUDIO_PREFIX}{base}")
    for obj in resp.get("Contents", []):
        if obj["Key"].lower().endswith((".mp3", ".wav", ".m4a", ".mp4", ".flac")):
            return obj["Key"]
    return None


def _call_llm(tiers: list, prompt: str, file_obj, local_path: str, audio_format: str) -> dict:
    """Walk tier list (provider, model, attempts) until success."""
    last_err: Exception | None = None
    for provider, model, attempts in tiers:
        for attempt in range(1, attempts + 1):
            try:
                if provider == "gemini":
                    resp = _client.models.generate_content(
                        model=model,
                        contents=[file_obj, prompt],
                        config=types.GenerateContentConfig(temperature=0),
                    )
                    text = (resp.text or "").strip()
                else:  # openai
                    audio_b64 = base64.b64encode(open(local_path, "rb").read()).decode()
                    resp = _openai.chat.completions.create(
                        model=model,
                        modalities=["text"],
                        messages=[{
                            "role": "user",
                            "content": [
                                {"type": "input_audio", "input_audio": {"data": audio_b64, "format": audio_format}},
                                {"type": "text", "text": prompt},
                            ],
                        }],
                    )
                    text = (resp.choices[0].message.content or "").strip()
                result = _strip_and_parse(text)
                print(f"LLM_SUCCESS provider={provider} model={model} attempt={attempt}")
                return result
            except Exception as e:
                last_err = e
                print(f"LLM_ERROR provider={provider} model={model} attempt={attempt}/{attempts} error={str(e)[:300]}")
                if attempt < attempts:
                    wait = 5 * attempt if provider == "gemini" else 10 * attempt
                    time.sleep(wait)
        print(f"LLM_TIER_EXHAUSTED provider={provider} model={model}")
    raise RuntimeError(f"All tiers exhausted. last_err={last_err}")


def _strip_and_parse(text: str) -> dict:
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
    raise ValueError(f"Cannot parse Gemini output: {text[:300]}")


def _consensus(a: dict, b: dict) -> dict:
    da, db = a.get("dialect", {}), b.get("dialect", {})
    groups = [g for g in [da.get("dialect_group"), db.get("dialect_group")] if g]
    winner = Counter(groups).most_common(1)
    dialect_group = winner[0][0] if winner else "unknown"
    markers = sorted({*(da.get("dialect_markers") or []), *(db.get("dialect_markers") or [])})
    conf_rank = {"low": 0, "medium": 1, "high": 2}
    confs = sorted([da.get("confidence", "low"), db.get("confidence", "low")], key=lambda c: conf_rank.get(c, 0))
    avg_conf = confs[len(confs) // 2]

    demo_b = b.get("demographics", {})
    demo_a = a.get("demographics", {})
    demographics = {}
    for dim in ("age_bracket", "gender", "education", "urban_rural", "region"):
        demographics[dim] = demo_b.get(dim) or demo_a.get(dim) or {
            "value": "unknown", "confidence": "low", "confidence_note": DISCLAIMER,
        }

    return {
        "dialect": {
            "dialect_group": dialect_group,
            "confidence": avg_conf,
            "dialect_markers": markers,
            "notes": " / ".join(n for n in [da.get("notes"), db.get("notes")] if n),
        },
        "demographics": demographics,
    }
