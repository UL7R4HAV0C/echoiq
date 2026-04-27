# EchoIQ — Frontend

React 18 SPA for analysing collections calls — emotion detection, dialect, demographics, distress escalation, and turn-by-turn coaching guidance.

---

## Tech Stack

| Layer | Tool | Version |
|---|---|---|
| Build tool | Vite | 6.0.7 |
| UI framework | React | 18.3.1 |
| Language | TypeScript | 5.7.3 (strict) |
| Styling | Tailwind CSS | 3.4.17 |
| Charts | Nivo (`@nivo/bar` + `@nivo/line`) | 0.88.0 |
| Routing | React Router | v6.28.0 |
| HTTP | axios | 1.7.9 |
| Icons | lucide-react | 0.469.0 |
| CSS utilities | clsx + tailwind-merge | 2.1.1 / 2.6.0 |
| Font | Space Grotesk (Google Fonts) | 400 / 500 / 600 / 700 |
| Node image | `node:20-alpine` (Docker) | — |
| Package manager (container) | pnpm 9 | — |

---

## Local Development (Docker)

The frontend runs inside Docker. The backend is AWS Lambda — no local backend container.

**Start the dev server:**

```bash
# Git Bash — run from repo root
docker compose up frontend
```

Opens at **http://localhost:5173**.

**Apply code changes:**

```bash
# Git Bash
docker compose restart frontend
```

There is no hot-reload watcher. Every code change requires a manual restart.

**Stop:**

```bash
docker compose down
```

### How Docker is configured

`docker-compose.yml` (repo root):
```yaml
services:
  frontend:
    build:
      context: ./frontend
      dockerfile: Dockerfile.dev
    container_name: echoiq-demo-bucket-frontend
    ports:
      - "5173:5173"
    volumes:
      - ./frontend:/app          # host source mounted into container
      - /app/node_modules        # container node_modules kept isolated
    env_file:
      - path: ./frontend/.env
        required: false
    restart: unless-stopped
```

`frontend/Dockerfile.dev`:
```dockerfile
FROM node:20-alpine
WORKDIR /app
RUN npm install -g pnpm@9 && pnpm config set store-dir /root/.pnpm-store
COPY package.json ./
RUN pnpm install
COPY . .
EXPOSE 5173
CMD ["pnpm", "dev"]
```

Vite is configured to bind to `0.0.0.0:5173` so the container port is reachable from the host.

---

## Environment Variables

All vars prefixed `VITE_` — Vite injects these at build time via `import.meta.env.*`.

| Variable | Description |
|---|---|
| `VITE_UPLOAD_API_URL` | Base URL for the upload API Gateway (POST /upload, GET /presigned-url, etc.) |
| `VITE_RESULTS_API_URL` | Base URL for the results API Gateway (GET /full, GET /list, GET /summary) |

**Files:**

| File | When used |
|---|---|
| `.env` | Local dev (loaded by Docker via `env_file`) |
| `.env.production` | Production build (`vite build` picks this up automatically) |
| `.env.example` | Template — copy to `.env` and fill in |

---

## Production Build & Deploy

```powershell
# PowerShell — from repo root
python scripts/deploy_frontend.py
```

This runs `vite build` (TypeScript compile + bundle into `dist/`), syncs `dist/` to S3 bucket `echoiq-demo-bucket`, and invalidates the CloudFront distribution.

---

## Project Structure

```
frontend/
├── index.html               # entry point — Space Grotesk font loaded here
├── vite.config.ts           # Vite config, @/ alias → ./src, host 0.0.0.0
├── tailwind.config.ts       # brand.* color tokens, Space Grotesk as default sans
├── tsconfig.json            # strict TS, ESNext, @/* path alias
├── postcss.config.js        # tailwindcss + autoprefixer
├── Dockerfile.dev           # node:20-alpine, pnpm 9
├── .env                     # VITE_* vars (git-ignored)
├── .env.production          # production VITE_* vars (git-ignored)
├── .env.example             # template
└── src/
    ├── main.tsx             # React root, BrowserRouter
    ├── App.tsx              # Routes: / | /upload | /calls/:alert_id
    ├── index.css            # @tailwind directives, global body styles
    ├── lib/
    │   ├── api.ts           # axios instances + all API calls
    │   ├── types.ts         # all TypeScript interfaces
    │   ├── utils.ts         # cn(), emotion/sentiment/confidence style maps, voice feature helpers
    │   └── sampleCalls.ts   # SAMPLE_CALLS array for demo chips
    ├── components/
    │   ├── TopBar.tsx
    │   ├── ui/
    │   │   ├── Badge.tsx
    │   │   └── Spinner.tsx
    │   ├── calls/
    │   │   ├── CallsTable.tsx
    │   │   └── CallCard.tsx
    │   ├── upload/
    │   │   ├── UploadZone.tsx
    │   │   ├── SampleChips.tsx
    │   │   └── ProcessingSpinner.tsx
    │   └── analysis/
    │       ├── PageHeader.tsx
    │       ├── TabBar.tsx
    │       ├── AudioPlayer.tsx
    │       ├── turn/
    │       │   ├── AgentTurnRow.tsx
    │       │   ├── BorrowerTurnCard.tsx
    │       │   └── FeatureBars.tsx
    │       └── tabs/
    │           ├── OverviewTab.tsx
    │           ├── TurnByTurnTab.tsx
    │           ├── EmotionalArcTab.tsx
    │           └── PreprocessingTab.tsx
    └── pages/
        ├── HomePage.tsx
        ├── UploadPage.tsx
        └── CallAnalysisPage.tsx
```

---

## Routing

| Route | Page | Description |
|---|---|---|
| `/` | `HomePage` | Call list with stat strip |
| `/upload` | `UploadPage` | Upload audio or transcript JSON |
| `/calls/:alert_id` | `CallAnalysisPage` | Full call analysis, 4 tabs |

`App.tsx` wraps all routes in a `min-h-screen bg-slate-50` div. `TopBar` is always rendered above the routes.

---

## Design System

### Font

**Space Grotesk** — loaded via Google Fonts in `index.html`. Applied globally as `fontFamily.sans` in `tailwind.config.ts`.

| Size | Use |
|---|---|
| `text-xs` | Labels, meta, timestamps |
| `text-sm` | Body text, table content |
| `text-base` | Card content |
| `text-xl` / `text-2xl` | Page headings |
| Weight 400 | Body |
| Weight 500 | Labels |
| Weight 600 | Headings |
| Weight 700 | Logo |

### Color Tokens

Custom `brand.*` tokens defined in `tailwind.config.ts`:

| Token | Hex | Use |
|---|---|---|
| `brand-50` | `#EFF6FF` | Row hover bg, upload zone fill, header bg, badge backgrounds |
| `brand-100` | `#DBEAFE` | Subtle section backgrounds |
| `brand-200` | `#BFDBFE` | Upload zone dashed border, progress bars |
| `brand-300` | `#93C5FD` | Secondary badges, icon fills |
| `brand-600` | `#2563EB` | Primary — buttons, active tab underline, active nav, "IQ" in logo |
| `brand-700` | `#1D4ED8` | Button hover state |
| `brand-900` | `#1E3A8A` | Deep emphasis, headings on accent backgrounds |

Supporting Tailwind slate tokens used throughout:

| Token | Use |
|---|---|
| `slate-50` | Page background |
| `slate-200` | Borders throughout |
| `slate-500` | Muted text |
| `slate-900` | Primary text |

### Border Radius

| Class | Px | Applied to |
|---|---|---|
| `rounded-xl` | 12px | Cards, call rows, upload zone, tab panels |
| `rounded-lg` | 8px | Inputs, buttons, small cards |
| `rounded-full` | pill | All badges and chips |

### Shadows & Borders

- Most elements: `border border-slate-200` — no shadow at rest
- Cards: `hover:shadow-sm` on hover only
- No heavy drop shadows anywhere

### Spacing

- Card padding: `p-5` or `p-6`
- Card gap: `gap-5` or `gap-6`
- Call row: `py-4 px-6`
- Page max width: `max-w-5xl` (home, analysis) · `max-w-lg` (upload)
- Page padding: `px-6 py-8` (home) · `px-6 py-12` (upload)

### Emotion Colours (`EMOTION_HEX` in `utils.ts`)

| Emotion | Hex |
|---|---|
| Frustration | `#f59e0b` (amber) |
| Distress | `#ef4444` (red) |
| Hostility | `#dc2626` (dark red) |
| Avoidance | `#f97316` (orange) |
| Shame | `#8b5cf6` (purple) |
| Cooperation | `#22c55e` (green) |
| Confusion | `#06b6d4` (cyan) |
| Relief | `#10b981` (emerald) |
| Resignation | `#6b7280` (gray) |
| Deception | `#b91c1c` (dark red) |

Each emotion also has a `EMOTION_STYLE` entry with `bg`, `text`, `border`, and `leftBorder` Tailwind classes used for card borders and badges.

---

## Pages

### TopBar (`src/components/TopBar.tsx`)

Sticky `h-14` white bar, `border-b border-slate-200`, `z-50`.

- Left: **EchoIQ** logo — "Echo" in `slate-900`, "IQ" in `brand-600`, Space Grotesk bold `text-xl`
- On `/calls/:alert_id`: `← Back` link appears left of logo
- Right: **Upload Call** button (`bg-brand-600 rounded-lg`) — home page only; hidden on analysis page

---

### Home Page — Call List (`/`)

#### Stat Strip (4 cards in `grid-cols-4`)

Each card: `rounded-xl p-5`, icon in `w-11 h-11 rounded-lg`, large number in `text-2xl font-semibold`.

| Card | Icon | Colour | Data source |
|---|---|---|---|
| Total Calls | `Phone` | `bg-brand-50` / `text-brand-600` | `summary.total_cases` |
| Distress Escalations | `AlertTriangle` | `bg-red-50` / `text-red-500` | `summary.distress_escalation_count` |
| Negative Sentiment | `TrendingDown` | `bg-amber-50` / `text-amber-500` | `summary.by_sentiment['Negative']` |
| Top Emotion | `Zap` | `bg-brand-100` / `text-brand-700` | Most frequent in `summary.by_emotion` |

Data comes from `GET /summary` via `getSummary()`.

#### Call Cards (`CallCard.tsx`)

Each call is a full-width `<Link>` card:

- **Shape**: `rounded-xl py-4 px-6 bg-white border border-slate-200`
- **Hover**: `hover:border-brand-200 hover:bg-brand-50 hover:shadow-sm`
- **Distress row**: `border-l-4 border-l-red-500` (added when `distress_escalation: true`)

**Left section:**
- `PhoneCall` icon in `bg-brand-50` square
- `alert_id` (mono, bold)
- "Escalated" red badge with `AlertTriangle` icon (if distress)

**Sub-row:**
- `account_holder_name` · `total_duration` (with Clock icon) · `call_time` · `language_code` chip (`bg-slate-100`) · `dialect_group` chip (`bg-brand-50 text-brand-600`)

**Right badges (in order):**
- Dominant emotion — colour from `EMOTION_STYLE`
- Overall sentiment — colour from `SENTIMENT_STYLE` (hidden on mobile)
- "High stress" — `bg-red-50 text-red-600` (shown only when `customer_stress === 'high'`, hidden on md-)
- Coaching flags count — `bg-amber-50 text-amber-700` (hidden on md-)

**Far right:** arrow `→` turns `text-brand-400` on hover.

Pagination: prev/next buttons at bottom, 25 calls per page. Data from `GET /list` via `getList()`.

---

### Upload Page (`/upload`)

Centered, `max-w-lg`, `py-12`.

**Alert ID input:**
- Auto-generates a `DEMO-<base36-timestamp>` ID on load
- Editable, monospace font, `border-slate-200 rounded-lg`, `focus:ring-2 focus:ring-brand-500`

**Upload Zone (`UploadZone.tsx`):**
- Audio-only — accepts `.mp3`, `.wav`
- Drag-and-drop + click-to-browse
- Rest state: `border-2 border-dashed border-brand-200 bg-white rounded-xl p-12`
- Dragging / hover: `border-brand-600 bg-brand-50`
- `Upload` icon in `bg-brand-50 rounded-xl`

**Metadata accordion (optional):**
- Collapsed by default — `border border-slate-200 rounded-xl` with chevron toggle
- Expands to a `<table>` of key–value rows; columns locked to equal width via `w-1/2` headers
- "Add field" button appends a new empty row; × removes a row
- Only rows with both key and value filled are sent
- After audio upload succeeds, non-empty metadata is posted via `POST /metadata/{alert_id}`

**Upload flow:**
1. `GET /presigned-url` → `PUT` file directly to S3 presigned URL
2. If metadata rows are filled: `POST /metadata/{alert_id}`
3. Phase transitions: `input` → `uploading` (spinner) → `processing` (`ProcessingSpinner`)

**Processing Spinner (`ProcessingSpinner.tsx`):**
- Polls `GET /full/:alert_id` every 4 seconds
- When `data.analysis` is non-null: navigates to `/calls/:alert_id`
- Times out after 3 minutes with error message
- Shows alert_id in a mono pill while waiting

**Sample Chips (`SampleChips.tsx`):**
- Renders pre-loaded demo calls from `SAMPLE_CALLS` in `sampleCalls.ts`
- Each chip: `rounded-xl px-5 py-4`, hover `border-brand-300 bg-brand-50`, arrow in `text-brand-400`

---

### Analysis Page (`/calls/:alert_id`)

Fetches from `GET /full/:alert_id` on mount. Loading, error, and "still processing" states are handled before rendering tabs.

#### Page Header (`PageHeader.tsx`)

Full-width `bg-brand-50 border-b border-brand-100 px-6 py-5` strip.

- **Distress banner**: `bg-red-50 border-red-200`, shows `AlertTriangle` + "Distress escalation detected — supervisor alert triggered" when `distress_escalation: true`
- **Title row**: `alert_id` (mono, `text-lg font-semibold`) + `call_type` badge (`bg-brand-100 text-brand-700 rounded-full`)
- **Sub-row**: `account_holder_name` · `total_duration` · `call_time` · `primary_language` chip (white border, `text-brand-600`) · `overall_sentiment` chip (white border, slate)

#### Tab Bar (`TabBar.tsx`)

4 tabs, sticky at `top-14` (below TopBar), `z-40`.

| Order | Tab ID | Label |
|---|---|---|
| 1 | `overview` | Overview |
| 2 | `preprocessing` | Preprocessing |
| 3 | `turns` | Turn-by-Turn |
| 4 | `arc` | Emotional Arc |

Active: `border-b-2 border-brand-600 text-brand-600` · Inactive: `text-slate-500 hover:text-slate-800 hover:border-slate-300`

#### Audio Player (`AudioPlayer.tsx`)

Fixed bottom bar (`fixed bottom-0 z-50`) with `<audio controls>`. Only rendered when `data.audio_url` is present.

---

## Tabs — What Each Shows

### Overview Tab

2-column `lg:grid-cols-2` grid of cards. Three rows:

**Row 1 — Post-Call Summary + Voice Features:**

*Post-Call Summary (`SummaryCard`)*:
- Overall sentiment badge + "Distress Escalation" badge if flagged
- Narrative text from `summary.narrative`
- Coaching flags as bulleted list (`text-brand-300` bullet dots)

*Overall Voice Features — Borrower (Librosa) (`VoiceFeatureCard`)*:
- Averaged across all borrower turns
- 6 metrics in a 3-col grid: Pitch Variance (Hz), Speech Rate (wps), Pause Frequency (/sec), Voice Tremor, Volume Shift, Silence
- Alert styling (`bg-red-50 border-red-100 text-red-600`) when `voice_tremor > 0.3` or `volume_shift > 0.07`
- Shows "Not available — Requires audio" card for transcript-only calls

**Row 2 — Dialect + Demographics:**

*Dialect (`DialectCard`)*:
- Dialect group name in `bg-brand-50 rounded-xl`, coloured confidence dot + label (green/amber/slate)
- Speech Markers: chips with `bg-white border border-brand-200 text-brand-700 rounded-full`
- Evidence/notes in `bg-slate-50 rounded-xl`
- Inference disclaimer footer (`bg-red-50 border-red-100`)

*Demographics (`DemographicsCard`)*:
- 5 dimensions in a table: Age Bracket, Gender, Education, Urban/Rural, Region
- Each row: label · value (`text-sm font-semibold`) · coloured confidence dot + label
- Same inference disclaimer footer

**Row 3 — Emotion Snapshot + Communication Quality:**

*Emotion Snapshot (`EmotionSnapshot`)*:
- Splits all borrower turns at midpoint
- Nivo `ResponsiveBar` — horizontal, grouped, first half in `#2563EB`, second half in `#fbbf24`
- 10 emotions on Y-axis, probability % as label at bar end
- Below chart: dominant emotion pill for each half with its hex colour, percentage
- Custom tooltip: emotion name · half · percentage

*Communication Quality (`CommunicationCard`)*:
- 2-col grid: Call Clarity, Agent Interruptions, Customer Interruptions, Background Voices, Response Latency Risk, Customer Stress
- Customer Stress: coloured badge (green/amber/red)
- Conditional fields: Emotional Audio Cues, Tone Shifts (shown only when present)
- Language Detection section: Primary Language, Code Switching badge, Agent/Customer language, all detected languages as `bg-brand-50 text-brand-600` chips

---

### Turn-by-Turn Tab

Header strip: speaker count + segment count + borrower turns count.

Each segment from `transcription.segments` rendered in order:

**Agent turns (`AgentTurnRow`):**
- `bg-slate-50 border border-slate-100 rounded-lg py-2.5 px-4`
- Speaker label (uppercase, slate-400) · text · audio_flag chip (amber, if present) · timestamp

**Borrower turns (`BorrowerTurnCard`):**
- `border rounded-xl border-l-4` — left border colour from `EMOTION_STYLE[emotion].leftBorder`
- If `distress_flag: true` → `ring-1 ring-red-300`
- **Collapsed header** (clickable): turn index · truncated text · optional `AlertTriangle` (distress) · emotion badge · timestamp · chevron toggle
- **Agent guidance row** (always visible, below header): always-on `Recommendation` label in emotion colour + guidance text on `EMOTION_STYLE[emotion].bg`
- **Expanded section**: rationale (italic) · audio_flag chip (amber) · Voice Features grid (`FeatureBars`)

`FeatureBars`: 3-col grid of 6 metrics, same alert thresholds as Overview. Raw values (not normalised), with unit labels.

Matching logic: borrower segments are matched to analysis turns by `start_time`. Unmatched borrower segments fall back to `AgentTurnRow`.

---

### Emotional Arc Tab

**Stats strip (3 pills):** Avg Intensity · Dominant Emotion (with colour dot) · Distress Flags count.

**Nivo `ResponsiveLine` chart:**
- X-axis: turn timestamps, Y-axis: intensity 0–1
- Single "Intensity" series, `curve: "monotoneX"`, colour `#2563EB`, `enableArea: true`, `areaOpacity: 0.07`
- Points coloured by dominant emotion using `EMOTION_HEX`
- Custom tooltip: coloured emotion dot + emotion name + timestamp + intensity % + rationale + "Distress escalation" flag if `distress_flag: true`

**Emotion strip:** clickable colour squares (one per borrower turn) — click to expand an inspection panel showing emotion badge, timestamp, intensity %, rationale, and distress flag.

**Emotion legend:** colour dot + name for all 10 emotions using `EMOTION_HEX`.

**Distress Escalation Alert card:**
- "How does this work?" toggle (collapsed by default) — expands 3-step explanation cards: Tracked every turn → Threshold at 80% → Alert raised
- Interactive bar chart: one bar per borrower turn, coloured by distress intensity (red = escalated >80%, light red = elevated 30–80%, blue = low); click or hover a bar to see turn details (distress score, dominant emotion, rationale) in a detail panel below
- "Result for this call": green "No escalation" banner or red "Distress escalation triggered" banner with supervisor alert detail (triggered turn, timestamp, distress score at trigger, reason)

**Demographic Confidence Trajectory card:**
- One checkpoint card per `summary.demographic_confidence_trajectory` entry (up to 5)
- Each card: checkpoint label (Start of call / 25% through / Halfway / 75% through / End of call) + turn index + timestamp
- "Heard" note describing what cues were available at that point
- 5-column confidence badge grid: Age · Gender · Education · Urban/Rural · Region — pill coloured green (high) / amber (medium) / slate (low)
- Legend: high = clear signal · medium = some evidence · low = little evidence

---

### Preprocessing Tab

2-column `lg:grid-cols-2` grid.

**Left — Audio Preprocessing card:**
- Method: spectral gating via noisereduce + librosa resampling to 16 kHz
- Sample rate: original → 16 kHz (shown as `font-mono` chips: `bg-slate-100` original, `bg-brand-50 text-brand-600` cleaned)
- Cleaned audio status: "✓ Cleaned WAV available" (green) or "Not yet available" (slate)
- Explanatory note about GSM/AMR artefact removal

**Right — Audio Comparison card:**
- Original upload: `<audio controls src={data.audio_url}>` — fallback text if not available
- Cleaned audio (16 kHz mono): `<audio controls src={data.cleaned_audio_url}>` — fallback text if not available

---

## API Layer (`src/lib/api.ts`)

Two axios instances:

| Instance | Env var | Endpoints |
|---|---|---|
| `uploadApi` | `VITE_UPLOAD_API_URL` | GET /presigned-url, POST /metadata/:alert_id |
| `resultsApi` | `VITE_RESULTS_API_URL` | GET /full/:alert_id, GET /list, GET /summary |

| Function | Method | Purpose |
|---|---|---|
| `uploadAudio(alertId, file)` | GET presigned-url → PUT to S3 | Upload audio directly to S3 via presigned URL |
| `postMetadata(alertId, metadata)` | POST /metadata/:alert_id | Attach free-form key–value metadata after audio upload |
| `getFullAnalysis(alertId)` | GET /full/:alert_id | Fetch merged pipeline output (all tabs) |
| `getList(page, pageSize)` | GET /list | Paginated call list (home page) |
| `getSummary()` | GET /summary | Aggregated stats for stat strip |

---

## TypeScript Types (`src/lib/types.ts`)

Key interfaces consumed by components:

| Interface | Description |
|---|---|
| `FullResponse` | All pipeline outputs merged — top-level type for the analysis page |
| `CallListItem` | One row in the call list (alert_id, emotion, sentiment, duration, flags, etc.) |
| `AnalysisTurn` | One borrower turn — probabilities for 10 emotions, dominant emotion, intensity, guidance |
| `EmotionProbabilities` | Record of 10 emotion keys → float 0–1 |
| `VoiceFeature` | 6 librosa features per borrower turn (pitch_variance, speech_rate, pause_frequency, voice_tremor, volume_shift, silence_fraction) |
| `Dialect` | dialect_group, confidence, dialect_markers[], notes |
| `Demographics` | 5 dimensions (age_bracket, gender, education, urban_rural, region), each with value + confidence + note |
| `CommunicationQuality` | callClarity, interruption counts, backgroundVoices, customerStress, language_detected |
| `CallSummary` | narrative, coaching_flags[], overall_sentiment, distress_escalation, supervisor_alert, demographic_confidence_trajectory |
| `DemoTrajectoryPoint` | Confidence level per demographic dimension at a given turn index |
| `ListResponse` | Paginated wrapper for `CallListItem[]` |
| `SummaryResponse` | Aggregate counts — by_emotion, by_sentiment, by_call_type, distress_escalation_count |

---

## Utility Helpers (`src/lib/utils.ts`)

| Export | Type | Purpose |
|---|---|---|
| `cn(...)` | function | `clsx` + `tailwind-merge` — merge Tailwind classes safely |
| `EMOTION_HEX` | Record<string, string> | Hex colour per emotion for Nivo charts and inline styles |
| `EMOTION_STYLE` | Record | Tailwind `bg/text/border/leftBorder` classes per emotion for card styling |
| `getEmotionStyle(emotion)` | function | Returns `EMOTION_STYLE[emotion]` with a safe fallback to gray |
| `SENTIMENT_STYLE` | Record | Tailwind `bg/text` classes for Positive/Negative/Neutral/Mixed |
| `CONFIDENCE_STYLE` | Record | Tailwind `bg/text` for low/medium/high confidence badges |
| `FEATURE_META` | Record | Label, unit, decimal places for each of the 6 voice features |
| `FEATURE_KEYS` | string[] | Ordered list of the 6 voice feature keys |
| `normaliseFeatures(features)` | function | Normalises each feature to 0–1 relative to the per-feature max across all turns |

---

## UI Primitives

### `Badge` (`src/components/ui/Badge.tsx`)

`variant` prop: `default` (slate) | `blue` (brand-50/brand-600) | `red` | `green` | `amber` | `purple` | `gray`

`rounded-full px-2 py-0.5 text-xs font-medium`

### `Spinner` (`src/components/ui/Spinner.tsx`)

`w-8 h-8 border-4 border-brand-200 border-t-brand-600 rounded-full animate-spin`

Accepts `className` to override size: e.g., `w-12 h-12 border-4` for the processing screen.

---

## What is NOT in this frontend

- No shadcn/ui — all primitives (`Badge`, `Spinner`) are hand-rolled
- No Recharts — Nivo only
- No dark mode
- No SSR / Next.js / static export — pure SPA
- No authentication
- No error boundaries beyond basic loading/error states
- No polling for the call list (list fetches once on mount)
- No heavy card shadows — `shadow-sm` on hover only
