import os
import json
import time
import logging
from typing import Dict, Any
from google import genai
from google.genai import types

# ===== CONFIG =====
API_KEY = "REDACTED_GEMINI_API_KEY"
AUDIO_FOLDER = r"C:\Users\HP\Desktop\post-call-analytics\dialect\audio_files_dialect"
OUTPUT_FILE = "results.json"
LOG_FILE = "app.log"

MODELS = [
    "gemini-2.5-flash",
    "gemini-2.5-pro",
]

MAX_RETRIES = 3
RETRY_DELAY = 3

PROMPT = """
You are analyzing an audio recording of an Indian speaker.

Return STRICT JSON only. Do NOT wrap in markdown.

{
  "audioClarity": "clear | moderate | poor",
  "estimatedDialect": "specific dialect group OR null",
  "region": "North India | South India | East India | West India",
  "confidence": "low | medium | high",
  "dialectMarkers": [],
  "notes": ""
}
"""

# ===== LOGGING =====
logging.basicConfig(
    filename=LOG_FILE,
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

client = genai.Client(api_key=API_KEY)

results = []

# ===== FILE SELECTION =====
all_files = [
    f for f in os.listdir(AUDIO_FOLDER)
    if f.lower().endswith((".wav", ".mp3", ".m4a"))
]

print("\nAvailable audio files:\n")
for idx, f in enumerate(all_files):
    print(f"{idx + 1}. {f}")

choice = input("\nEnter file numbers (comma separated) OR 'all': ").strip()

if choice.lower() == "all":
    selected_files = all_files
else:
    indices = [int(x.strip()) - 1 for x in choice.split(",") if x.strip().isdigit()]
    selected_files = [all_files[i] for i in indices if 0 <= i < len(all_files)]

print(f"\nSelected files: {selected_files}\n")

# ===== HELPERS =====
def clean_json(text: str) -> str:
    if not text:
        return ""

    text = text.strip()

    if text.startswith("```"):
        parts = text.split("```")
        if len(parts) >= 2:
            text = parts[1]
        text = text.replace("json", "", 1).strip()

    return text


def call_model_with_retry(model: str, audio_bytes: bytes, mime: str):
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = client.models.generate_content(
                model=model,
                contents=[
                    PROMPT,
                    types.Part.from_bytes(data=audio_bytes, mime_type=mime)
                ]
            )

            text_output = response.text if response.text else ""
            return True, text_output

        except Exception as e:
            logging.error(f"{model} attempt {attempt} failed: {str(e)}")

            if attempt < MAX_RETRIES:
                time.sleep(RETRY_DELAY)
            else:
                return False, str(e)


def get_consensus(model_outputs: Dict[str, Any]) -> str:
    if not isinstance(model_outputs, dict):
        return "unknown"

    regions = []

    for m in model_outputs.values():
        if isinstance(m, dict) and "region" in m:
            regions.append(m["region"])

    if not regions:
        return "unknown"

    return max(set(regions), key=regions.count)


# ===== MAIN PROCESS =====
for file_name in selected_files:
    print(f"Processing: {file_name}")

    path = os.path.join(AUDIO_FOLDER, file_name)

    try:
        with open(path, "rb") as f:
            audio_bytes = f.read()

        mime = "audio/wav"
        if file_name.endswith(".mp3"):
            mime = "audio/mpeg"
        elif file_name.endswith(".m4a"):
            mime = "audio/mp4"

        file_result: Dict[str, Any] = {
            "file": file_name,
            "models": {},
            "consensus_region": None
        }

        for model in MODELS:
            logging.info(f"Trying {model} for {file_name}")

            success, output = call_model_with_retry(model, audio_bytes, mime)

            if success:
                cleaned = clean_json(output)

                try:
                    parsed = json.loads(cleaned)
                    file_result["models"][model] = parsed
                    logging.info(f"{model} success for {file_name}")
                except json.JSONDecodeError:
                    file_result["models"][model] = {
                        "error": "Invalid JSON",
                        "raw_output": output
                    }
                    logging.error(f"{model} JSON parse failed for {file_name}")
            else:
                file_result["models"][model] = {
                    "error": output
                }

        file_result["consensus_region"] = get_consensus(
            file_result.get("models", {})
        )

        results.append(file_result)

    except Exception as e:
        logging.critical(f"Fatal error for {file_name}: {str(e)}")
        results.append({
            "file": file_name,
            "error": str(e)
        })

# ===== SAVE =====
with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
    json.dump(results, f, indent=2, ensure_ascii=False)

print("\nDone. Check results.json and app.log")