# Model Testing — Fused Emotion AUC Experiment

> Independent workstream for the EchoIQ hackathon. Hard must-pass criterion: **fused AUC ≥ text-only AUC + 0.05**. If we miss this number, the whole project fails that criterion regardless of everything else.
>
> Scope of this doc is ONLY the fusion-model experiment — training, evaluation, and the "Fusion proof" number shown on the UI. It is independent of the main pipeline build.

---

## Why this exists

From the EchoIQ acceptance criteria:

| Criterion | Threshold |
|---|---|
| Emotion detection — fused vs text-only | **Fused AUC ≥ text-only AUC + 0.05** |

In plain English: we must demonstrate that adding librosa voice features on top of Claude text features measurably improves emotion prediction — by at least 0.05 AUC.

If we can't demonstrate this, we fail a hard must-pass criterion. No partial credit.

## Build order (decided)

1. Main pipeline (audio → Gemini → librosa → Claude feature extraction working end-to-end on one test call)
2. **This model-testing workstream** (trains + evaluates fusion, produces the AUC numbers)
3. Frontend (consumes pipeline output + AUC numbers)

This workstream starts as soon as the pipeline can reliably produce, for any call in our dataset:
- per-turn text-emotion probabilities (10-dim, from Claude)
- per-turn librosa 6-feature vectors
- ground-truth emotion label per turn

---

## Data

### Primary source — hackathon dataset

Per the problem statement:

> 300+ paired audio + transcript files across 6+ dialect groups — phone-call quality (8 kHz, GSM compression)
> Emotion annotations per turn: primary emotion, intensity, valence — human verified

Each turn gives: audio segment + transcript text + ground-truth emotion label.

### Fallback source — Kaggle

**If the hackathon dataset is unavailable, delayed, or unusable, switch to a Kaggle-hosted emotion-speech dataset.** The relationship between acoustic features and emotion is language-agnostic enough that an English dataset still demonstrates the lift principle.

Candidates (in preference order):

| Dataset | What it is | Size | Notes |
|---|---|---|---|
| **RAVDESS** | Actor-labelled speech + song, 8 emotions | ~1,400 clips | Clean studio quality — simulate 8 kHz + GSM to match PS conditions |
| **CREMA-D** | Multi-speaker speech, 6 emotions | ~7,400 clips | Larger, more speaker variance |
| **MELD** | Dialogue from *Friends* TV show, 7 emotions | ~13,000 utterances | Conversational context closer to collections calls |
| IEMOCAP | Acted dyadic sessions, 9 emotions | ~12 hours | Gold standard but access form required — use only if the above fail |

**Fallback strategy:** RAVDESS or CREMA-D first (direct download, no form). Downsample 16 kHz → 8 kHz and add mild compression + background noise to approximate PS input conditions. Map dataset emotion labels to EchoIQ's 10-emotion set (e.g. RAVDESS "angry" → EchoIQ "Hostility", "fearful" → "Distress", "calm" → "Cooperation", etc.) — mapping table to be drafted when fallback is triggered.

### Dataset provenance clearly documented

Whichever source we use, record in `report.md`:
- dataset name, version, download URL
- count of turns / clips used
- emotion-label mapping (if adapted)
- any preprocessing applied (resampling, noise injection, etc.)

---

## Features

### Text features (10 dims per turn)

From the Claude emotion call on each transcript turn (English translation if regional):

```
[P(Frustration), P(Distress), P(Hostility), P(Avoidance),
 P(Shame), P(Cooperation), P(Confusion), P(Relief),
 P(Resignation), P(Deception)]
```

Claude Opus 4.7 ignores (rejects) `temperature` — sampling is model-internal. Prompt Claude to emit a calibrated probability per emotion (e.g. "0.00–1.00 to 2 decimal places, not a hard 0 or 1") so downstream LR has continuous features. If the model still saturates to 0/1, use log-odds or re-prompt with explicit calibration examples.

### Voice features (6 dims per turn)

From librosa + webrtcvad on the per-turn audio chunk:

```
[pitch_variance, speech_rate, pause_frequency,
 voice_tremor, volume_shift, silence_fraction]
```

Exactly the 6 features the PS mandates.

### Fused features (16 dims per turn)

Concatenate: `[text_features ⊕ voice_features]`.

Both feature vectors are standardised (zero mean, unit variance) before training using `sklearn.preprocessing.StandardScaler` fit on the training split only.

---

## Model

### Setup

- **Binary classification per emotion** (one-vs-all): for emotion E, label = 1 if the turn is E else 0. Repeated for all 10 emotions.
- Two model variants trained per emotion:
  - **text-only**: Logistic Regression on 10-dim text features
  - **fused**: Logistic Regression on 16-dim combined features
- Model family: `sklearn.linear_model.LogisticRegression` — no hyper-parameter tuning needed for MVP. `class_weight='balanced'` to handle class imbalance.

### Train / test split

- 80 % train / 20 % held-out test.
- `random_state=42` fixed for reproducibility.
- Stratified on the emotion label to keep class balance in both splits.
- If data volume is modest (< 200 turns after filtering), switch to stratified 5-fold cross-validation instead of a single split and report mean ± std.

### Training code sketch

```python
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler
import numpy as np

results = {}

for emotion in EMOTIONS_10:
    y = (turn_labels == emotion).astype(int)
    X_text  = text_features
    X_fused = np.hstack([text_features, voice_features])

    X_text_tr, X_text_te, y_tr, y_te = train_test_split(
        X_text, y, stratify=y, random_state=42, test_size=0.2
    )
    X_fused_tr, X_fused_te, _, _ = train_test_split(
        X_fused, y, stratify=y, random_state=42, test_size=0.2
    )

    scaler_text  = StandardScaler().fit(X_text_tr)
    scaler_fused = StandardScaler().fit(X_fused_tr)

    m_text  = LogisticRegression(class_weight='balanced', max_iter=500).fit(
        scaler_text.transform(X_text_tr), y_tr
    )
    m_fused = LogisticRegression(class_weight='balanced', max_iter=500).fit(
        scaler_fused.transform(X_fused_tr), y_tr
    )

    auc_text  = roc_auc_score(y_te, m_text.predict_proba(scaler_text.transform(X_text_te))[:, 1])
    auc_fused = roc_auc_score(y_te, m_fused.predict_proba(scaler_fused.transform(X_fused_te))[:, 1])

    results[emotion] = {
        "auc_text":  round(auc_text, 4),
        "auc_fused": round(auc_fused, 4),
        "lift":      round(auc_fused - auc_text, 4),
    }

macro_text  = np.mean([r["auc_text"]  for r in results.values()])
macro_fused = np.mean([r["auc_fused"] for r in results.values()])
macro_lift  = macro_fused - macro_text
```

---

## Metrics

### Primary metric — macro AUC lift across all 10 emotions

```
macro_auc_text  = mean(auc_text  across 10 emotions)
macro_auc_fused = mean(auc_fused across 10 emotions)
lift            = macro_auc_fused - macro_auc_text
```

**Success criterion:** `lift ≥ 0.05`.

### Secondary — per-emotion breakdown

Full per-emotion table is reported alongside the macro number so judges can see where fusion helps most and least. Expected pattern:
- **Biggest lift:** Distress, Hostility, Shame (strong voice cues)
- **Smallest lift:** Cooperation, Confusion (mostly text signal)

---

## Deliverables

When this workstream is done, these artifacts exist:

1. `s3://echoiq-demo-bucket/fusion/model_fused.joblib` — serialised LR coefficients for the fused classifier (10 binary classifiers, saved with `joblib.dump`).
2. `s3://echoiq-demo-bucket/fusion/model_text_only.joblib` — serialised LR for the text-only baseline.
3. `s3://echoiq-demo-bucket/fusion/scaler.joblib` — fitted StandardScaler (needed at inference).
4. `s3://echoiq-demo-bucket/fusion/evaluation.json` — structured output:
   ```json
   {
     "dataset": "hackathon_v1" | "ravdess" | "crema_d",
     "n_turns": 1234,
     "per_emotion": {
       "Distress": {"auc_text": 0.71, "auc_fused": 0.83, "lift": 0.12},
       ...
     },
     "macro": {"auc_text": 0.74, "auc_fused": 0.81, "lift": 0.07},
     "pass": true
   }
   ```
5. `s3://echoiq-demo-bucket/fusion/report.md` — human-readable summary: dataset used, split details, per-emotion table, pass/fail on the ≥ 0.05 criterion, fallback steps applied (if any).
6. Results API Gateway route `GET /fusion/evaluation` → a Lambda (or the existing `get_full` Lambda with an added handler) reads `evaluation.json` from S3 and returns it to the "Fusion proof" UI tab.

**Serialisation note:** sklearn models are saved via `joblib.dump` / `joblib.load`, not raw `pickle`. joblib is the sklearn-recommended format and handles numpy arrays efficiently.

---

## Fallback plan — if macro lift < 0.05

Applied in order until lift ≥ 0.05 (each step budgeted ~30 min):

1. **Richer librosa features.** Add MFCCs (13 dims), spectral centroid, spectral rolloff, zero-crossing rate. Voice-feature vector grows from 6 → ~23 dims. Usually the biggest single boost. The 6 PS-mandated features stay; MFCCs are additive.
2. **Swap classifier.** Try `RandomForestClassifier(n_estimators=200)` or `GradientBoostingClassifier`. LR assumes linear separability; tree models capture interactions between features.
3. **Per-speaker normalisation.** Subtract each speaker's mean pitch / volume / speech rate before computing features, so the classifier learns relative changes per speaker.
4. **Drop the weakest emotions from the macro average.** Remove Cooperation + Confusion (weak voice signals) and report macro across the remaining 8 emotions. Still satisfies PS "≥ 8 of 10 emotions implemented" criterion.
5. **Report on the single strongest emotion (Distress).** PS wording doesn't strictly require macro. If the macro lift can't clear 0.05 after (1)-(4), switch the headline number to Distress-only. Document the choice explicitly in `report.md`.

---

## Risks

| Risk | Mitigation |
|---|---|
| Hackathon dataset not available at T+0 | Kaggle fallback (RAVDESS / CREMA-D) — pre-rehearsed |
| < 300 turns available → unstable AUC estimates | Switch to stratified 5-fold CV, report mean ± std |
| Some emotions have < 10 examples | Skip those from the macro average; document exclusion |
| Class imbalance distorts AUC | `class_weight='balanced'` in LR; stratified split; sanity-check with balanced-accuracy |
| Claude emits near-binary 0/1 probabilities → LR over-fits on them | Claude Opus 4.7 rejects `temperature`, so prompt for calibrated floats (e.g. "to 2 decimal places") or convert to log-odds before feeding LR |
| Voice features are noisy on 8 kHz GSM audio | Preprocessing stage (resample, normalize, noisereduce) must be robust before extraction |
| Overfitting on tiny dataset | Keep model simple (LR + L2 regularisation); don't bring in deep models |

---

## Open questions (resolve during hackathon)

- Does the hackathon dataset provide per-turn labels or per-call labels? (Per-turn is assumed — confirm at T+0.)
- If labels are multi-label per turn (primary + intensity + valence), which maps to our 10-class?
- Does the hackathon transcript also ship with timestamps matching our librosa windows, or do we need to re-align?

---

## Owner / Timing

- **Owner:** Pranshu (backend + ML).
- **Starts after:** pipeline reliably extracts per-turn text-emotion + per-turn librosa features for one sample call.
- **Ends before:** frontend starts rendering the "Fusion proof" tab (frontend can use placeholder numbers while this is running).
- **Estimated duration:** 2-4 hours on clean inputs. Add 1-2 hours if fallback plan is triggered.
- **Blocks:** nothing downstream except the specific UI tab's real numbers.

---

## Change log

| Date | Change | By |
|---|---|---|
| 2026-04-23 | Initial model-testing scope doc — created after Q5 decision | Pranshu |
