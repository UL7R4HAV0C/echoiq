"""EchoIQ_voice_features — librosa preprocessing + 6-feature extraction per borrower turn.

Triggered by S3 ObjectCreated on transcriptions/. Downloads matching audio from audio/ prefix,
resamples 8→16 kHz, normalises, denoises, runs VAD, extracts per-turn features, writes JSON to voice_features/.
"""
from __future__ import annotations

import os

# Force numba/llvmlite caches into /tmp (Lambda's only writable FS) — must run before librosa import.
os.environ.setdefault("NUMBA_CACHE_DIR", "/tmp/numba_cache")
os.environ.setdefault("MPLCONFIGDIR", "/tmp/mpl_cache")

import json
import urllib.parse

import boto3
import numpy as np
import soundfile as sf
import webrtcvad

# Lazy-import librosa + noisereduce inside the handler — their import takes 4-8s, which blows
# Lambda's 10s INIT ceiling. Deferring keeps cold-start under budget; first real invocation pays
# the cost but then the warm container reuses the imports.
_librosa = None
_nr = None

def _lazy_imports():
    global _librosa, _nr
    if _librosa is None:
        import librosa as _l
        import noisereduce as _n
        _librosa = _l
        _nr = _n
    return _librosa, _nr

AWS_REGION          = os.environ["AWS_REGION"]
S3_BUCKET           = os.environ["S3_BUCKET"]
AUDIO_PREFIX        = os.environ["AUDIO_PREFIX"]               # audio/
TRX_PREFIX          = os.environ["TRX_PREFIX"]                 # transcriptions/
OUTPUT_PREFIX       = os.environ["OUTPUT_PREFIX"]              # voice_features/
CLEANED_AUDIO_PREFIX = os.environ.get("CLEANED_AUDIO_PREFIX", "audio_cleaned/")
TARGET_SR           = int(os.environ.get("TARGET_SR", "16000"))

s3 = boto3.client("s3", region_name=AWS_REGION)


def lambda_handler(event, context):
    for record in event.get("Records", []):
        key = urllib.parse.unquote_plus(record["s3"]["object"]["key"])
        if not key.startswith(TRX_PREFIX) or not key.endswith(".json"):
            continue
        try:
            process_file(key)
        except Exception as e:
            print(f"ERROR key={key} error={e}")
            raise
    return {"statusCode": 200}


def _base_name(key: str) -> str:
    return key.split("/")[-1].rsplit(".", 1)[0]


def process_file(trx_key: str) -> None:
    base = _base_name(trx_key)
    output_key = f"{OUTPUT_PREFIX}{base}.json"

    try:
        s3.head_object(Bucket=S3_BUCKET, Key=output_key)
        print(f"SKIP:ALREADY_DONE {output_key}")
        return
    except s3.exceptions.ClientError:
        pass

    trx_body = s3.get_object(Bucket=S3_BUCKET, Key=trx_key)["Body"].read()
    trx = json.loads(trx_body)
    segments = trx.get("transcription", {}).get("segments", [])
    if not segments:
        print(f"SKIP:NO_SEGMENTS {trx_key}")
        return

    audio_key = _find_audio_key(base)
    if not audio_key:
        print(f"SKIP:NO_AUDIO base={base}")
        return

    ext = audio_key.rsplit(".", 1)[-1]
    local = f"/tmp/{base}.{ext}"
    s3.download_file(S3_BUCKET, audio_key, local)

    librosa, nr = _lazy_imports()
    y_raw, sr_raw = librosa.load(local, sr=None, mono=True)
    y, _ = librosa.load(local, sr=TARGET_SR, mono=True)
    y = librosa.util.normalize(y)
    noise_clip = y[: TARGET_SR // 2] if len(y) > TARGET_SR // 2 else y
    y = nr.reduce_noise(y=y, sr=TARGET_SR, y_noise=noise_clip, prop_decrease=0.75)

    excerpt_s = min(2.0, len(y_raw) / sr_raw)
    pre = y_raw[: int(sr_raw * excerpt_s)]
    post = y[: int(TARGET_SR * excerpt_s)]
    proof = {
        "pre_rms": float(np.sqrt(np.mean(pre.astype(np.float64) ** 2))) if len(pre) else 0.0,
        "post_rms": float(np.sqrt(np.mean(post.astype(np.float64) ** 2))) if len(post) else 0.0,
        "sample_rate_raw": int(sr_raw),
        "sample_rate_clean": TARGET_SR,
    }

    # Persist the cleaned 16kHz waveform as WAV so the frontend can play it alongside the original.
    cleaned_local = f"/tmp/{base}_cleaned.wav"
    sf.write(cleaned_local, y, TARGET_SR, subtype="PCM_16")
    cleaned_key = f"{CLEANED_AUDIO_PREFIX}{base}.wav"
    s3.upload_file(cleaned_local, S3_BUCKET, cleaned_key, ExtraArgs={"ContentType": "audio/wav"})
    print(f"SAVED cleaned audio → s3://{S3_BUCKET}/{cleaned_key}")
    try:
        os.remove(cleaned_local)
    except Exception:
        pass

    # turn_index is the borrower-turn index (0..N-1), matching call_analysis analysis.turns[].turn_index.
    vad = webrtcvad.Vad(2)
    features = []
    borrower_turn_index = 0
    for seg in segments:
        if seg.get("speaker") != "Borrower":
            continue
        chunk = _slice_turn(y, TARGET_SR, seg["start_time"], seg["end_time"])
        feat = _extract_features(chunk, TARGET_SR, vad)
        features.append({
            "turn_index":  borrower_turn_index,
            "start_time":  seg["start_time"],
            "end_time":    seg["end_time"],
            **feat,
        })
        borrower_turn_index += 1

    out = {
        "alert_id": trx.get("alert_id", base),
        "file_name": trx.get("file_name", base),
        "preprocessing_proof": proof,
        "per_turn_features": features,
    }
    s3.put_object(
        Bucket=S3_BUCKET, Key=output_key,
        Body=json.dumps(out, ensure_ascii=False, indent=2).encode("utf-8"),
        ContentType="application/json",
    )
    print(f"SAVED {output_key} turns={len(features)}")

    try:
        os.remove(local)
    except Exception:
        pass


def _find_audio_key(base: str) -> str | None:
    resp = s3.list_objects_v2(Bucket=S3_BUCKET, Prefix=f"{AUDIO_PREFIX}{base}")
    for obj in resp.get("Contents", []):
        if obj["Key"].lower().endswith((".mp3", ".wav", ".m4a", ".mp4", ".flac")):
            return obj["Key"]
    return None


def _mmss_to_seconds(ts: str) -> float:
    parts = ts.split(":")
    return int(parts[0]) * 60 + float(parts[1])


def _slice_turn(y: np.ndarray, sr: int, start: str, end: str) -> np.ndarray:
    s = max(0, int(_mmss_to_seconds(start) * sr))
    e = min(len(y), int(_mmss_to_seconds(end) * sr))
    return y[s:e]


def _extract_features(y: np.ndarray, sr: int, vad: webrtcvad.Vad) -> dict:
    if len(y) < sr // 4:
        return {"pitch_variance": 0.0, "speech_rate": 0.0, "pause_frequency": 0.0,
                "voice_tremor": 0.0, "volume_shift": 0.0, "silence_fraction": 1.0}

    librosa, _ = _lazy_imports()
    duration_s = len(y) / sr

    f0 = librosa.yin(y, fmin=50, fmax=500, sr=sr)
    f0_valid = f0[~np.isnan(f0) & (f0 > 0)]
    pitch_variance = float(np.std(f0_valid)) if len(f0_valid) > 1 else 0.0
    if len(f0_valid) > 2:
        periods = 1.0 / f0_valid
        voice_tremor = float(np.mean(np.abs(np.diff(periods)) / periods[:-1]))
    else:
        voice_tremor = 0.0

    onsets = librosa.onset.onset_detect(y=y, sr=sr, units="time")
    speech_rate = float(len(onsets) / duration_s) if duration_s > 0 else 0.0

    rms = librosa.feature.rms(y=y, frame_length=1024, hop_length=512)[0]
    volume_shift = float(np.std(rms))

    frame_len_samples = int(sr * 0.02)
    pcm16 = (y * 32767).astype(np.int16).tobytes()
    n_frames = len(pcm16) // (frame_len_samples * 2)
    mask = np.zeros(n_frames, dtype=bool)
    for fi in range(n_frames):
        frame = pcm16[fi * frame_len_samples * 2: (fi + 1) * frame_len_samples * 2]
        mask[fi] = vad.is_speech(frame, sr)

    silent_runs = 0
    run_len = 0
    for f in mask:
        if not f:
            run_len += 1
        else:
            if run_len >= 15:  # 300ms
                silent_runs += 1
            run_len = 0
    if run_len >= 15:
        silent_runs += 1
    pause_frequency = float(silent_runs / duration_s) if duration_s > 0 else 0.0
    silence_fraction = float(np.mean(~mask)) if len(mask) else 1.0

    return {
        "pitch_variance": pitch_variance,
        "speech_rate": speech_rate,
        "pause_frequency": pause_frequency,
        "voice_tremor": voice_tremor,
        "volume_shift": volume_shift,
        "silence_fraction": silence_fraction,
    }
