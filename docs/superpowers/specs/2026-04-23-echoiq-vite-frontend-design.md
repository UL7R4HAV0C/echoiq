# EchoIQ Frontend — Vite Migration & Redesign Spec

**Date:** 2026-04-23
**Scope:** Complete rewrite of `frontend/` from Next.js → React + Vite + TypeScript. Full visual redesign. All existing logic (API client, types, utils) is ported with minimal changes.

---

## 1. Approach

Option A — complete rewrite in place. The `frontend/` directory is wiped and replaced with a fresh Vite scaffold. Logic files (`lib/api.ts`, `lib/types.ts`, `lib/utils.ts`, `lib/sampleCalls.ts`) are ported directly; only `NEXT_PUBLIC_*` env vars are renamed to `VITE_*`. All components are redesigned from scratch — no shadcn/ui, no Next.js conventions.

---

## 2. Tech Stack

| Concern | Choice |
|---|---|
| Bundler | Vite 5 |
| Framework | React 18 + TypeScript (strict) |
| Routing | React Router v6 |
| Styling | Tailwind CSS v3 |
| HTTP | axios |
| Charts | Nivo (`@nivo/line`, `@nivo/bar`, `@nivo/radar`) |
| Icons | lucide-react |
| Font | Space Grotesk (Google Fonts, CSS `@import`) |

**Removed from old stack:** `next`, `shadcn`, `@base-ui/react`, `class-variance-authority`, `tw-animate-css`, `eslint-config-next`

---

## 3. Project Structure

```
frontend/
├── public/
├── src/
│   ├── components/
│   │   ├── calls/
│   │   │   ├── CallsTable.tsx
│   │   │   └── CallCard.tsx
│   │   ├── analysis/
│   │   │   ├── PageHeader.tsx
│   │   │   ├── TabBar.tsx
│   │   │   ├── AudioPlayer.tsx
│   │   │   └── tabs/
│   │   │       ├── OverviewTab.tsx
│   │   │       ├── TurnByTurnTab.tsx
│   │   │       ├── EmotionalArcTab.tsx
│   │   │       └── PreprocessingTab.tsx
│   │   ├── upload/
│   │   │   ├── UploadZone.tsx
│   │   │   ├── SampleChips.tsx
│   │   │   └── ProcessingSpinner.tsx
│   │   └── ui/
│   │       ├── Button.tsx
│   │       ├── Badge.tsx
│   │       └── Spinner.tsx
│   ├── lib/
│   │   ├── api.ts          # ported, VITE_ env vars
│   │   ├── types.ts        # unchanged
│   │   ├── utils.ts        # unchanged
│   │   └── sampleCalls.ts  # unchanged
│   ├── pages/
│   │   ├── HomePage.tsx
│   │   ├── UploadPage.tsx
│   │   └── CallAnalysisPage.tsx
│   ├── App.tsx             # React Router routes
│   └── main.tsx
├── index.html
├── vite.config.ts
├── tailwind.config.ts
├── postcss.config.js
├── tsconfig.json
├── Dockerfile.dev          # updated for Vite dev server (port 5173)
└── package.json
```

---

## 4. Visual Design System

### Typography
- Font family: **Space Grotesk** (Google Fonts)
- Scale: `text-xs` labels/meta · `text-sm` body · `text-base` card content · `text-xl`/`text-2xl` page headings
- Weights: 400 body · 500 labels · 600 headings

### Color Tokens (Tailwind `theme.extend.colors`)
```js
blue: {
  50:  '#EFF6FF',  // accent-light — row hover, badge bg, upload zone fill
  100: '#DBEAFE',  // subtle backgrounds
  200: '#BFDBFE',  // accent-mid — chart fills, progress bars, dividers
  300: '#93C5FD',  // accent-muted — secondary badges, icon fills
  600: '#2563EB',  // accent — primary actions, active tab, active nav
  700: '#1D4ED8',  // accent-hover — button hover
  900: '#1E3A8A',  // accent-dark — deep emphasis
}
slate: {
  50:  '#F8FAFC',  // page background
  200: '#E2E8F0',  // borders
  500: '#64748B',  // text-muted
  900: '#0F172A',  // text-primary
}
```

### Borders & Radius
- Cards: `rounded-xl` (12px)
- Inputs, buttons: `rounded-lg` (8px)
- Badges: `rounded-full`
- Border color: `slate-200` throughout

### Shadows
- Cards only: `shadow-sm` — no heavy shadows anywhere

### Spacing
- Card padding: `p-6`
- Card gap: `gap-6`
- Table row padding: `py-4 px-6`

---

## 5. Pages

### Top Bar (global)
- Height: `h-14`, white bg, `border-b border-slate-200`
- Left: EchoIQ logo in Space Grotesk bold
- On analysis page: `← Back` link appears beside logo
- Nothing else — no nav links, no user menu

---

### Home Page (`/`)

**Summary strip (top):** 3 stat cards — Total Calls, Distress Escalations, Avg Duration. Each has a blue-toned icon background (`blue-50`/`blue-200`), large number in `slate-900`, small label in `slate-500`.

**Calls table:** Spacious card-like rows (`py-4 px-6`):
- Left col: caller name (bold, `slate-900`) + call time (`text-sm text-slate-500`)
- Center col: emotion badge + sentiment badge + dialect tag (all colored, `rounded-full`)
- Right col: distress flag (red dot if true) + duration + coaching flag count

Row hover: `blue-50` background tint.
Distress rows: thin `2px` left border in `red-500`.
Pagination: simple prev/next at bottom.

---

### Upload Page (`/upload`)

Centered layout, `max-w-md`.

1. **Alert ID input** — labeled, monospace font, `rounded-lg` border, blue focus ring
2. **Drag-drop zone** — `blue-200` dashed border, `blue-50` fill, upload icon in `blue-600`, hover state deepens border to `blue-600`
3. **"or" divider** — horizontal rule with text
4. **Sample call chips** — `blue-50` background, `blue-600` text, `rounded-full`

States:
- `uploading` — centered `blue-600` spinner + "Uploading…" text
- `processing` — `ProcessingSpinner` component polls until ready, same spinner style

---

### Call Analysis Page (`/calls/:alert_id`)

**Page header:** `blue-50` background strip, full width. Shows caller name (bold, large), call time, duration, language tag.

**Tab bar:** 4 tabs — Overview · Turn-by-Turn · Emotional Arc · Preprocessing. Active tab: `blue-600` text + `2px` `blue-600` bottom border. Inactive: `slate-500` text, hover `slate-700`.

**Overview tab:**
- Summary narrative in a card
- Coaching flags as a bulleted list card
- Emotion probabilities → Nivo bar chart (horizontal), `blue-600`/`blue-300` fill palette
- Sentiment badge + distress escalation indicator

**Turn-by-Turn tab:**
- Borrower turns: card per turn — emotion badge, intensity bar (`blue-200` track, `blue-600` fill), rationale text, agent guidance in muted italic
- Agent turns: compact single-line rows

**Emotional Arc tab:**
- Nivo line chart — all emotion probabilities plotted across turns
- Smooth curves, `blue` palette tones for each emotion line
- Tooltip on hover shows turn details

**Preprocessing tab:**
- Communication quality grid: clarity, stress level, interruptions, background voices — each as a small stat card
- Dialect card: dialect group + confidence badge + markers list
- Demographics card: age bracket, gender, education, urban/rural, region — each with confidence dot

**Audio player:** Sticky bar at bottom of viewport when `audio_url` is present. White bg, `border-t border-slate-200`, native `<audio>` controls styled minimally.

---

## 6. Routing

```tsx
// App.tsx
<Routes>
  <Route path="/"                    element={<HomePage />} />
  <Route path="/upload"              element={<UploadPage />} />
  <Route path="/calls/:alert_id"     element={<CallAnalysisPage />} />
</Routes>
```

Navigation uses `useNavigate` (replace `useRouter`) and `useParams` from `react-router-dom` (same API, no changes needed in component logic).

---

## 7. Environment Variables

| Old (Next.js) | New (Vite) |
|---|---|
| `NEXT_PUBLIC_UPLOAD_API_URL` | `VITE_UPLOAD_API_URL` |
| `NEXT_PUBLIC_RESULTS_API_URL` | `VITE_RESULTS_API_URL` |

Read in `lib/api.ts` via `import.meta.env.VITE_*` instead of `process.env.NEXT_PUBLIC_*`.

---

## 8. Dockerfile

Replace the Next.js Dockerfile with a Vite dev server image:
- Base: `node:20-alpine`
- Expose port `5173`
- CMD: `vite --host 0.0.0.0`
- `VITE_UPLOAD_API_URL` and `VITE_RESULTS_API_URL` passed as build args or env vars

---

## 9. Out of Scope

- Auth, rate limiting, error boundaries beyond basic loading/error states
- SSR, static export, SEO
- Testing framework
- Dark mode
