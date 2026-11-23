# EchoIQ — Real-Time Live Agent Guidance

> Working document for productionising EchoIQ from batch/post-call analysis to a fully real-time system with live emotion detection and per-turn agent guidance during active collections calls.

---

## What We Are Building

The batch pipeline analyses a call **after it ends** — useful for coaching and audit but no help to the agent mid-call. This system analyses the call **as it happens**:

- Agent is on a live call via Exotel + SlashRTC
- Borrower finishes a sentence → within 3–5 seconds the agent sees:
  - Borrower's detected emotion (with intensity bar)
  - One-line guidance ("Shift to empathy mode. Acknowledge hardship before any offer.")
  - Live distress indicator that escalates if intensity ≥ 0.80
- Supervisor dashboard shows all live calls with distress flags in real time

The post-call batch pipeline (transcription → voice features → dialect → full analysis) continues to run unchanged after the call ends.

---

## How the Existing Stack Connects

```
Batch pipeline (unchanged)
─────────────────────────────────────────────────────────────────
S3 audio upload → gemini-transcription → voice-features
→ dialect-demographics → call-analysis → get-full

Real-time pipeline (new)
─────────────────────────────────────────────────────────────────
Exotel live call → audio stream → EchoIQ RT Server
→ Silero VAD → Sarvam STT → Gemini Flash → SlashRTC widget
```

They are independent paths. The real-time path gives instant guidance. The batch path gives the full post-call report with librosa features, dialect, demographics, and the fused AUC model output.

---

## System Architecture

```
                      ┌─────────────────────────────────────────────────────┐
                      │                  Exotel Platform                    │
                      │                                                     │
  Borrower phone ─────┤  PSTN leg                                          │
  Agent browser  ─────┤  WebRTC leg (SlashRTC)                             │
                      │                                                     │
                      │  Exotel Stream API                                  │
                      │  wss://your-server/stream/{call_sid}               │
                      └────────────────────┬────────────────────────────────┘
                                           │ WebSocket
                                           │ μ-law 8kHz PCM
                                           │ two tracks: inbound + outbound
                                           ▼
                      ┌─────────────────────────────────────────────────────┐
                      │           EchoIQ RT Server  (ECS Fargate)          │
                      │                                                     │
                      │  ┌──────────────┐    ┌──────────────────────────┐  │
                      │  │ Call Manager │    │  Per-Call Pipeline       │  │
                      │  │             │    │                          │  │
                      │  │ • registers │    │  μ-law → PCM decode      │  │
                      │  │   call_sid  │    │        │                 │  │
                      │  │ • routes    │    │        ▼                 │  │
                      │  │   audio     │    │  Silero VAD              │  │
                      │  │ • lifecycle │    │  (borrower track only)   │  │
                      │  │             │    │        │ turn end        │  │
                      │  └──────────────┘    │        ▼                 │  │
                      │                      │  Sarvam Streaming STT    │  │
                      │                      │  (auto language detect)  │  │
                      │                      │        │ transcript      │  │
                      │                      │        ▼                 │  │
                      │                      │  Gemini Flash            │  │
                      │                      │  (emotion + guidance)    │  │
                      │                      │        │                 │  │
                      │                      │        ▼                 │  │
                      │                      │  Distress check          │  │
                      │                      │  (intensity ≥ 0.80)     │  │
                      │                      └──────────┬───────────────┘  │
                      │                                 │                  │
                      └─────────────────────────────────┼──────────────────┘
                                                        │
                              ┌─────────────────────────┼──────────────────┐
                              │                         │                  │
                              ▼                         ▼                  ▼
                    SlashRTC Agent Widget       Redis Pub/Sub        DynamoDB
                    (WebSocket push)            (supervisor          (turn log
                    • emotion badge             dashboard)            per call)
                    • guidance text
                    • distress alert
```

---

## Component Breakdown

### 1. Exotel Stream Integration

Exotel fires a webhook when a call connects. Your server responds with instructions to open a media stream.

**Call connect webhook — POST /exotel/call-connect**

```python
@app.post("/exotel/call-connect")
async def call_connect(request: Request):
    form = await request.form()
    call_sid = form["CallSid"]
    direction = form["Direction"]  # inbound | outbound

    # Register call in Redis
    await redis.hset(f"call:{call_sid}", mapping={
        "status": "active",
        "started_at": time.time(),
        "direction": direction,
    })

    # Return TwiML-style instruction to open stream
    # Exotel uses their own XML dialect — check Exotel docs for exact tag
    return Response(content=f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Connect>
    <Stream url="wss://your-server.com/stream/{call_sid}">
      <Parameter name="track" value="inbound_track"/>
    </Stream>
  </Connect>
</Response>""", media_type="application/xml")
```

**Stream WebSocket — GET /stream/{call_sid}**

Exotel connects here and sends audio frames. See §3 (VAD) for what happens inside.

**Call end webhook — POST /exotel/call-end**

```python
@app.post("/exotel/call-end")
async def call_end(request: Request):
    form = await request.form()
    call_sid = form["CallSid"]
    duration = form.get("Duration", 0)

    await redis.hset(f"call:{call_sid}", mapping={
        "status": "ended",
        "duration": duration,
        "ended_at": time.time(),
    })
    # Pipeline cleans itself up when WebSocket closes
```

---

### 2. Audio Format Handling

Exotel sends **raw linear PCM at 8kHz (16-bit, mono, little-endian)** frames over the WebSocket — not μ-law. Each WebSocket message is a JSON envelope containing a base64-encoded audio payload. This differs from Twilio, which uses μ-law; do not apply `audioop.ulaw2lin()` here.

```python
import audioop, base64, json

def decode_pcm_frame(ws_message: str) -> bytes:
    """
    Exotel stream message shape:
    {
      "event": "media",
      "media": { "track": "inbound", "payload": "<base64 raw PCM>" }
    }
    Returns raw 16-bit PCM bytes at 8kHz (Exotel sends linear PCM, no mulaw decode needed).
    """
    msg = json.loads(ws_message)
    if msg.get("event") != "media":
        return b""
    return base64.b64decode(msg["media"]["payload"])
```

Sarvam STT expects 16kHz — upsample before sending:

```python
pcm_16k = audioop.ratecv(pcm_8k, 2, 1, 8000, 16000, None)[0]
```

---

### 3. Silero VAD — Turn Boundary Detection

Silero VAD runs on every 30ms chunk of **borrower audio only**. When speech has been present and then silence lasts ≥ 500ms, the turn is over.

**Installation:**

```
silero-vad==6.2.1
```

**Per-call VAD handler:**

```python
import torch
import numpy as np

class TurnDetector:
    SILENCE_THRESHOLD_MS = 500   # ms of silence → turn end
    SPEECH_PROB_THRESHOLD = 0.5  # Silero probability cutoff
    CHUNK_MS = 30                # ms per VAD chunk
    SAMPLE_RATE = 16000

    def __init__(self, on_turn_end):
        from silero_vad import load_silero_vad
        self.model = load_silero_vad()
        self.on_turn_end = on_turn_end  # async callback
        self.audio_buffer = b""             # incoming chunk ring buffer
        self.audio_buffer_for_turn = b""    # accumulates speech for current turn
        self.silence_frames = 0
        self.in_speech = False
        self.samples_per_chunk = int(self.SAMPLE_RATE * self.CHUNK_MS / 1000)

    async def feed(self, pcm_16k: bytes):
        self.audio_buffer += pcm_16k

        # Process in 30ms chunks
        while len(self.audio_buffer) >= self.samples_per_chunk * 2:
            chunk = self.audio_buffer[:self.samples_per_chunk * 2]
            self.audio_buffer = self.audio_buffer[self.samples_per_chunk * 2:]

            tensor = torch.frombuffer(chunk, dtype=torch.int16).float() / 32768.0
            prob = self.model(tensor, self.SAMPLE_RATE).item()

            if prob >= self.SPEECH_PROB_THRESHOLD:
                self.in_speech = True
                self.silence_frames = 0
                self.audio_buffer_for_turn += chunk  # accumulate speech frames
            else:
                if self.in_speech:
                    self.silence_frames += 1
                    silence_ms = self.silence_frames * self.CHUNK_MS
                    if silence_ms >= self.SILENCE_THRESHOLD_MS:
                        await self._flush_turn()

    async def _flush_turn(self):
        if not self.audio_buffer_for_turn:
            return
        audio = self.audio_buffer_for_turn
        self.audio_buffer_for_turn = b""
        self.in_speech = False
        self.silence_frames = 0
        await self.on_turn_end(audio)
```

**Silence threshold by language cluster** (tune in production after observing real calls):

| Language | Recommended silence threshold |
|---|---|
| Hindi, Marathi, Gujarati | 400ms |
| Bengali, Odia, Punjabi | 450ms |
| Tamil, Telugu, Kannada, Malayalam | 550ms |

Start with 500ms for all languages. Adjust after reviewing false cuts in call logs.

---

### 4. Sarvam Streaming STT

Sarvam's Streaming STT API uses a WebSocket connection. You open one connection per turn (or keep a persistent connection per call and send turn audio as segments — check their latest API docs).

**Language handling:** Sarvam auto-detects the language from audio. You can also pass a hint. For collections calls, pass the language from call metadata if available (collected at upload time or from the CRM). If unknown, let Sarvam auto-detect on turn 1 and cache the result for the rest of the call.

```python
import websockets, json, asyncio

SARVAM_STT_WS_URL = "wss://api.sarvam.ai/speech-to-text-translate/streaming"

async def transcribe_turn(
    audio_pcm_16k: bytes,
    language_hint: str | None,  # e.g. "hi-IN", "ta-IN", None for auto
    sarvam_api_key: str,
) -> dict:
    """
    Returns:
      { "transcript": "...", "language_code": "hi-IN", "confidence": 0.92 }
    """
    headers = {"Authorization": f"Bearer {sarvam_api_key}"}

    async with websockets.connect(SARVAM_STT_WS_URL, extra_headers=headers) as ws:
        # Send config frame
        config = {
            "model": "saaras:v3",
            "mode": "transcribe",
            "language_code": language_hint or "unknown",
            "sample_rate": 16000,
            "encoding": "pcm_s16le",
        }
        await ws.send(json.dumps({"type": "config", **config}))

        # Stream audio in 100ms chunks
        chunk_size = 16000 * 2 * 100 // 1000  # 100ms of 16kHz 16-bit mono
        for i in range(0, len(audio_pcm_16k), chunk_size):
            await ws.send(audio_pcm_16k[i:i + chunk_size])
            await asyncio.sleep(0)

        # Signal end of audio
        await ws.send(json.dumps({"type": "end_of_audio"}))

        # Collect results
        transcript_parts = []
        language_code = language_hint or "unknown"

        async for message in ws:
            result = json.loads(message)
            if result.get("type") == "partial":
                continue
            if result.get("type") == "final":
                transcript_parts.append(result.get("transcript", ""))
                language_code = result.get("language_code", language_code)
            if result.get("type") == "end":
                break

        return {
            "transcript": " ".join(transcript_parts).strip(),
            "language_code": language_code,
        }
```

> **Note:** Verify exact message envelope format against Sarvam's current API docs before implementation. The above matches their documented streaming protocol but field names may differ in newer versions.

---

### 5. Gemini Flash — Per-Turn Emotion

One API call per borrower turn. Text-only (not audio) — fast, cheap, accurate enough for live guidance.

**Context window:** pass the last 2 turns (agent + borrower) so Gemini understands conversational flow. A short phrase like *"theek hai"* reads as Resignation without context but as Relief after a successful repayment negotiation.

```python
import google.generativeai as genai
import json

EMOTION_PROMPT = """You are analysing a live collections call. 
The borrower just finished speaking.

Conversation so far (last 2 turns):
{context}

Current borrower turn:
"{transcript}"

Language: {language_code}

Classify the borrower's emotional state across exactly these 10 emotions.
Probabilities must sum to exactly 1.0.

Return only valid JSON, no explanation:
{{
  "probabilities": {{
    "Frustration": 0.0, "Distress": 0.0, "Hostility": 0.0,
    "Avoidance": 0.0, "Shame": 0.0, "Cooperation": 0.0,
    "Confusion": 0.0, "Relief": 0.0, "Resignation": 0.0, "Deception": 0.0
  }},
  "emotion": "dominant emotion label",
  "intensity": 0.0,
  "distress_intensity": 0.0,
  "rationale": "one sentence"
}}"""

AGENT_GUIDANCE = {
    "Distress":     "Shift to empathy mode. Acknowledge hardship before any offer.",
    "Hostility":    "Stay calm. If escalation continues, flag supervisor.",
    "Frustration":  "Validate the concern briefly, then redirect to resolution steps.",
    "Avoidance":    "Ask one direct question. Pause and wait for response.",
    "Deception":    "Note inconsistency. Continue factually; do not confront.",
    "Shame":        "Normalise the situation. Avoid blame language.",
    "Confusion":    "Slow down. Confirm understanding after each point.",
    "Relief":       "Reinforce. Confirm agreement and next steps clearly.",
    "Cooperation":  "Build momentum. Move to commitment and next steps.",
    "Resignation":  "Offer structured choice. Avoid open-ended questions.",
}

async def analyse_turn(
    transcript: str,
    language_code: str,
    context: list[dict],   # [{"speaker": "Agent", "text": "..."}, ...]
    gemini_api_key: str,
    openai_api_key: str,   # fallback
) -> dict:
    context_str = "\n".join(
        f"{t['speaker']}: {t['text']}" for t in context[-4:]
    )
    prompt = EMOTION_PROMPT.format(
        transcript=transcript,
        language_code=language_code,
        context=context_str,
    )

    # Tier 1: Gemini Flash
    try:
        genai.configure(api_key=gemini_api_key)
        model = genai.GenerativeModel("gemini-2.5-flash-lite")
        response = await asyncio.wait_for(
            asyncio.to_thread(model.generate_content, prompt),
            timeout=4.0
        )
        result = json.loads(response.text)
        result["guidance"] = AGENT_GUIDANCE.get(result["emotion"], "")
        result["source"] = "gemini_flash"
        return result
    except Exception:
        pass

    # Tier 2: GPT-4o-mini fallback
    try:
        from openai import AsyncOpenAI
        client = AsyncOpenAI(api_key=openai_api_key)
        response = await asyncio.wait_for(
            client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"},
            ),
            timeout=4.0
        )
        result = json.loads(response.choices[0].message.content)
        result["guidance"] = AGENT_GUIDANCE.get(result["emotion"], "")
        result["source"] = "gpt4o_mini"
        return result
    except Exception:
        pass

    # Tier 3: skip turn — do not block the pipeline
    return {"emotion": "Unknown", "guidance": "", "skipped": True}
```

---

### 6. Per-Call Pipeline — Putting It Together

This is the WebSocket handler that runs the full per-turn loop for one live call.

```python
import asyncio
from fastapi import WebSocket

class CallPipeline:
    def __init__(self, call_sid: str, alert_id: str, redis, db):
        self.call_sid = call_sid
        self.alert_id = alert_id
        self.redis = redis
        self.db = db
        self.turn_index = 0
        self.turn_context = []         # last N turns for LLM context
        self.detected_language = None  # cached after turn 1
        self.agent_ws = None           # SlashRTC widget connection

    async def run(self, exotel_ws: WebSocket):
        vad = TurnDetector(on_turn_end=self.on_borrower_turn_end)

        async for raw_message in exotel_ws.iter_text():
            pcm_8k = decode_pcm_frame(raw_message)
            if not pcm_8k:
                continue
            pcm_16k = audioop.ratecv(pcm_8k, 2, 1, 8000, 16000, None)[0]
            await vad.feed(pcm_16k)

    async def on_borrower_turn_end(self, audio_pcm_16k: bytes):
        turn_idx = self.turn_index
        self.turn_index += 1

        # 1. Transcribe
        stt_result = await transcribe_turn(
            audio_pcm_16k,
            language_hint=self.detected_language,
            sarvam_api_key=os.environ["SARVAM_API_KEY"],
        )
        transcript = stt_result["transcript"]
        if not transcript.strip():
            return  # silence / noise, skip

        # Cache language after first real turn
        if not self.detected_language:
            self.detected_language = stt_result["language_code"]

        # 2. Emotion analysis
        emotion_result = await analyse_turn(
            transcript=transcript,
            language_code=self.detected_language,
            context=self.turn_context,
            gemini_api_key=os.environ["GEMINI_API_KEY"],
            openai_api_key=os.environ["OPENAI_API_KEY"],
        )

        # 3. Distress check
        distress_flag = emotion_result.get("distress_intensity", 0) >= 0.80

        # 4. Build turn record
        turn = {
            "call_sid": self.call_sid,
            "alert_id": self.alert_id,
            "turn_index": turn_idx,
            "speaker": "Borrower",
            "transcript": transcript,
            "language_code": self.detected_language,
            "emotion": emotion_result.get("emotion"),
            "intensity": emotion_result.get("intensity"),
            "distress_intensity": emotion_result.get("distress_intensity"),
            "distress_flag": distress_flag,
            "probabilities": emotion_result.get("probabilities", {}),
            "rationale": emotion_result.get("rationale", ""),
            "guidance": emotion_result.get("guidance", ""),
            "timestamp": time.time(),
        }

        # 5. Persist turn
        await self.db.put_item(Item=turn)   # DynamoDB
        await self.redis.publish(           # supervisor dashboard
            f"live:{self.call_sid}",
            json.dumps(turn)
        )

        # 6. Push to agent widget
        if self.agent_ws:
            await self.agent_ws.send_json({"type": "turn", **turn})

        # 7. Distress escalation — push supervisor alert
        if distress_flag:
            alert = {
                "type": "distress_alert",
                "call_sid": self.call_sid,
                "alert_id": self.alert_id,
                "turn_index": turn_idx,
                "distress_score": emotion_result.get("distress_intensity"),
                "transcript": transcript,
            }
            await self.redis.publish("supervisor:alerts", json.dumps(alert))

        # 8. Update context for next turn
        self.turn_context.append({"speaker": "Borrower", "text": transcript})
        if len(self.turn_context) > 6:
            self.turn_context = self.turn_context[-6:]
```

---

### 7. SlashRTC Agent Widget Integration

SlashRTC is a third-party CCaaS platform. There are two integration paths — use whichever their API supports:

**Path A — Custom Panel / CRM Frame (preferred)**

Most CCaaS platforms including SlashRTC support injecting a custom URL as a side panel or CRM frame within the agent desktop. Your widget runs at:

```
https://your-server.com/widget?agent_id={agent_id}&call_sid={call_sid}
```

This is a lightweight React page (or plain HTML) that opens a WebSocket to your server and renders live emotion + guidance as turns come in.

**Path B — Browser Extension**

If SlashRTC doesn't expose a panel API, a Chrome extension can inject your widget as a floating overlay on top of the SlashRTC desktop. More brittle but works universally.

**Widget WebSocket endpoint — GET /widget-ws/{call_sid}**

```python
@app.websocket("/widget-ws/{call_sid}")
async def widget_ws(ws: WebSocket, call_sid: str):
    await ws.accept()

    # Register this connection so CallPipeline can push to it
    pipeline = active_calls.get(call_sid)
    if pipeline:
        pipeline.agent_ws = ws

    # Subscribe to Redis for this call's turns
    pubsub = redis.pubsub()
    await pubsub.subscribe(f"live:{call_sid}")

    try:
        async for message in pubsub.listen():
            if message["type"] == "message":
                await ws.send_text(message["data"])
    except Exception:
        pass
    finally:
        await pubsub.unsubscribe(f"live:{call_sid}")
```

**Widget UI (minimal React component):**

```tsx
// Displays in the SlashRTC side panel or as an overlay
// Updates live as turns come in via WebSocket

function LiveGuidanceWidget({ callSid }: { callSid: string }) {
  const [turn, setTurn] = useState<LiveTurn | null>(null);

  useEffect(() => {
    const ws = new WebSocket(`wss://your-server.com/widget-ws/${callSid}`);
    ws.onmessage = (e) => {
      const data = JSON.parse(e.data);
      if (data.type === "turn") setTurn(data);
    };
    return () => ws.close();
  }, [callSid]);

  if (!turn) return <div className="text-slate-400 text-sm">Listening...</div>;

  return (
    <div className="p-4 rounded-xl border border-slate-200 bg-white space-y-3">
      {turn.distress_flag && (
        <div className="bg-red-50 border border-red-200 text-red-700 rounded-lg px-3 py-2 text-sm font-medium flex items-center gap-2">
          ⚠ Distress escalation — consider flagging supervisor
        </div>
      )}
      <div className="flex items-center gap-3">
        <span
          className="px-3 py-1 rounded-full text-xs font-semibold text-white"
          style={{ backgroundColor: EMOTION_HEX[turn.emotion] }}
        >
          {turn.emotion}
        </span>
        <div className="flex-1 h-2 bg-slate-100 rounded-full">
          <div
            className="h-2 rounded-full"
            style={{
              width: `${turn.intensity * 100}%`,
              backgroundColor: EMOTION_HEX[turn.emotion],
            }}
          />
        </div>
        <span className="text-xs text-slate-500">{Math.round(turn.intensity * 100)}%</span>
      </div>
      <div className="bg-brand-50 border border-brand-200 rounded-lg px-3 py-2 text-sm text-brand-900">
        {turn.guidance}
      </div>
      <div className="text-xs text-slate-400 italic">{turn.rationale}</div>
    </div>
  );
}
```

---

### 8. Supervisor Dashboard

A separate page (`/supervisor`) shows all active calls with their current emotional state. Uses Redis Pub/Sub — every live turn from every call is published to channels the supervisor page subscribes to.

```
/supervisor WebSocket endpoint → subscribes to Redis "supervisor:alerts" + "live:*"
→ renders a card per active call
→ distress alerts bubble to top with red highlight
→ clicking a call opens the full turn history
```

Key fields per active call card:
- Agent name + alert_id
- Current borrower emotion + intensity
- Call duration
- Distress flag (red border + alert icon)
- Turn count

---

### 9. Infrastructure

#### ECS Fargate — RT Server

The RT server needs persistent WebSocket connections. Lambda cannot hold these. ECS Fargate is the right compute.

```
Service:   echoiq-rt-server
Cluster:   echoiq-demo-bucket-rt
Task def:  0.5 vCPU / 1GB RAM per task
           (handles ~20 concurrent calls per task)
Auto-scaling: target tracking on active_connections metric
Min tasks: 2  (for HA)
Max tasks: 20 (covers ~400 concurrent calls)
```

**Container dependencies:**

```
# requirements.txt (RT server)
fastapi==0.115.0
uvicorn[standard]==0.30.0
websockets==13.0
silero-vad==6.2.1
torch==2.3.1+cpu   # CPU-only, for Silero
google-generativeai==0.8.0
openai==1.40.0
aiobotocore==2.13.0
redis[asyncio]==5.0.6
boto3==1.35.0
audioop-lts==0.2.1  # Python 3.13 compat; stdlib audioop on 3.11
```

**Dockerfile:**

```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Pre-download Silero VAD model at build time
RUN python -c "from silero_vad import load_silero_vad; load_silero_vad()"
COPY . .
EXPOSE 8080
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "4"]
```

#### Redis (ElastiCache)

Used for:
- Active call registry (`call:{call_sid}` hash)
- Pub/Sub for live turn events (`live:{call_sid}` channel)
- Supervisor alert stream (`supervisor:alerts` channel)

```
Instance: cache.t4g.small  (ap-south-1)
Engine:   Redis 7.x
```

#### DynamoDB — Turn Log

Stores every real-time turn permanently. Used to reconstruct the real-time session view post-call and for future model training.

```
Table: echoiq_rt_turns
PK: alert_id  (string)
SK: turn_index (number)
Attributes: call_sid, speaker, transcript, language_code, emotion,
            intensity, distress_intensity, distress_flag,
            probabilities (map), guidance, rationale, timestamp
TTL: 90 days
```

#### ALB + ACM

The ECS service sits behind an Application Load Balancer. WebSocket connections need sticky sessions (stickiness enabled on the target group) so a call's audio stream, widget connection, and pipeline state all land on the same task.

```
ALB:             echoiq-rt-alb
Target group:    stickiness enabled, duration 1800s (covers a 30min call)
Certificate:     ACM (your-server.com)
Health check:    GET /health → 200
```

---

### 10. New Lambda — Save RT Turns to Batch Pipeline

When the call ends, a Lambda copies the DynamoDB turn log into the S3 `transcriptions/` format so the batch pipeline can pick it up and run dialect, demographics, voice features, and the full fused model analysis — exactly as today.

```
Trigger:  Exotel call-end webhook OR DynamoDB Streams on echoiq_rt_turns
Lambda:   EchoIQ_rt_to_batch
What it does:
  1. Reads all turns for alert_id from DynamoDB
  2. Reconstructs transcription JSON (same schema as gemini-transcription output)
  3. Writes to s3://echoiq-demo-bucket/transcriptions/{base}.json
  4. Batch pipeline picks up as normal → voice-features → dialect → call-analysis → get-full
```

This means the agent gets live guidance during the call **and** the full post-call report (with librosa features, dialect, demographics, fused AUC output) is still generated afterward — no loss of analytical depth.

---

### 11. Env Vars — RT Server

```bash
# Sarvam
SARVAM_API_KEY=

# Gemini + OpenAI (same as batch)
GEMINI_API_KEY=
GEMINI_MODEL_FLASH=gemini-2.5-flash-lite
OPENAI_API_KEY=
OPENAI_MODEL_TEXT=gpt-4o-mini

# Redis
REDIS_URL=redis://echoiq-rt-redis.xxx.cache.amazonaws.com:6379

# DynamoDB
RT_TURNS_TABLE=echoiq_rt_turns
REGION=ap-south-1

# Exotel
EXOTEL_API_KEY=
EXOTEL_API_TOKEN=
EXOTEL_ACCOUNT_SID=

# Distress
DISTRESS_THRESHOLD=0.80

# VAD tuning (ms)
VAD_SILENCE_THRESHOLD_MS=500
```

---

### 12. End-to-End Latency Budget

Target: **≤ 5 seconds** from borrower turn end to guidance appearing in agent widget.

| Step | Typical latency |
|---|---|
| Silero VAD silence detection | 0ms (already buffering) |
| μ-law decode + upsample | ~1ms |
| Sarvam Streaming STT | 800ms – 1.5s |
| Gemini Flash emotion call | 1.0s – 2.0s |
| Redis publish + WS push | ~10ms |
| **Total** | **~2s – 4s** |

STT and Gemini Flash can run **concurrently** — start streaming audio to Sarvam while VAD is still detecting the turn end, and fire Gemini the moment the final transcript arrives. This brings the realistic worst case to ~3.5s even on a slow Gemini response.

---

### 13. Multi-Language Behaviour

| Scenario | Behaviour |
|---|---|
| Language known from CRM / metadata | Pass as `language_hint` to Sarvam on call start, skip auto-detect |
| Language unknown | Sarvam auto-detects on turn 1, result cached for rest of call |
| Code-switching (e.g. Hindi+English mid-sentence) | Sarvam handles natively; Gemini Flash also handles mixed-language transcripts directly |
| Language changes between calls | No issue — each call is an independent pipeline instance |
| VAD across all languages | Language-agnostic; only the silence threshold matters (see §3) |

---

### 14. What Does Not Change

- All 9 existing Lambdas — unchanged
- S3 bucket layout — unchanged
- Post-call batch pipeline — still runs for every call
- Frontend analysis page (`/calls/:alert_id`) — still shows full post-call report
- Bedrock prompt for Claude Opus 4.7 — still used post-call
- Librosa acoustic features — still extracted post-call
- Dialect + demographics — still run post-call
- Fused AUC model — still evaluated post-call

Real-time is an **additive layer**. The existing system becomes the post-call depth layer; real-time becomes the live guidance layer.

---

### 15. New Components Summary

| Component | Type | Purpose |
|---|---|---|
| `rt-server/` | ECS Fargate (FastAPI) | Core WebSocket server — VAD, STT, emotion, push |
| `rt-server/vad.py` | Python module | Silero VAD turn detector |
| `rt-server/stt.py` | Python module | Sarvam Streaming STT client |
| `rt-server/emotion.py` | Python module | Gemini Flash / GPT-4o-mini emotion calls |
| `rt-server/pipeline.py` | Python module | Per-call pipeline orchestrator |
| `rt-server/main.py` | FastAPI app | WebSocket routes + Exotel webhooks |
| `lambdas/rt-to-batch/` | Lambda (new) | Copies DynamoDB turns to S3 transcriptions/ |
| `frontend/src/pages/SupervisorPage.tsx` | React page | `/supervisor` — all live calls |
| `frontend/src/pages/WidgetPage.tsx` | React page | `/widget?call_sid=X` — agent guidance panel |
| `scripts/deploy_rt_server.py` | Deploy script | Build + push ECR image, update ECS service |
| `infrastructure/ecs-task-def.json` | Config | ECS task definition |
| `infrastructure/dynamodb.py` | Setup script | Create echoiq_rt_turns table |

---

### 16. Open Questions Before Implementation

1. **SlashRTC integration surface** — does SlashRTC support a custom CRM panel URL injection? Or do we build a browser extension? Contact SlashRTC support with this question before building the widget.

2. **Exotel Stream format** — confirm whether Exotel sends separate inbound/outbound WebSocket tracks or a single mixed/stereo stream. This affects whether you can isolate borrower audio or need to run speaker diarisation in real-time.

3. **Sarvam Streaming API access** — confirm API key + streaming endpoint URL. Check whether they have a dedicated streaming endpoint separate from their batch STT endpoint.

4. **Concurrent call volume** — how many simultaneous calls at peak? This sets the ECS min/max task count and Redis instance sizing.

5. **VAD silence threshold tuning** — what language distribution do your calls have? This determines whether 500ms is safe or needs per-language tuning from day one.

6. **Agent consent / TRAI** — real-time processing of live call audio should be covered in your existing call recording consent disclosure. Confirm with legal that the existing consent covers real-time AI analysis.

---

---

## For the Non-Technical Team

> Everything below this line is written for collections ops, product, compliance, and management. No engineering background needed.

---

### 17. What This Actually Means in Plain Language

Right now, EchoIQ works like a dashcam — it records a collections call, and after the call ends, it analyses everything: what the borrower felt, what language they spoke, how stressed they were, and what the agent could have done better. That report is useful for coaching and quality audits.

**What we are building now is different.** Instead of analysing the call after it is over, the system listens during the call and tells the agent what to do — right now, in this moment, while the borrower is still on the line.

Think of it like a co-pilot sitting next to the agent. When the borrower finishes a sentence, the co-pilot whispers: *"She sounds distressed — acknowledge her situation before making any offer."* The agent sees this on their screen within 3–5 seconds of the borrower finishing speaking. They do not have to guess. They do not have to remember training. The guidance is right there.

The full post-call report (with all the detailed analysis) still gets generated after the call ends — nothing is removed. Real-time guidance is an addition, not a replacement.

---

### 18. What Agents Will See

Agents use SlashRTC as their calling interface today. The real-time guidance will appear as a **small panel** on the side of their existing screen — either built into SlashRTC or as a floating overlay. They do not need to install anything new or learn a new tool. It appears automatically when a call connects.

The panel shows three things:

**1. Emotion indicator**
A colour-coded label that updates after every time the borrower speaks. Example:

```
● Distress   ████████░░  78%
```

The colour matches the emotion (red for Distress, amber for Frustration, green for Cooperation, etc.). The bar shows how strongly the borrower is feeling it.

**2. One-line guidance**
A single sentence telling the agent what to do next. This changes every turn based on what the borrower just said. Examples:

- *"Shift to empathy mode. Acknowledge hardship before any offer."*
- *"Validate the concern briefly, then redirect to resolution steps."*
- *"Build momentum. Move to commitment and next steps."*
- *"Slow down. Confirm understanding after each point."*

**3. Distress alert**
If the borrower's distress crosses a critical threshold (set at 80% intensity), a red warning banner appears on the agent's screen:

```
⚠ Distress escalation — consider flagging supervisor
```

This is the same threshold that triggers the supervisor alert in the post-call report — but now it fires during the call, while something can still be done about it.

Agents are **not expected to read the guidance on every turn**. They glance at it the way a driver glances at a GPS — it is there when they need it, invisible when they do not.

---

### 19. What Supervisors Will See

Supervisors get a separate dashboard page (`/supervisor`) that shows every live call happening right now across the team.

Each active call appears as a card showing:
- Agent name and the borrower's alert ID
- Current detected emotion and intensity
- How long the call has been going
- A red border and alert icon if distress has been flagged on that call

Distress-flagged calls automatically rise to the top. A supervisor can see at a glance which calls need attention without listening to any of them. If they click into a card, they can see the full turn-by-turn transcript and emotion history for that call in real time.

This replaces the current process of supervisors either randomly listening in or only finding out about a difficult call after it has already ended.

---

### 20. What Stays the Same for Agents

- They still use SlashRTC to make and receive calls — no change
- They still follow the same call scripts and processes
- The guidance panel is **advisory only** — it never interrupts the call, never speaks, never takes any action
- Agents are not scored or evaluated on whether they follow the guidance — it is a support tool, not a monitoring tool (unless the business later decides otherwise)
- The post-call report still appears in the existing EchoIQ interface after the call ends, exactly as today

---

### 21. Language Support

The system supports all major Indian languages used in the company's collections portfolio:

Hindi · Marathi · Tamil · Telugu · Bengali · Gujarati · Kannada · Malayalam · Odia · Punjabi · English

It also handles **code-switching** — when a borrower switches between Hindi and English mid-sentence, or uses Marathi words inside a Hindi sentence, the system recognises this and still produces an accurate transcript and emotion reading. This is one of the reasons we chose Sarvam's speech-to-text over other providers — it was built specifically for Indian languages and Indian telecom audio quality.

The emotion analysis (handled by Gemini Flash) also reads regional language transcripts directly without needing to translate them to English first. This saves time and preserves nuance that would be lost in translation.

---

### 22. Data, Privacy, and Compliance

**Where does the audio go?**
Audio is streamed in real time from Exotel to our processing server, which runs in AWS Mumbai (ap-south-1). Audio is processed in memory — it is not stored anywhere permanently in the real-time path. Only the text transcript and emotion scores per turn are saved to our database.

**Where is data stored?**
All data — transcripts, emotion scores, call metadata — is stored in AWS Mumbai. Nothing leaves India.

**Who can see the transcripts?**
Only authorised staff with access to the EchoIQ interface. The same access controls that apply to the existing post-call reports apply here.

**PII masking**
The system automatically masks account numbers, phone numbers, and CIF IDs in all transcripts before they are stored — the same masking that already runs in the post-call pipeline.

**Regulatory position**
Call recording consent is already disclosed to borrowers at the start of calls (as required by TRAI). Real-time AI analysis of call audio falls under the same disclosure. However, legal should confirm that the existing consent language explicitly covers AI-based analysis, not just recording — this is item 6 in the Open Questions list above.

**Retention**
Real-time turn data (transcripts + emotion scores) is retained for 90 days in our database, after which it is automatically deleted. The post-call report (which includes the full analysis) is retained according to the company's existing data retention policy.

---

### 23. Expected Impact on Collections Outcomes

These are directional estimates based on industry benchmarks for similar AI-assisted collections tools. the company should run a 30-day A/B trial (agents with guidance vs. agents without) to measure actual impact.

| Metric | Expected direction | Reasoning |
|---|---|---|
| Right-party contact rate | Neutral (same dialling) | Real-time guidance does not affect who gets called |
| Promise-to-pay rate | +5–15% | Agents de-escalate distressed borrowers faster, keep more calls productive |
| Call handle time | -5–10% | Agents spend less time recovering from poor responses; fewer calls go hostile |
| Distress escalation interventions | Measurable increase | Supervisors now see live alerts — more actual interventions happen |
| Agent ramp time (new hires) | -20–30% | New agents get real-time guidance from day one instead of relying solely on training |
| CSAT / borrower complaints | Reduction expected | Agents respond more empathetically because they are told to, not just hoped to |

---

### 24. Rollout Plan (Suggested)

This is a suggested phasing. the company ops and product should adjust based on team readiness and capacity.

**Phase 1 — Pilot (Weeks 1–4)**
- Deploy real-time server infrastructure (ECS, Redis, DynamoDB)
- Integrate with Exotel Stream and Sarvam STT
- Build and test the agent guidance widget in a staging SlashRTC environment
- Pilot with 5–10 volunteer agents on a single collections queue
- Collect feedback: is the guidance timing right? Is the language accurate? Is the UI distracting or helpful?

**Phase 2 — Calibration (Weeks 5–8)**
- Adjust VAD silence thresholds based on real call data
- Tune the distress threshold (currently 0.80) based on supervisor feedback — are alerts firing too often or not enough?
- Train agents on how to use the guidance panel (30-minute session recommended)
- Build supervisor dashboard and train team leads

**Phase 3 — Full Rollout (Weeks 9–12)**
- Roll out to all collections agents on supported queues
- Enable supervisor dashboard for all team leads
- Begin A/B measurement against control group
- Set up alerting for system health (latency spikes, STT errors, Gemini failures)

**Phase 4 — Iteration (Month 4+)**
- Review A/B results — adjust guidance text per emotion if certain messages are not working
- Explore adding borrower sentiment trend over the call (not just the last turn)
- Consider surfacing account history from the CRM alongside the guidance panel

---

### 25. Cost Estimates — Detailed Breakdown

---

#### Assumptions

All calculations are based on the following baseline. Adjust the numbers in each section if your actual volume differs.

| Parameter | Value used | Notes |
|---|---|---|
| Calls per day | 500 | Active collection days |
| Working days per month | 26 | Excludes Sundays + public holidays |
| Calls per month | **13,000** | 500 × 26 |
| Average call duration | 4 minutes | Mix of short and long calls |
| Borrower net speech per call | 1.5 minutes | After VAD strips silence and agent turns — roughly 35–40% of call duration |
| Borrower turns per call | 15 | ~6–8 seconds average per turn |
| Total borrower turns per month | **195,000** | 15 × 13,000 |
| Total borrower audio per month | **19,500 minutes** | 1.5 min × 13,000 calls |
| Peak concurrent calls | 50 | Typically 10am–1pm and 4pm–7pm IST |
| Average tokens per LLM input | 650 | Prompt template + last 2 turns context + current transcript |
| Average tokens per LLM output | 200 | JSON with probabilities, emotion, rationale |
| LLM fallback rate (Flash → GPT-4o-mini) | 10% | Gemini 503s, timeouts |
| USD to INR exchange rate | ₹95.07 | Updated May 2026 — update monthly |

---

#### A. Sarvam Streaming STT

**Pricing source:** Sarvam AI pricing page (verify current rate — pricing may change)
**Model:** Saaras v3 with `mode="transcribe"` — Saarika v2.5 will be deprecated soon; Saaras v3 is the current recommended model
**Rate:** ₹30/hour of audio processed (**~$0.0053/min** at ₹95.07/USD)

> Sarvam charges per hour of audio sent to their API. We only send borrower-side audio (VAD has already stripped agent speech and silence before it reaches Sarvam). This keeps costs significantly lower than charging for full call duration.

| Item | Calculation | Value |
|---|---|---|
| Borrower audio per month | 13,000 calls × 1.5 min | 19,500 minutes |
| Rate | ₹30/hr = ₹0.50/min | ₹0.50 / minute |
| **Monthly cost (INR)** | 19,500 × ₹0.50 | **₹9,750** |
| **Monthly cost (USD)** | ₹9,750 ÷ ₹95.07 | **$102.56** |
| Per call cost | ₹9,750 / 13,000 | **₹0.75 / call** |

> **Sensitivity:** If average call duration is 6 minutes instead of 4, borrower audio rises to ~29,250 min/month → ₹14,625 (~$153.84). Always verify Sarvam's current pricing tier — volume discounts may apply above 50,000 minutes/month.

---

#### B. Gemini Flash Lite — Emotion Analysis (Primary)

**Pricing source:** Google AI Studio / Vertex AI pricing page
**Model:** `gemini-2.5-flash-lite` *(Gemini 2.0 Flash reached end-of-life June 1 2026 — use 2.5 Flash Lite which has the same price point and is fully supported)*
**Rate:** $0.10 per 1 million input tokens · $0.40 per 1 million output tokens

| Item | Calculation | Value |
|---|---|---|
| Turns handled by Gemini Flash Lite (90%) | 195,000 × 0.90 | 175,500 turns |
| Input tokens per turn | 650 tokens | Prompt + context + transcript |
| Output tokens per turn | 200 tokens | JSON emotion response |
| Total input tokens | 175,500 × 650 | 114,075,000 tokens (114.1M) |
| Total output tokens | 175,500 × 200 | 35,100,000 tokens (35.1M) |
| Input cost | 114.1M × ($0.10 / 1M) | $11.41 |
| Output cost | 35.1M × ($0.40 / 1M) | $14.04 |
| **Monthly cost (USD)** | $11.41 + $14.04 | **$25.45** |
| **Monthly cost (INR)** | $25.45 × ₹95.07 | **₹2,419** |
| Per turn cost | $25.45 / 175,500 | **$0.000145 / turn** |

---

#### C. GPT-4o-mini — Emotion Analysis (Fallback)

**Pricing source:** OpenAI platform pricing page
**Model:** `gpt-4o-mini`
**Rate:** $0.15 per 1 million input tokens · $0.60 per 1 million output tokens

Fallback fires when Gemini returns a 503, times out (>4s), or returns invalid JSON. Estimated at 10% of turns.

| Item | Calculation | Value |
|---|---|---|
| Turns handled by GPT-4o-mini (10%) | 195,000 × 0.10 | 19,500 turns |
| Input tokens per turn | 650 tokens | Same prompt structure |
| Output tokens per turn | 200 tokens | Same JSON output |
| Total input tokens | 19,500 × 650 | 12,675,000 tokens (12.7M) |
| Total output tokens | 19,500 × 200 | 3,900,000 tokens (3.9M) |
| Input cost | 12.7M × ($0.15 / 1M) | $1.90 |
| Output cost | 3.9M × ($0.60 / 1M) | $2.34 |
| **Monthly cost (USD)** | $1.90 + $2.34 | **$4.24** |
| **Monthly cost (INR)** | $4.24 × ₹95.07 | **₹403** |

---

#### D. ECS Fargate — Real-Time Server

**Pricing source:** AWS pricing (ap-south-1)
**Rate:** $0.04556 per vCPU-hour · $0.00499 per GB-hour *(ap-south-1; us-east-1 is ~$0.04048/$0.004445 — original doc used wrong region rates)*

Task size: 0.5 vCPU, 1 GB RAM. Each task handles ~20 concurrent calls. Minimum 2 tasks run 24/7 for high availability. During peak hours (50 concurrent calls → 3 tasks needed), a third task spins up.

**Baseline — 2 tasks × 24 hours × 30 days:**

| Resource | Calculation | Cost |
|---|---|---|
| vCPU | 2 tasks × 0.5 vCPU × 720 hrs × $0.04556 | $32.80 |
| Memory | 2 tasks × 1 GB × 720 hrs × $0.00499 | $7.18 |
| **Baseline subtotal** | | **$39.98** |

**Peak autoscaling — 1 extra task × 8 hrs/day × 26 days:**

| Resource | Calculation | Cost |
|---|---|---|
| vCPU | 1 task × 0.5 vCPU × 208 hrs × $0.04556 | $4.74 |
| Memory | 1 task × 1 GB × 208 hrs × $0.00499 | $1.04 |
| **Peak subtotal** | | **$5.78** |

| **Total ECS (USD)** | $39.98 + $5.78 | **$45.76** |
|---|---|---|
| **Total ECS (INR)** | $45.76 × ₹95.07 | **₹4,350** |

---

#### E. ElastiCache Redis

**Pricing source:** AWS ElastiCache pricing (ap-south-1)
**Instance:** `cache.t4g.small`
**Rate:** $0.034 per hour (single node, no replication)

> For production HA, use a primary + replica pair — doubles this cost. Recommended for a collections platform.

| Scenario | Calculation | Monthly cost |
|---|---|---|
| Single node | $0.034 × 720 hrs | $24.48 (~₹2,327) |
| Primary + replica (recommended) | $0.068 × 720 hrs | $48.96 (~₹4,655) |

**Using single node for this estimate:** **$24.48 / ₹2,327**

---

#### F. DynamoDB — Turn Log

**Pricing source:** AWS DynamoDB on-demand pricing (ap-south-1)
**Mode:** On-demand (pay per request)
**Rate:** $0.7423 per million Write Request Units · $0.1484 per million Read Request Units · $0.285 per GB storage
*(AWS cut on-demand DynamoDB prices by 50% in November 2024 — original doc used pre-cut rates)*

Each turn = 1 write. Reads come from the supervisor dashboard and widget refreshes (~3 reads per turn on average).

| Item | Calculation | Cost |
|---|---|---|
| Write Request Units | 195,000 turns × 1 WRU | 0.195M WRU |
| Write cost | 0.195M × $0.7423 | $0.14 |
| Read Request Units | 195,000 × 3 reads | 0.585M RRU |
| Read cost | 0.585M × $0.1484 | $0.09 |
| Storage (90-day TTL) | 195,000 × ~1KB × 3 months = ~570MB | $0.16 |
| **Monthly cost (USD)** | $0.14 + $0.09 + $0.16 | **$0.39** |
| **Monthly cost (INR)** | $0.39 × ₹95.07 | **₹37** |

> DynamoDB is essentially negligible at this scale. Even at 10× volume it stays under ₹500/month.

---

#### G. Application Load Balancer (ALB)

**Pricing source:** AWS ALB pricing (ap-south-1)
**Rate:** $0.027 per ALB-hour + $0.008 per LCU-hour *(ap-south-1 carries a regional premium over us-east-1's $0.0225/hr; LCU rate is the same globally)*

ALB handles WebSocket connections from Exotel (audio stream) and SlashRTC widget (guidance push). LCU consumption is low because messages are small JSON payloads, not large HTTP requests.

| Item | Calculation | Cost |
|---|---|---|
| Fixed hourly charge | $0.027 × 720 hrs | $19.44 |
| LCU (estimated ~2 LCU average) | 2 × $0.008 × 720 hrs | $11.52 |
| **Monthly cost (USD)** | $19.44 + $11.52 | **$30.96** |
| **Monthly cost (INR)** | $30.96 × ₹95.07 | **₹2,944** |

---

#### H. NAT Gateway

**Pricing source:** AWS NAT Gateway pricing (ap-south-1)
**Rate:** $0.056 per hour + $0.056 per GB data processed *(confirmed ap-south-1 rate — original doc used us-east-1's $0.045, which is ~24% lower)*

ECS tasks in private subnets need a NAT Gateway to reach external APIs (Sarvam, Gemini, OpenAI). The main data cost is outbound audio chunks sent to Sarvam STT.

| Item | Calculation | Cost |
|---|---|---|
| Hourly charge | $0.056 × 720 hrs | $40.32 |
| Data processed (audio to Sarvam) | 19,500 min × ~3.7 MB/min ≈ 72 GB | $4.03 |
| Data processed (LLM API calls) | ~2 GB (JSON payloads, negligible) | $0.11 |
| **Monthly cost (USD)** | $40.32 + $4.14 | **$44.46** |
| **Monthly cost (INR)** | $44.46 × ₹95.07 | **₹4,227** |

> NAT Gateway fixed cost is the dominant item here. If cost is a concern, ECS tasks can be placed in a public subnet with a security group that restricts inbound — eliminates the $40.32/month fixed charge. Not recommended for a production financial-data system but worth noting.

---

#### I. CloudWatch Logs

**Pricing source:** AWS CloudWatch pricing (ap-south-1)
**Rate:** $0.76 per GB ingested · $0.033 per GB stored per month

ECS tasks emit structured logs (turn events, STT responses, LLM calls, errors). Estimated ~5 GB/month ingested.

| Item | Calculation | Cost |
|---|---|---|
| Log ingestion | 5 GB × $0.76 | $3.80 |
| Log storage (30-day retention) | 5 GB × $0.033 | $0.17 |
| **Monthly cost (USD)** | | **$3.97** |
| **Monthly cost (INR)** | $3.97 × ₹95.07 | **₹377** |

---

#### J. rt-to-batch Lambda (New)

**Rate:** AWS Lambda free tier covers 1M invocations + 400,000 GB-seconds/month

This Lambda fires once per call end to copy real-time turn data into S3 for the batch pipeline.

| Item | Calculation | Cost |
|---|---|---|
| Invocations | 13,000/month | Within free tier |
| GB-seconds | 13,000 × 0.128 GB × 5 sec = 8,320 GB-sec | Within free tier |
| **Monthly cost** | | **$0 (free tier)** |

---

#### K. Exotel Stream API

Exotel charges for the Stream API on top of your existing call tariff. The exact rate depends on your Exotel contract and plan. **This must be confirmed with your Exotel account manager.**

Typical Exotel Stream pricing in India ranges from ₹0.50–₹2.00 per minute of streamed audio, charged per call minute (not per borrower-speech minute).

| Scenario | Rate | Monthly estimate |
|---|---|---|
| Conservative | ₹0.50/min × 4 min × 13,000 calls | **₹26,000** |
| Moderate | ₹1.00/min × 4 min × 13,000 calls | **₹52,000** |
| High | ₹2.00/min × 4 min × 13,000 calls | **₹1,04,000** |

> This is the single largest unknown in the cost model. Negotiate the streaming rate explicitly with Exotel — it is separate from per-minute call charges. If the rate is high, evaluate whether to use Exotel's recording + post-call delivery instead (which removes real-time capability) or switch to SIP-based audio capture (more engineering, no per-minute stream charge).

---

#### Full Monthly Cost Summary

All figures in INR at ₹95.07/USD (May 2026). Exotel Stream at moderate rate (₹1.00/min). Models updated: Saarika v2 → Saaras v3, Gemini 2.0 Flash → Gemini 2.5 Flash Lite. DynamoDB rates reflect November 2024 50% price cut. NAT Gateway and Fargate rates corrected to ap-south-1.

| # | Component | USD/month | INR/month | Per call (INR) |
|---|---|---|---|---|
| A | Sarvam STT — Saaras v3 | $102.56 | ₹9,750 | ₹0.75 |
| B | Gemini 2.5 Flash Lite (emotion, 90% turns) | $25.45 | ₹2,419 | ₹0.19 |
| C | GPT-4o-mini (fallback, 10% turns) | $4.24 | ₹403 | ₹0.031 |
| D | ECS Fargate (RT server) | $45.76 | ₹4,350 | ₹0.33 |
| E | ElastiCache Redis | $24.48 | ₹2,327 | ₹0.18 |
| F | DynamoDB (turn log) | $0.39 | ₹37 | ₹0.003 |
| G | ALB | $30.96 | ₹2,944 | ₹0.23 |
| H | NAT Gateway | $44.46 | ₹4,227 | ₹0.33 |
| I | CloudWatch Logs | $3.97 | ₹377 | ₹0.029 |
| J | rt-to-batch Lambda | $0.00 | ₹0 | ₹0.00 |
| K | Exotel Stream API | — | ₹52,000 | ₹4.00 |
| | **Total (infra only, ex-Exotel)** | **$282.27** | **₹26,834** | **₹2.06** |
| | **Total (including Exotel moderate)** | — | **₹78,834** | **₹6.06** |

---

#### What Drives Cost at Scale

Exotel Stream dominates at moderate rates. On the infra side, NAT Gateway and ALB are the largest fixed costs regardless of call volume. Sarvam STT scales linearly with call volume and becomes the dominant variable cost above ~20,000 calls/month.

| Volume (calls/day) | Infra only (ex-Exotel) | With Exotel (₹1/min) | Per call total |
|---|---|---|---|
| 200 calls/day (5,200/month) | ~₹18,700 | ~₹39,500 | ~₹7.60 |
| 500 calls/day (13,000/month) | ~₹26,835 | ~₹78,835 | ~₹6.06 |
| 1,000 calls/day (26,000/month) | ~₹40,300 | ~₹1,44,300 | ~₹5.55 |
| 2,000 calls/day (52,000/month) | ~₹67,400 | ~₹2,75,400 | ~₹5.30 |

> Fixed costs (ECS baseline, ALB, NAT, Redis) spread over more calls as volume grows — cost per call falls. Variable costs (Sarvam, Gemini) scale linearly.

---

#### Comparison: Existing Batch Pipeline vs Real-Time Addition

| | Batch pipeline (existing) | Real-time addition (new) |
|---|---|---|
| Monthly cost at 500 calls/day | ~₹14,000–₹20,000 | ~₹26,835 (ex-Exotel) |
| What you get | Full post-call report | Live guidance per turn |
| Cost per call | ~₹1.08–₹1.54 | ~₹2.06 (ex-Exotel) |
| Latency | 65–110 seconds post-call | 3–5 seconds per turn |

Both pipelines run simultaneously. Total system cost at 500 calls/day (excluding Exotel Stream) is approximately **₹41,000–₹47,000/month**.

---

#### Important Notes and Caveats

1. **Exchange rate:** All INR figures use ₹95.07/USD (May 2026). Update this when calculating actuals — the rupee fluctuates.

2. **Sarvam pricing:** Saarika v2.5 will be deprecated soon — the architecture uses Saaras v3 with `mode="transcribe"`. Rate is ₹30/hour of audio (~$0.0053/min at ₹95.07). Verify current rates directly with Sarvam. Volume tiers and enterprise pricing may significantly reduce this line item above 50,000 minutes/month.

3. **Gemini Flash Lite pricing:** The architecture uses Gemini 2.5 Flash Lite ($0.10/1M input, $0.40/1M output). **Gemini 2.0 Flash reached end-of-life June 1 2026 — do not use it.** If upgrading to full Gemini 2.5 Flash for better accuracy, output token cost rises to $2.50/1M — revise cost estimates B significantly upward. Check Google AI Studio pricing page before go-live.

4. **Exotel Stream:** The single biggest unknown. Get a written rate from your Exotel account manager before committing to this architecture. If Exotel Stream rates are prohibitive, the alternative is SIP-based audio capture (your server joins the call as a SIP endpoint directly) — no per-minute charge, but more engineering work.

5. **These are operating costs only.** One-time engineering and setup costs (development time, testing, initial deployment) are not included here.

6. **No GST included.** AWS charges 18% GST on Indian accounts. Add 18% to all AWS line items (D through J) for actual invoice amounts.

7. **Sarvam and Gemini are USD-billed.** You will pay in USD + applicable taxes/forex fees depending on your payment method.

---

### 26. Glossary — Terms Used in This Document

| Term | What it means |
|---|---|
| **VAD** (Voice Activity Detection) | Software that listens to audio and detects when someone is speaking vs. when there is silence. Used to know when the borrower has finished a sentence. |
| **STT** (Speech-to-Text) | Converts spoken audio into written text. We use Sarvam's STT because it is built for Indian languages. |
| **Sarvam** | An Indian AI company that makes speech and language tools specifically for Indian languages. Their STT handles Hindi, Tamil, Telugu, and 8 other Indian languages. |
| **Silero VAD** | A specific VAD software model — small, fast, works on standard computer hardware, accurate on noisy phone call audio. |
| **Gemini 2.5 Flash Lite** | Google's fast, cost-efficient AI model. Used here to classify the borrower's emotion from their transcribed speech. Responds in 1–2 seconds. Replaces Gemini 2.0 Flash which reached end-of-life June 2026. |
| **ECS Fargate** | AWS cloud computing service. Runs our real-time server software 24/7 without needing a physical server. Scales automatically. |
| **Redis** | An in-memory database used as a fast message relay — turns detected on one call are instantly broadcast to the supervisor dashboard. |
| **DynamoDB** | AWS's database service. Stores every borrower turn (transcript + emotion scores) for every call. |
| **Exotel** | the company's telephony provider — handles the PSTN (phone network) side of collections calls. |
| **SlashRTC** | The agent desktop software that agents use to make and receive calls. The real-time guidance panel appears inside or alongside SlashRTC. |
| **Turn** | One continuous speech segment from the borrower. When the borrower finishes speaking and there is a pause, that is the end of a turn. The system analyses one turn at a time. |
| **Distress threshold** | The intensity level (set at 80%) above which the system considers a borrower to be in significant distress and fires a supervisor alert. |
| **Code-switching** | When a speaker mixes two languages mid-sentence — e.g. "Main theek hoon but payment abhi possible nahi hai." Common in Indian collections calls. |
| **Batch pipeline** | The existing EchoIQ system that analyses a call after it ends. Produces the full post-call report with dialect, demographics, voice features, and the fused model output. |
| **Real-time pipeline** | The new system described in this document. Analyses each borrower turn during the call and pushes guidance to the agent instantly. |
| **Fused AUC model** | The accuracy measurement from the hackathon — proves that combining voice features with text-based emotion analysis is more accurate than text alone. Still runs post-call. |
| **PII masking** | Automatically hiding sensitive information (account numbers, phone numbers) in transcripts so they are not stored in plain text. |
| **TRAI** | Telecom Regulatory Authority of India. Sets rules about call recording consent and data handling for telecom services. |
