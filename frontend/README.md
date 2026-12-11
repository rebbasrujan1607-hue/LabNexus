# LabNexus Frontend

React, Vite, Tailwind CSS v4, and React Router frontend for the LabNexus campus laboratory health platform.

## Run locally

From the repository root, start FastAPI as documented in the root [README](../README.md), then:

```bash
cd frontend
npm ci
npm run dev
```

Open <http://localhost:5173>. Vite proxies relative `/api` calls to `http://localhost:8000` by default. Set `VITE_BACKEND_TARGET` if the local backend uses another address. Browser code does not call Docker-only hostnames.

## Monitoring pilot

The `/monitoring` page uses the protected `GET /api/monitoring/status` endpoint. Enter the operator token configured on the backend; it is held in page memory only and sent as a bearer header. Data comes from the backend and refreshes every 30 seconds while connected. The view contains only explicitly registered live agent computers. Each device card uses the latest actual CPU/RAM/root-volume diagnostic, separate heartbeat connection and overall health statuses, and existing network/software/service checks. Resource gauges and the storage bar are neutral when readings are missing or stale; offline readings are labelled historical. CPU/RAM default bands are normal below 70%, elevated from 70% to the warning threshold, and high at/above that threshold (85% by default). Storage uses the same bands with a 90% default threshold. Agent-provided custom warning thresholds are respected. Storage and memory capacities use exact agent byte measurements and render in binary units. Existing dashboard/computer pages remain demonstration-data scoped. This pilot gate is not production authentication; do not publish the app with the pilot enabled.

## Tests and production build

```bash
npm test
npm run build
```

API client tests use Node's built-in test runner. The build output is written to `dist/`.

## Visual system

The workspace uses a restrained glassmorphism system: Deep Navy `#101B35`, Nexus Purple `#7957E8`, Electric Blue `#528DFF`, Soft Lavender `#E8E0FF`, Ice Blue `#DDEEFF`, and Frosted White `#F8FAFF`. Shared `GlassPanel` and `Icon` components provide consistent surfaces and navigation. `index.css` includes solid frosted fallbacks, keyboard focus styles, responsive layouts, and reduced-motion rules.

The header sun/moon control switches between the original light theme and a charcoal-and-teal dark theme without reloading. The explicit preference is stored as `labnexus-theme` in localStorage; on a first visit with no saved value, the system colour preference is used. A small inline script in `index.html` applies the initial theme before React starts to avoid a flash. Theme styles use `html[data-theme]` and CSS custom properties, and the toggle exposes its active state and action to assistive technology. The dark palette uses `#10171F` page, `#19222D` sidebar, `#1E2732` card, `#25303D` raised surface, `#394553` border, `#F1F5F9` primary text, `#CBD5E1` secondary text, `#94A3B8` muted text, `#14B8A6` teal and `#818CF8` indigo.

The dashboard, labs, computers, faults, repairs, knowledge, readiness and analytics views call backend endpoints. Examination results use stored sample diagnostics and are explicitly not live physical checks. Analytics are database-derived and demo-labeled. The ComputersPage details popup can generate, render and download a QR image for eligible demo computers; the root virtual environment dependency and actual image rendering have been verified. The voice page accepts editable text for external Wispr Flow dictation and calls `/api/voice/interpret`. Voice results have explicit action, clarification, greeting, help, unsupported or unsafe-action response kinds; mutation controls render only for compatible action responses. Unknown PC codes are not silently substituted. The page does not claim active recording or control Wispr Flow. Example phrases are labeled as examples and are recorded as manual input if submitted.

See [../docs/VOICE_AI_GUIDE.md](../docs/VOICE_AI_GUIDE.md) for input source declaration, optional provider setup, privacy notes, manual evaluation, and limitations. The actual Wispr Flow desktop dictation workflow was not verified in this environment.

The knowledge page also supports natural-language solution search through the deterministic `POST /api/solutions/search` endpoint. Results are ranked, label same-computer/same-lab/cross-lab source history, display verification evidence and diagnostic compatibility, and link to the source knowledge entry and computer. Search requires no AI credentials. Empty results and API errors are stated directly; no match is fabricated. See [../docs/KNOWLEDGE_RETRIEVAL_GUIDE.md](../docs/KNOWLEDGE_RETRIEVAL_GUIDE.md).

All currently displayed database records are clearly identified as demo data. Dashboard statistics and status distribution are API-derived, not hardcoded.
