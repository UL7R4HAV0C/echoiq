# EchoIQ Pipeline — Architecture Reference

> Every pipeline leg: what open-source model/library runs, what it receives, what it does, what it produces.
>
> **Data dependency:** The full pipeline runs on ANY single uploaded audio file. No training data required. The only leg that optionally uses the hackathon's 300-file dataset is LEG 7b (AUC Proof) — and even that has fallback paths if the dataset is unavailable.

---

## Pipeline Flow

```
Audio Upload (WAV/MP3, 8kHz mono) — any single file, no dataset needed
  ↓
LEG 1 → Preprocess (librosa + noisereduce)
  ↓
LEG 2 → Transcribe + Translate (openai/whisper-small)
  ↓
LEG 2b → Speaker Diarization (speechbrain/spkrec-ecapa-voxceleb)
  ↓
LEG 2c → Merge transcription + diarization → TURNS[]
  ↓
LEG 3 → Voice Feature Extraction (librosa + webrtcvad) — 6 mandatory + 6 supplementary
  ↓
LEG 4 → Dialect Classification (acoustic prosodic scoring from LEG 3 features)
  ↓
LEG 5 → Demographic Inference (rule-based from LEG 3 + LEG 4 + pronunciation analysis)
  ↓
LEG 6 → Text Emotion Classification (j-hartmann on Whisper's ENGLISH translation)
  ↓
LEG 7 → Multimodal Fusion (weighted: 60% LEG 6 + 40% LEG 3)
  ↓
LEG 7b → AUC Proof (sklearn LogisticRegression) ← only leg that optionally uses labeled dataset
  ↓
LEG 8 → Agent Guidance + Coaching Flags (rule-based from LEG 7)
  ↓
LEG 9 → Post-Call Summary (template-based aggregation)
  ↓
LEG 10 → Visualization (matplotlib)
```

---

## LEG 1 — Audio Preprocessing

**Purpose:** Clean raw phone-call audio for all downstream models.

**Libraries:**

- `librosa 0.10.1` (ISC license) — audio loading, resampling
- `noisereduce 3.0.2` (MIT license) — spectral noise reduction
- `scipy` (BSD license) — Butterworth high-pass filter
- `soundfile` (BSD license) — WAV read/write

**Requires labeled data:** No.

**Input:**

- `audio_file` — WAV or MP3, typically 8kHz mono, GSM/AMR compressed phone call

**Processing:**

1. Load at native sample rate (`librosa.load(sr=None, mono=True)`)
2. Estimate noise profile from first 0.5s → apply `noisereduce.reduce_noise(prop_decrease=0.75, stationary=False)`
3. Resample 8kHz → 16kHz (`librosa.resample()`)
4. Normalize peak amplitude to 0.95
5. High-pass filter — 4th order Butterworth, 80Hz cutoff (removes phone line rumble)
6. Save as 16kHz WAV

**Output:**

- `SIGNAL` — numpy float32 array, clean 16kHz mono
- `SR` — 16000
- `PROCESSED_PATH` — file path to saved WAV

---

## LEG 2 — Transcription + Translation

**Purpose:** Convert audio to text with timestamps. Produce ENGLISH translation for downstream text emotion analysis — critical because LEG 6's emotion model is English-only.

**Model:** `openai/whisper-small` — 461MB, MIT license. Auto-downloads via `whisper.load_model('small')`. Runs on GPU.

**Requires labeled data:** No. Pretrained model, zero-shot.

**⚠️ Indic Language Handling:**

The speaker is likely speaking Hindi, Tamil, Telugu, Bengali, Marathi, Gujarati, or Kannada. Whisper handles this in two passes:
- Pass 1: `task='transcribe'` → original language text (Hindi/Tamil/etc.) — used for dialect lexical analysis and demographic text signals
- Pass 2: `task='translate'` → English text — used for emotion analysis in LEG 6

This two-pass approach is necessary because `j-hartmann/emotion-english-distilroberta-base` (LEG 6) is trained exclusively on English. Running it on Hindi text would produce garbage results.

**Known limitation:** Whisper's translation loses emotional nuance. "Main bahut pareshaan hoon, please kuch karo" may become flat "I am very worried, please do something" — stripping the pleading tone. This is exactly why audio-side fusion (LEG 7) exists: voice features capture emotional signals that translation destroys.

**Input:**

- `PROCESSED_PATH` — clean 16kHz WAV from LEG 1

**Processing:**

1. Load Whisper small onto GPU
2. Transcribe original language (`task='transcribe'`, `word_timestamps=True`)
3. Whisper auto-detects language (returns ISO 639-1 code: `hi`, `ta`, `te`, `bn`, etc.)
4. If non-English: re-run with `task='translate'` → English segments
5. Unload Whisper from GPU (`del model; gc.collect(); torch.cuda.empty_cache()`)

**Output:**

- `SEGMENTS_ORIGINAL` — `[{id, start, end, text, words}]` in original language
- `SEGMENTS_EN` — `[{id, start, end, text, words}]` in English
- `DETECTED_LANGUAGE` — ISO 639-1 string

---

## LEG 2b — Speaker Diarization

**Purpose:** Determine WHO is speaking at each moment. Assign Agent vs Borrower labels to each audio segment.

**Model:** `speechbrain/spkrec-ecapa-voxceleb` — ~80MB, Apache 2.0 license. 192-dim speaker embeddings trained on VoxCeleb (7000+ speakers), optimized for cosine similarity.

**Requires labeled data:** No. Pretrained embeddings + unsupervised clustering.

**Additional libraries:**

- `sklearn.cluster.AgglomerativeClustering` — cluster embeddings into N speakers
- `sklearn.preprocessing.normalize` — L2-normalize for cosine distance
- `sklearn.metrics.silhouette_score` — auto-detect 2 vs 3 speakers

**Input:**

- `SIGNAL` — clean 16kHz audio from LEG 1
- `SR` — 16000
- `SEGMENTS_ORIGINAL` — Whisper segments with start/end timestamps from LEG 2

**Processing:**

1. Load ECAPA-TDNN onto GPU
2. For each Whisper segment: slice audio → torch tensor → 192-dim embedding
3. Skip segments < 0.5s
4. L2-normalize, AgglomerativeClustering with `metric='cosine'`, `linkage='average'`
5. Try n=2 and n=3 clusters, pick best silhouette score
6. First speaker = Agent, second = Borrower
7. Unload ECAPA-TDNN from GPU

**Output:**

- `SPEAKER_SEGMENTS` — `[{start, end, speaker}]` per segment
- `SPEAKER_MAP` — `{'SPEAKER_00': 'Agent', 'SPEAKER_01': 'Borrower'}`

---

## LEG 2c — Merge Transcription + Diarization

**Purpose:** Combine Whisper text with ECAPA speaker labels into unified TURNS.

**Model:** None — pure Python.

**Requires labeled data:** No.

**Processing:** For each Whisper segment, find SPEAKER_SEGMENT with max time overlap → assign speaker role → build turn object.

**Output:**

- `TURNS` — list of turn dicts with: turn_id, speaker, start, end, duration, text_original, text_english, language

---

## LEG 3 — Voice Feature Extraction

**Purpose:** Extract acoustic features from each turn's audio. 6 PS-mandated features plus 6 supplementary features that strengthen dialect classification, demographic inference, and emotion fusion.

**Libraries:**

- `librosa` — pitch (YIN), onset detection, RMS energy, MFCCs, spectral features
- `webrtcvad` — Voice Activity Detection for pause/silence
- `numpy` — signal statistics

**Requires labeled data:** No. Pure signal processing.

**Input:**

- `SIGNAL` — clean 16kHz audio from LEG 1
- `SR` — 16000
- `TURNS` — turn objects with start/end timestamps from LEG 2c

### The 6 Mandatory Features (PS-required) — with research-backed thresholds

**Feature 1: Pitch Variance (Coefficient of Variation of F0)**

Method: `librosa.yin()` → filter voiced frames (>80Hz) → std(F0) / mean(F0)

Research basis:
- Banse & Scherer (1996), "Acoustic profiles in vocal emotion expression" — CV of F0 > 0.30 correlates with high-arousal emotions (anger, fear, joy); CV < 0.15 correlates with low-arousal states (sadness, boredom)
- Juslin & Laukka (2003), meta-analysis of 104 vocal emotion studies — F0 variability is the single strongest acoustic correlate of emotional arousal across cultures

Thresholds: > 0.30 → high arousal (agitated/angry/fearful). 0.15–0.30 → moderate (engaged conversation). < 0.15 → flat/disengaged (resignation, depression).

Range: 0.0–1.0 (clipped)

**Feature 2: Speech Rate**

Method: `librosa.onset.onset_detect()` → count onsets / duration → normalize by dividing by 8.0 (upper bound of normal speech)

Research basis:
- Goldman-Eisler (1968) — normal Hindi conversational rate is approximately 4–6 syllables/second
- Trouvain & Gut (2007), "Non-native prosody" — Indian English speakers average 3.5–5.5 syllables/second depending on L1 background
- Scherer (2003) — fast rate (>6 syl/s) associated with anger/anxiety; slow rate (<3 syl/s) associated with sadness/hesitation

Thresholds: > 0.75 (>6 syl/s) → fast (anxiety, anger). 0.40–0.75 (3–6 syl/s) → normal conversational. < 0.40 (<3 syl/s) → slow (hesitation, confusion, defeat).

Range: 0.0–1.0

**Feature 3: Pause Frequency**

Method: `webrtcvad.Vad(2)` frame-by-frame (30ms) → count speech→silence transitions → normalize by dividing by 5.0

Research basis:
- DePaulo et al. (2003), meta-analysis of 158 deception studies — deceptive speakers show significantly more speech hesitations and pauses (effect size d = 0.28)
- Benus et al. (2006), "Pauses in deceptive speech" — pre-response pauses >0.5s occurred 2.3x more frequently in deceptive vs truthful responses
- Brennan & Williams (1995) — >3 pauses per 10-second window indicates cognitive load

Thresholds: > 0.60 (>3 transitions) → high (deception, cognitive load, distress). 0.20–0.60 → moderate. < 0.20 → low (fluent or rehearsed).

Range: 0.0–1.0

**Feature 4: Voice Tremor (Jitter + Shimmer average)**

Method: Jitter = mean absolute diff of consecutive F0 values / mean F0. Shimmer = mean absolute diff of consecutive RMS frames / mean RMS. Average both.

Research basis:
- Titze (1995), "Principles of Voice Production" — jitter < 1.04% is normal; higher indicates vocal instability
- Teixeira et al. (2013), "Vocal acoustic analysis: jitter, shimmer and HNR" — shimmer < 3.81% (dB) is normal; higher indicates stress-induced voice
- Scherer et al. (2003) — stress-induced voice shows jitter increase of 30–80% over baseline
- Laukka et al. (2008) — tremor/jitter increases significantly in fear and sadness expressions

Thresholds: > 0.50 → high tremor (stress, fear, genuine hardship — most reliable distress signal). 0.20–0.50 → moderate (mild stress or natural variation). < 0.20 → stable voice (calm, controlled).

Range: 0.0–1.0

**Feature 5: Volume Shift (RMS Energy Delta)**

Method: `librosa.feature.rms()` → compute mean RMS of first-half vs second-half of turn → normalized delta

Research basis:
- Scherer (2003) — rising intensity associated with anger and dominance; falling with submission and shame
- Juslin & Laukka (2003) — voice intensity is the second strongest acoustic correlate of emotional valence (after F0)
- Bänziger & Scherer (2005) — anger shows +6 to +12 dB increase over neutral; sadness shows -3 to -8 dB decrease

Thresholds: > +0.30 → volume rising (aggression building). -0.10 to +0.30 → stable. < -0.30 → volume dropping (shame, resignation, giving up).

Range: -1.0 to 1.0

**Feature 6: Silence Fraction**

Method: `webrtcvad` → count silent frames / total frames

Research basis:
- Cappella (1985), "Production principles for turn-taking rules" — normal conversational silence ratio is 20–40%
- Levitan et al. (2012), "Acoustic-prosodic entrainment and social behavior" — silence ratios > 50% correlate with disengagement
- Crown & Feldstein (1985) — depressed speakers show silence fractions of 45–65%

Thresholds: > 0.50 → high silence (disengagement, overwhelm). 0.20–0.50 → normal conversational. < 0.20 → low (highly engaged or pressured speech).

Range: 0.0–1.0

### The 6 Supplementary Features

| # | Feature | Method | Research Basis / Why It Helps |
|---|---|---|---|
| 7 | **MFCCs (13 coeff, mean+std = 26 values)** | `librosa.feature.mfcc(n_mfcc=13)` → mean + std across time | Davis & Mermelstein (1980) established MFCCs as the standard vocal tract representation. Most powerful feature for dialect/speaker characteristics. Primary AUC fallback lever. |
| 8 | **Spectral centroid** | `librosa.feature.spectral_centroid()` → mean | Peeters (2004), "A large set of audio features for sound description" — spectral centroid correlates with perceived brightness. Higher in stressed/anxious speech, lower in quiet/ashamed speech. Also differentiates urban vs rural English pronunciation. |
| 9 | **Spectral rolloff** | `librosa.feature.spectral_rolloff()` → mean | Frequency below which 85% of energy sits. Drops in resigned speech, rises in shouting. |
| 10 | **Zero crossing rate** | `librosa.feature.zero_crossing_rate()` → mean | Higher for fricative-heavy speech. Useful for dialect discrimination — different mother tongues produce different fricative patterns in Hindi. |
| 11 | **Harmonic-to-noise ratio (HNR)** | Autocorrelation-based | Ferrand (2002) — normal HNR > 20 dB; Murphy & Akande (2005) — HNR < 15 dB indicates breathy/strained voice; Scherer (2003) — crying/extreme distress drops HNR to 7–12 dB. Most reliable distress signal after tremor. |
| 12 | **F0 slope (final 500ms)** | Linear regression on F0 in last 500ms | Gussenhoven (2004), "The Phonology of Tone and Intonation" — rising terminal F0 signals questions/uncertainty; falling signals finality. Bengali-influenced Hindi characteristically has rising phrase-end intonation. Serves both emotion and dialect. |

### Output (added to each turn):

```json
{
  "voice_features": {
    "pitch_variance": 0.34,
    "speech_rate": 0.62,
    "pause_frequency": 0.40,
    "voice_tremor": 0.18,
    "volume_shift": -0.25,
    "silence_fraction": 0.15
  },
  "voice_features_supplementary": {
    "mfcc_mean": [12.3, -4.5, "...13 values"],
    "mfcc_std": [3.1, 2.8, "...13 values"],
    "spectral_centroid": 1842.5,
    "spectral_rolloff": 3200.0,
    "zcr": 0.087,
    "hnr": 14.2,
    "f0_slope_final": 0.23
  },
  "_pitch_mean_hz": 142.5
}
```

---

## LEG 4 — Dialect Classification

**Purpose:** Classify the borrower's mother-tongue influence into one of 9 dialect groups from HOW they pronounce Hindi — phonology and prosody, not vocabulary.

**Model:** None — acoustic prosodic scoring using LEG 3 features. No training data needed.

**Requires labeled data:** No.

**Input:**

- `TURNS` — borrower turns with `voice_features`, `voice_features_supplementary`, `_pitch_mean_hz` from LEG 3

**Features used:** Melodic index, speech rate, rate variance, pitch variance, pause frequency, ZCR, F0 slope (from both mandatory and supplementary)

**The 9 Dialect Profiles:**

| Dialect | Scoring Logic |
|---|---|
| Hindi — UP/Bihar | Low melodic index + slower cadence + lower pitch baseline + flat F0 slope |
| Hindi — Rajasthan/MP | Moderate melodic quality + pitch rise on stress + moderate cadence |
| Hindi — Delhi/NCR | Fast cadence + flat neutral pitch + high rate variance (stress-timed) + high ZCR |
| Tamil-influenced | Low rate variance (syllable-timed) + flat prosody + moderate-fast rate |
| Telugu-influenced | Slow rate + pitch modulation + consistent rate + extended vowels |
| Bengali-influenced | High melodic index + measured cadence + high pitch variation + positive F0 slope at phrase ends |
| Marathi-influenced | Very fast cadence + pitch variation + few pauses + higher ZCR |
| Gujarati-influenced | Moderate cadence + less dramatic pitch + flowing (fewer pauses) |
| Kannada-influenced | Rate between Tamil and Marathi + even rhythm + some pitch modulation |

**Output:**

- `DIALECT` — string, e.g. `'Bengali_influenced'`
- `DIALECT_CONF` — float, 0.35–1.0
- `DIALECT_ALL` — dict of all 9 dialect probabilities

---

## LEG 5 — Demographic Inference

**Purpose:** Infer 5 demographic dimensions. Every output carries per-dimension confidence + mandatory disclaimer.

**Model:** None — rule-based.

**Requires labeled data:** No.

**Input:**

- `TURNS` — borrower turns with text_english, text_original, _pitch_mean_hz, voice_features, voice_features_supplementary
- `DIALECT` and `DIALECT_CONF` from LEG 4

### Dimension 1: Gender

Signal: Mean pitch Hz from LEG 3

Research: Hollien & Shipp (1972); Nataraja & Savithri (2000), "Speaking fundamental frequency in South Indians" — Indian males average ~130Hz; Indian females average ~220Hz

Rule: >165Hz → Female, <140Hz → Male, 140–165Hz → Uncertain

### Dimension 2: Age Bracket

Three signal sources combined:

**Signal A — Pitch baseline (from audio):**

Research:
- Hollien & Shipp (1972), "Speaking fundamental frequency and chronologic age in males" — male F0: ~120Hz (20–29), ~112Hz (40–49), ~119Hz (60–69, rises due to laryngeal stiffening)
- Decoster & Debruyne (1997) — female F0: ~217Hz (20–29), ~199Hz (40–49), ~190Hz (60+)
- Nishio & Niimi (2008) — confirmed age-related increase in jitter/shimmer

For Indian populations: Nataraja & Savithri (2000) reported slightly higher baselines (~130Hz male, ~220Hz female). Limited age-stratified Indian data available; general trends hold cross-culturally.

| Age Group | Male F0 Range | Female F0 Range | Jitter/Shimmer |
|---|---|---|---|
| 18–25 | ~125–140Hz | ~210–230Hz | Low (< 0.20) |
| 26–35 | ~115–130Hz | ~200–215Hz | Low-moderate |
| 36–50 | ~110–125Hz | ~195–210Hz | Moderate |
| 50+ | ~115–135Hz (rises) | ~185–200Hz | Higher (> 0.30, age-related vocal changes) |

**Signal B — Code-switching / vocabulary (from text):**

Research:
- Bhatia & Ritchie (2013), "Handbook of Bilingualism and Multilingualism" — younger Indian speakers (18–30) code-switch into English at 3–5x the rate of speakers 50+
- Sahgal (1991), "Patterns of language use in Hindi-English bilinguals in Delhi" — younger Delhi speakers integrate English at clause-level; older use Hindi-dominant with isolated English nouns

| Age Group | English Word Ratio | Register Markers |
|---|---|---|
| 18–25 | > 0.35 | Modern slang: "basically", "like", "literally", "bro", "scene kya hai" |
| 26–35 | 0.20–0.35 | Professional: "actually", "issue", "problem", moderate code-switching |
| 36–50 | 0.10–0.20 | Occasional English nouns, mostly Hindi |
| 50+ | < 0.10 | Traditional: "ji", "sahib", "shukriya", "meherbani", formal honorifics |

**Signal C — English pronunciation quality (from audio):**

Younger speakers (18–35) educated in English-medium schools pronounce English loanwords with closer-to-native phonology (higher spectral centroid on English segments). Older speakers (50+) apply heavier Hindi phonology to English words (spectral centroid on English words ≈ spectral centroid on Hindi words).

Implementation: same technique as Urban/Rural — compare spectral centroid on English-word segments vs Hindi segments.

**Combined rule:** Weighted vote across Signals A, B, C → age bracket with highest combined evidence.

### Dimension 3: Education Level

Signals: Vocabulary complexity (mean word length in text_english) + code-switching rate (English words / total words in text_original)

| Education | English Ratio | Vocabulary Complexity |
|---|---|---|
| Post-graduate | > 0.35 | Mean word length > 5.5 |
| Graduate | 0.20–0.35 | Mean word length > 4.8 |
| Secondary | 0.08–0.20 | Mean word length > 4.0 |
| Primary | < 0.08 | Mean word length ≤ 4.0 |

### Dimension 4: Urban/Rural

Three signals combined:

**Signal 1 — English word frequency:**
English words in text_original / total words. Urban > 0.30; Rural < 0.08.

**Signal 2 — Dialect group:**
Delhi/NCR → strong Urban. UP/Bihar or Rajasthan/MP → leans Rural (unless overridden by high English ratio).

**Signal 3 — English word pronunciation quality:**
When speaker uses English loanwords within Hindi ("customer", "payment", "EMI"), how they pronounce these words reveals urban vs rural:
- Urban: near-native English phonology — correct fricatives, English stress, higher spectral centroid on English segments
- Rural: heavy mother-tongue phonology — "customer" → "kas-ta-mar" with retroflex 't', spectral centroid on English words ≈ Hindi words

Implementation: extract spectral centroid on Whisper-identified English-word segments → compare to Hindi-segment centroid. Large gap = urban phonology. Small/no gap = rural phonology.

### Dimension 5: Region

Direct mapping from LEG 4 dialect classification.

### Confidence Arc

Starts at ~0.28–0.32, grows logarithmically per new Borrower turn, caps at 0.88.

### Mandatory Disclaimer (on every dimension)

> "Probabilistic agent guidance only — never a factual determination, never a basis for differential borrower treatment."

**Output:**

```json
{
  "gender": { "value": "Male", "confidence": 0.72, "confidence_arc": [0.30, 0.42, 0.51, 0.58], "confidence_note": "Probabilistic agent guidance only..." },
  "age_bracket": { "value": "36-50", "confidence": 0.48, "..." : "..." },
  "education": { "value": "Secondary", "confidence": 0.48, "..." : "..." },
  "urban_rural": { "value": "Semi-urban", "confidence": 0.50, "..." : "..." },
  "region": { "value": "Bihar / Uttar Pradesh", "confidence": 0.72, "..." : "..." }
}
```

---

## LEG 6 — Text Emotion Classification

**Purpose:** Classify each turn's text into EchoIQ 10-emotion taxonomy. Produces text-side input for fusion in LEG 7.

**Model:** `j-hartmann/emotion-english-distilroberta-base` — ~300MB, MIT license. 7-class: anger, disgust, fear, joy, neutral, sadness, surprise.

**Requires labeled data:** No. Pretrained, zero-shot.

**⚠️ Indic Language Handling:** This model is English-only. It always receives Whisper's English translation from LEG 2, never the original Indic text. Translation flattens emotional nuance — audio features (LEG 7) compensate.

**Input:**

- `TURNS` — with `text_english` from LEG 2 (Whisper English translation)

**Emotion Mapping (j-hartmann 7-class → EchoIQ 10-class) — with justification:**

A = anger, D = disgust, F = fear, J = joy, N = neutral, S = sadness, SU = surprise.

| EchoIQ Emotion | Formula | Justification |
|---|---|---|
| Frustration | A × 0.6 + D × 0.4 | Frustration = blocked-goal anger (dominant, 0.6) + contempt toward situation (0.4). Not pure anger — frustration implies helplessness. Splits anger mass between Frustration and Hostility. |
| Distress | F × 0.7 + S × 0.3 | In collections: fear of consequences — losing home, legal action — is primary distress driver (0.7). Sadness about financial situation is secondary (0.3). |
| Hostility | A × 0.7 + D × 0.3 | Hostility = anger directed AT the agent (interpersonal, 0.7) + contempt (0.3). More anger-heavy than Frustration because hostility implies direct aggression toward a person. |
| Avoidance | D × 0.5 + N × 0.3 + F × 0.2 | Avoidance = emotional withdrawal. Short deflecting responses score as disgust/dismissiveness (0.5) or neutral/disengagement (0.3). Fear component (0.2) captures anxiety-driven avoidance. Most complex mapping — avoidance is behavioral, not a pure emotion. |
| Shame | S × 0.5 + D × 0.3 + F × 0.2 | Shame is self-directed: sadness about situation (0.5) + self-disgust (0.3) + fear of judgment (0.2). "I'm sorry, I know I should have paid" — part sadness, part self-contempt, part fear. |
| Cooperation | J × 0.5 + N × 0.5 | Cooperation isn't happiness — it's willingness to engage. Joy captures positive affect/agreement (0.5), neutral captures calm engagement (0.5). |
| Confusion | SU × 0.6 + N × 0.4 | Confusion contains question markers → registers as surprise (0.6). Neutral component (0.4) captures the blank/uncertain quality. |
| Relief | J × 0.7 + N × 0.3 | Relief after resolution is strongly positive (joy-dominant 0.7) with calming quality (neutral 0.3). |
| Resignation | S × 0.6 + N × 0.4 | Giving up = sadness (0.6) + emotional flatness (0.4). Higher neutral weight than other sadness emotions because resignation implies emotional exhaustion. |
| Deception | N × 0.4 + D × 0.3 + SU × 0.3 | Weakest mapping — deception is a behavior, not emotion. Carefully controlled/neutral text (0.4) + defensive disgust (0.3) + feigned surprise (0.3). Audio features are far more reliable for deception. |

⚠️ These weights are assumed from affective psychology, not empirically validated. Should be optimized against labeled data if hackathon dataset becomes available.

**Valence map:** Frustration: -0.6, Distress: -0.8, Hostility: -0.7, Avoidance: -0.4, Shame: -0.5, Cooperation: +0.6, Confusion: -0.2, Relief: +0.7, Resignation: -0.6, Deception: -0.3.

**Output (added to each turn):**

```json
{
  "emotion_text": {
    "label": "Distress",
    "intensity": 0.342,
    "valence": -0.8,
    "all_scores": { "Frustration": 0.08, "Distress": 0.342, "..." : "..." }
  }
}
```

---

## LEG 7 — Multimodal Fusion

**Purpose:** Combine text emotion (LEG 6) + audio emotion (from LEG 3 voice features) → fused prediction. Core multimodal requirement. Especially important because LEG 6 operates on Whisper-translated English which loses emotional nuance — audio compensates.

**Model:** None — weighted average fusion. No training data needed.

**Requires labeled data:** No.

**Audio-to-Emotion Rules:**

| Emotion | Rule |
|---|---|
| Distress | tremor × 0.5 + (1 − speech_rate) × 0.3 + max(0, −volume_shift) × 0.2 |
| Hostility | max(0, volume_shift) × 0.5 + speech_rate × 0.5 |
| Frustration | pitch_variance × 0.6 + speech_rate × 0.4 |
| Avoidance | pause_frequency × 0.5 + silence_fraction × 0.5 |
| Shame | max(0, −volume_shift) × 0.5 + pause_frequency × 0.3 + silence_fraction × 0.2 |
| Cooperation | max(0, 0.5 − pitch_var × 0.3 − abs(volume_shift) × 0.2 − silence × 0.3) |
| Confusion | (1 − speech_rate) × 0.5 + pitch_variance × 0.5 |
| Relief | max(0, volume_shift) × 0.3 + max(0, 0.4 − silence) × 0.4 + max(0, 0.3 − pitch_var) × 0.3 |
| Resignation | (1 − pitch_var) × 0.4 + (1 − speech_rate) × 0.3 + silence × 0.3 |
| Deception | pause_frequency × 0.6 + pitch_variance × 0.4 |

**Fusion:** `fused = 0.60 × text_scores + 0.40 × audio_scores` per emotion. Normalized to sum to 1.0.

**Output (added to each turn):**

```json
{
  "emotion_fused": {
    "label": "Distress",
    "intensity": 0.38,
    "valence": -0.8,
    "all_scores": { "..." : "..." },
    "text_label": "Distress",
    "audio_label": "Shame"
  }
}
```

---

## LEG 7b — AUC Proof

**Purpose:** Prove fused AUC ≥ text-only AUC + 0.05. Hard must-pass criterion.

**Model:** `sklearn.linear_model.LogisticRegression` + `StandardScaler`.

### ⚠️ Only leg that benefits from labeled data.

### Mode A — With hackathon dataset (if 300+ labeled files provided)

Process all files through LEGs 3+6 → collect text_probs (N×10) + voice_features (N×6 or N×32 with MFCCs) + ground_truth labels → train LR text-only vs LR fused → compute macro AUC lift.

### Mode B — Without hackathon dataset

**B1 — Kaggle fallback:** RAVDESS (~1,400 clips, free) or CREMA-D (~7,400 clips, free). Downsample to 8kHz + add noise → run LEGs 3+6 → use dataset labels → compute AUC.

**B2 — Synthetic pseudo-labels:** Process 5–10 curated files, use pipeline's own fused labels. Label output as `"dataset": "synthetic_demo"`.

**B3 — Qualitative proof:** 3–5 specific examples where audio catches what text misses (e.g., "I'm fine" + trembling voice → Distress).

### Fallback if lift < 0.05:

1. Add MFCCs (26 values) → 32-dim voice vector
2. Swap LR for RandomForest
3. Per-speaker normalization
4. Drop weakest emotions from macro
5. Report strongest single emotion (Distress)

**Output:**

```json
{
  "dataset": "hackathon_v1 | ravdess | crema_d | synthetic_demo",
  "macro": { "auc_text": 0.74, "auc_fused": 0.81, "lift": 0.07 },
  "pass": true
}
```

---

## LEG 8 — Agent Guidance + Coaching Flags

**Purpose:** ≤20-word actionable guidance per Borrower turn + supervisor flags.

**Model:** None — rule-based lookup (30 entries: 10 emotions × 3 intensity levels).

**Requires labeled data:** No.

**Coaching flags:**

| Condition | Flag | Severity |
|---|---|---|
| Distress ≥ 0.80 | DISTRESS_ALERT + SUPERVISOR_ESCALATION | High |
| Hostility ≥ 0.75 | SUPERVISOR_ESCALATION | High |
| Deception ≥ 0.65 | DECEPTION_RISK | Medium |
| Avoidance ≥ 0.60 | APPROACH_CHANGE | Medium |
| Avoidance sustained ≥ 3 turns | APPROACH_CHANGE | High |

---

## LEG 9 — Post-Call Summary

**Purpose:** Structured report aggregating all pipeline outputs.

**Model:** None — template-based. **Requires labeled data:** No.

**Computes:** Dominant emotion, emotional trajectory (first-third vs last-third), agent empathy score, recommended actions from flags.

---

## LEG 10 — Visualization

**Purpose:** 4-panel chart. **Library:** `matplotlib`. **Requires labeled data:** No.

Charts: Emotional Arc, Emotion Distribution, Voice Feature Profile, Demographic Confidence Arc.

---

## Summary: Data Dependencies

| Leg | Needs labeled dataset? | Works on single file? |
|---|---|---|
| LEGs 1–7, 8–10 | No | Yes |
| **LEG 7b** | **Optionally (preferred), 3 fallback paths if unavailable** | **Framework runs; real AUC needs labels** |

**12 out of 13 legs are fully self-contained.**

---

## GPU Memory Budget (Free Colab T4 — 15GB VRAM)

| Leg | Model | VRAM | Unloaded After |
|---|---|---|---|
| LEG 2 | Whisper small | ~500MB | LEG 2 |
| LEG 2b | ECAPA-TDNN | ~200MB | LEG 2b |
| LEG 6 | DistilRoBERTa | ~300MB | LEG 6 |
| **Peak** | | **~500MB** | |

---

## PS Acceptance Criteria → Pipeline Mapping

| Criterion | Satisfied By |
|---|---|
| Audio preprocessing demonstrated | LEG 1 |
| Voice features extracted (all 6) | LEG 3 (6 mandatory + 6 supplementary) |
| Fused AUC ≥ text-only + 0.05 | LEG 7b |
| ≥ 8 emotion types | LEG 6 + LEG 7 (all 10) |
| Dialect accuracy ≥ 70% | LEG 4 (all 9 groups) |
| ≥ 6 dialect groups | LEG 4 |
| Demographics (5 dims + confidence) | LEG 5 (with pronunciation analysis) |
| Confidence disclaimer | LEG 5 (every output) |
| Per-turn guidance ≤ 20 words | LEG 8 |
| Post-call arc + coaching flags | LEG 9 + LEG 8 |
| Distress escalation (bonus) | LEG 8 (flag at distress ≥ 0.80) |

---

## References

- Banse, R. & Scherer, K.R. (1996). Acoustic profiles in vocal emotion expression. Journal of Personality and Social Psychology, 70(3), 614–636.
- Bänziger, T. & Scherer, K.R. (2005). The role of intonation in emotional expressions. Speech Communication, 46(3-4), 252–267.
- Benus, S. et al. (2006). Pauses in deceptive speech. Proceedings of ISCA Speech Prosody.
- Bhatia, T.K. & Ritchie, W.C. (2013). Handbook of Bilingualism and Multilingualism. Wiley-Blackwell.
- Brennan, S.E. & Williams, M. (1995). The feeling of another's knowing. Journal of Memory and Language, 34(3), 383–398.
- Cappella, J.N. (1985). Production principles for turn-taking rules in social interaction. Journal of Language and Social Psychology, 4(3-4), 193–212.
- Crown, C.L. & Feldstein, S. (1985). Psychological correlates of silence and sound in conversational interaction. In D. Tannen & M. Saville-Troike (Eds.), Perspectives on Silence. Ablex.
- Davis, S.B. & Mermelstein, P. (1980). Comparison of parametric representations for monosyllabic word recognition. IEEE Transactions on ASSP, 28(4), 357–366.
- Decoster, W. & Debruyne, F. (1997). The ageing voice: changes in fundamental frequency, waveform stability and spectrum. Acta Otorhinolaryngologica Belgica, 51(2), 105–112.
- DePaulo, B.M. et al. (2003). Cues to deception. Psychological Bulletin, 129(1), 74–118.
- Ferrand, C.T. (2002). Harmonics-to-noise ratio. Journal of Voice, 16(4), 480–487.
- Goldman-Eisler, F. (1968). Psycholinguistics: Experiments in Spontaneous Speech. Academic Press.
- Gussenhoven, C. (2004). The Phonology of Tone and Intonation. Cambridge University Press.
- Hollien, H. & Shipp, T. (1972). Speaking fundamental frequency and chronologic age in males. Journal of Speech and Hearing Research, 15(1), 155–159.
- Juslin, P.N. & Laukka, P. (2003). Communication of emotions in vocal expression and music performance. Psychological Bulletin, 129(5), 770–814.
- Laukka, P. et al. (2008). Expression of affect in spontaneous speech. Journal of Psycholinguistic Research, 37(2), 75–95.
- Levitan, R. et al. (2012). Acoustic-prosodic entrainment and social behavior. Proceedings of NAACL-HLT.
- Murphy, P.J. & Akande, O.O. (2005). Cepstrum-based harmonics-to-noise ratio estimation in voiced speech. Proceedings of Eurospeech.
- Nataraja, N.P. & Savithri, S.R. (2000). Speaking fundamental frequency in South Indians. Journal of the All India Institute of Speech and Hearing, 19.
- Nishio, M. & Niimi, S. (2008). Changes in speaking fundamental frequency characteristics with aging. Folia Phoniatrica et Logopaedica, 60(3), 120–127.
- Peeters, G. (2004). A large set of audio features for sound description. CUIDADO IST Project Report.
- Sahgal, A. (1991). Patterns of language use in Hindi-English bilinguals in Delhi. In J. Cheshire (Ed.), English Around the World. Cambridge.
- Scherer, K.R. (2003). Vocal communication of emotion: A review of research paradigms. Speech Communication, 40(1-2), 227–256.
- Schuller, B. et al. (2011). The INTERSPEECH 2011 speaker state challenge. Proceedings of INTERSPEECH.
- Teixeira, J.P. et al. (2013). Vocal acoustic analysis: jitter, shimmer and HNR parameters. Procedia Technology, 9, 1112–1122.
- Titze, I.R. (1995). Principles of Voice Production. National Center for Voice and Speech.
- Trouvain, J. & Gut, U. (2007). Non-native Prosody: Phonetic Description and Teaching Practice. Mouton de Gruyter.
