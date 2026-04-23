"""List OpenAI models available to your key. Flags audio-capable ones.

Reads OPENAI_API_KEY from backend/.env.

Run from repo root (PowerShell):
  python backend/lambdas/scripts/list_openai_models.py

Output:
  ── Audio-capable models (use for OPENAI_MODEL_AUDIO) ──
  gpt-4o-audio-preview
  gpt-4o-audio-preview-2024-12-17
  ...

  ── Text-only chat models (use for OPENAI_MODEL_TEXT) ──
  gpt-4o
  gpt-4o-mini
  gpt-4.1
  ...
"""
import json
import os
import sys
import urllib.request
from pathlib import Path


def _load_env():
    env_file = Path(__file__).resolve().parent.parent.parent / ".env"
    if not env_file.exists():
        print(f"ERROR: {env_file} not found")
        sys.exit(1)
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()

KEY = os.environ.get("OPENAI_API_KEY", "").strip()
if not KEY:
    print("ERROR: OPENAI_API_KEY is empty in backend/.env. Paste your key first.")
    sys.exit(1)

req = urllib.request.Request(
    "https://api.openai.com/v1/models",
    headers={"Authorization": f"Bearer {KEY}"},
)
with urllib.request.urlopen(req, timeout=30) as resp:
    data = json.loads(resp.read().decode("utf-8"))

ids = sorted(m["id"] for m in data.get("data", []))

# Heuristic classifiers — based on current naming conventions.
def is_audio(mid: str) -> bool:
    return "audio" in mid or "realtime" in mid

def is_embedding(mid: str) -> bool:
    return "embedding" in mid or "text-embedding" in mid

def is_image(mid: str) -> bool:
    return "dall-e" in mid or "image" in mid

def is_tts(mid: str) -> bool:
    return mid.startswith("tts") or "whisper" in mid

def is_moderation(mid: str) -> bool:
    return "moderation" in mid

def is_chat(mid: str) -> bool:
    return (
        (mid.startswith("gpt-") or mid.startswith("o1") or mid.startswith("o3") or mid.startswith("o4") or mid.startswith("chatgpt"))
        and not is_audio(mid) and not is_embedding(mid) and not is_image(mid) and not is_tts(mid) and not is_moderation(mid)
    )

audio = [m for m in ids if is_audio(m) and "realtime" not in m]   # exclude realtime (streaming, not batch)
realtime = [m for m in ids if "realtime" in m]
chat = [m for m in ids if is_chat(m)]
other = [m for m in ids if m not in audio + realtime + chat]

def _print(title: str, lst: list[str]) -> None:
    print(f"\n── {title} ({len(lst)}) ──")
    for m in lst:
        print(f"  {m}")

_print("Audio-capable non-realtime (use for OPENAI_MODEL_AUDIO)", audio)
_print("Realtime audio (streaming — not for batch Lambda)", realtime)
_print("Text chat models (use for OPENAI_MODEL_TEXT)", chat)
_print("Other (embedding / image / tts / moderation / whisper)", other)

print("\nTotal:", len(ids))
