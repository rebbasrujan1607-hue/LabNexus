# LabNexus Integration Test Report

**Updated:** November 30, 2026
**Scope:** Backend/frontend integration, repair and knowledge lifecycle, monitoring boundaries, examination readiness, QR behavior, and Phase 3.5.1 voice safety.

## Codex-executed automated integration evidence

- The isolated backend test suite passed **118 tests**. Its integration coverage includes demo role and record scoping, agent credential authentication, append-only diagnostic ingestion, stale/unknown/offline handling, examination readiness, analytics endpoints, voice interpretation boundaries, and a seeded fault-to-repair-to-verified-knowledge workflow.
- The repair lifecycle test uses an isolated seeded database: read the PC-23 demonstration issue and prior verified knowledge, create an unverified repair attempt, separately verify with evidence, resolve the fault, and confirm that provenance-linked knowledge can be retrieved. It does not mutate the persistent development database or repair a physical computer.
- The Phase 3.5.1 test matrix verifies that greetings/help/unrelated text do not become fault reports, unsafe requests do not reach the optional provider, unknown computer IDs are not silently substituted, blank input is rejected, and AI cannot promote unrelated text to an actionable fault.
- Frontend tests passed **15 tests**, including checks that informational/unsafe results hide mutation controls, incomplete requests do not expose action controls, and unknown computer codes do not offer a substitution picker. The production build passed.
- Monitoring agent tests passed **6 tests** with `/opt/anaconda3/bin/python`.

These are automated software tests; they do not establish real-world multilingual performance or production security.

## Project-team manual checks (reported, not independently rerun by Codex)

The project team reports successful:

- Docker image builds, container startup, API/frontend connectivity, and database connectivity.
- Persistence of test data after container recreation.
- Browser testing of the post-Phase-3.5.1 greeting, unsupported, destructive, and valid laboratory request behavior.
- Actual Wispr Flow dictation into the editable field and subsequent interpretation.
- The fictional, simulated fault-to-repair workflow with separate verification and knowledge creation.
- QR PNG generation/download, independent scan, and destination URL verification.

Codex could not repeat Docker checks because `docker` is unavailable in the current environment, and did not use a live team browser/device session for the reported manual tests.

## Previous integration observations

Earlier local browser verification showed backend connectivity, API-backed inventory, and retrieval of a verified cross-computer repair for the fictional PC-23 MySQL scenario. The source repair and diagnostic uncertainty were displayed. This was text input and did not itself prove speech input. The project-team manual Wispr Flow test is documented separately above.

Earlier project context also reports a real macOS monitoring pilot and authenticated diagnostic ingestion. This report does not claim Windows/Linux device validation or a new macOS run.

## Evidence summary

| Check | Status | Attribution |
|---|---|---|
| Backend regression / isolated lifecycle | PASS — 118 | Codex, current run |
| Frontend unit tests | PASS — 15 | Codex, current run |
| Monitoring agent tests | PASS — 6 | Codex, current run; Anaconda interpreter |
| Frontend production build | PASS | Codex, current run |
| Docker build/start/connectivity | PASS, reported | Project team manual confirmation; not rerun by Codex |
| Container database persistence | PASS, reported | Project team manual confirmation; not rerun by Codex |
| Actual Wispr Flow speech | PASS, reported | Project team manual confirmation; not observed by Codex |
| QR PNG download and independent scan | PASS, reported | Project team manual confirmation; not independently decoded by Codex |
| Live OpenAI request | NOT TESTED | No authorized live key/model was used |
| Windows/Linux monitoring | NOT TESTED | No target hardware available |

See [Final Test Report](FINAL_TEST_REPORT.md) for security review and limitations, [Voice AI Guide](VOICE_AI_GUIDE.md) for dictation instructions, and [Demo Guide](DEMO_GUIDE.md) for the recording sequence.
