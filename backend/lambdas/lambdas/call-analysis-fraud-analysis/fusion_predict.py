"""Load LR fusion models from S3 on cold start and produce fused per-turn emotion."""
from __future__ import annotations

import io
import os
from functools import lru_cache
from typing import Any

import boto3
import joblib
import numpy as np


_s3 = boto3.client("s3", region_name=os.environ["AWS_REGION"])
_BUCKET = os.environ["S3_BUCKET"]
_FUSION_PREFIX = os.environ.get("FUSION_PREFIX", "fusion/")

EMOTIONS_10 = [
    "Frustration", "Distress", "Hostility", "Avoidance", "Shame",
    "Cooperation", "Confusion", "Relief", "Resignation", "Deception",
]


@lru_cache(maxsize=1)
def _load_all() -> dict[str, Any] | None:
    """Download + deserialise fusion artifacts once per Lambda container lifetime."""
    try:
        fused = joblib.load(io.BytesIO(_s3.get_object(
            Bucket=_BUCKET, Key=f"{_FUSION_PREFIX}model_fused.joblib"
        )["Body"].read()))
        scalers = joblib.load(io.BytesIO(_s3.get_object(
            Bucket=_BUCKET, Key=f"{_FUSION_PREFIX}scaler.joblib"
        )["Body"].read()))
    except Exception as e:
        print(f"FUSION_UNAVAILABLE reason={e}")
        return None
    return {"fused": fused, "scalers": scalers}


def fuse_turn(text_probabilities: dict[str, float], voice_features: dict[str, float]) -> dict[str, float] | None:
    """Returns fused-model probabilities dict, or None if no model is available."""
    artifacts = _load_all()
    if artifacts is None:
        return None

    text_vec = np.array([[text_probabilities.get(e, 0.0) for e in EMOTIONS_10]])  # (1, 10)
    voice_vec = np.array([[
        voice_features.get("pitch_variance", 0.0),
        voice_features.get("speech_rate", 0.0),
        voice_features.get("pause_frequency", 0.0),
        voice_features.get("voice_tremor", 0.0),
        voice_features.get("volume_shift", 0.0),
        voice_features.get("silence_fraction", 0.0),
    ]])  # (1, 6)
    fused_vec = np.hstack([text_vec, voice_vec])  # (1, 16)

    probs: dict[str, float] = {}
    fused_models = artifacts["fused"]
    scalers = artifacts["scalers"]
    for emotion, model in fused_models.items():
        scaler = scalers[emotion]["fused"]
        p = float(model.predict_proba(scaler.transform(fused_vec))[0, 1])
        probs[emotion] = p

    total = sum(probs.values()) or 1.0
    return {k: v / total for k, v in probs.items()}
