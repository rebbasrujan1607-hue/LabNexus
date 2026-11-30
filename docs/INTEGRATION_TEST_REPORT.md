# LabNexus Integration Test Report

**Scope:** Integration evidence gathered through Phase 2.9 and the Phase 2.10 release-readiness pass. This document distinguishes automated isolated-database checks from observations in the persistent browser demo.

## Verified integration paths

- The frontend was opened in a browser at `http://localhost:5173`; it displayed a connected backend state and API-backed computer inventory.
- The computer inventory displayed the seeded 60-computer dataset. PC-23 details showed recorded diagnostic checks and the Computer Identification QR section.
- The QR endpoint generated PNG image data for a selected registered demo computer. The payload URL matched its internal computer route, the image rendered in the popup, and the popup remained scrollable. The browser displayed a download action. A saved file and independent decoder were not verified; the browser's data-URL download restriction prevented Codex from inspecting a downloaded artifact.
- The Voice Assistant accepted the PC-23 MySQL example and used the labelled `local_rules` path. It resolved PC-23 in the Programming Laboratory, surfaced its possible existing open fault, and retrieved relevant verified sample knowledge from another computer, including source and verification details. This was text input, not actual Wispr Flow speech.
- Backend tests exercise confirmation-gated fault/repair workflows against isolated databases. A repair begins unverified; successful evidence-backed verification resolves the associated fault and adds provenance-linked knowledge transactionally; failed verification does not create trusted knowledge. New knowledge is searchable after commit.
- Browser console inspection after reload showed no new React list-key warning after the duplicate-key correction. The earlier warning belonged to the pre-fix render.

## Test suite evidence

| Suite/check | Result | Evidence / limitation |
|---|---|---|
| Backend regression suite | PASS, 111 tests | `./.venv/bin/python -m pytest -q`; test databases are isolated for mutation workflows. |
| Frontend unit tests | PASS, 11 tests | `npm test` in `frontend/`. |
| Frontend production build | PASS | `npm run build` in `frontend/`. |
| Monitoring agent tests | PASS, 6 tests | Executed using `/opt/anaconda3/bin/python`; see the final report for the separate venv installation blocker. |
| Browser API and QR rendering | PASS for observed flows | Browser showed connected API data and rendered QR image/popup. No saved PNG inspection or independent decode. |
| Wispr Flow spoken dictation | NOT TESTED by Codex | Team must exercise the installed desktop app and verify editable insertion. |
| Live OpenAI request | NOT TESTED | No authorized live credential/model was used. Local fallback is separately labelled. |
| Docker build/runtime/volume persistence | NOT TESTED | Docker executable is unavailable in the current environment. |

## Isolated end-to-end repair check

The automated backend workflow uses a disposable seeded database. It reads dashboard data, resolves the PC-23 demo scenario, finds verified historical MySQL knowledge, records an unverified repair attempt, confirms the fault remains open, separately verifies with evidence, then confirms the fault resolution and provenance-linked knowledge record. The test does not mutate the persistent local PC-23 demonstration record and does not perform a physical repair.

## Reproduction

See [the root README](../README.md) for local startup. Run backend tests from the root with `PYTHONPATH=backend .venv/bin/python -m pytest backend/tests -q`, frontend checks with `cd frontend && npm ci && npm test && npm run build`, and agent tests after installing `lab-agent/requirements.txt` into its own virtual environment using `lab-agent/.venv/bin/python -m pytest lab-agent/tests -q`.
