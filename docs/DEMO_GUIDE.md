# LabNexus Demo Guide (3 minutes maximum)

## Before recording

1. Start the app with `docker compose up --build -d` and open <http://localhost:8080>, or follow the local instructions in the root README. The project team reports Docker was manually verified; Codex could not repeat Docker checks in its current environment.
2. Confirm the dashboard says the backend is connected. Use the clearly labelled demo role and fictional sample records.
3. Keep the Wispr Flow desktop app ready and configure its dictation shortcut. The project team reports the dictation and interpretation flow was manually verified; repeat it on the actual recording machine before recording. Codex did not independently observe the speech input.
4. Do not use real student data, credentials, or an actual lab computer for the sample repair workflow.

## Suggested timed sequence

| Time | Demonstration |
|---|---|
| 0:00–0:20 | State the problem: lab faults interrupt practical learning and prior fixes are hard to retrieve. Introduce LabNexus and the Inclusive Education theme. |
| 0:20–0:55 | Open Voice Assistant, focus the editable field, invoke Wispr Flow using its configured shortcut, and dictate: “PC-23 lo MySQL open avvatledu. Previous solution emaina undha?” Review the inserted text and correct it if needed. Do not call manually typed text a voice demonstration. |
| 0:55–1:25 | Interpret the request. Point out the local-rules or live-AI source label, resolved PC-23/Programming Laboratory, reported symptoms, possible existing open report, and verified historical recommendation from PC-03. Show its repair evidence and source. State that PC-23's MySQL service diagnostic is unknown and the recommendation is not a confirmed diagnosis or automatic repair. |
| 1:25–2:05 | Use a disposable demo database for the simulated maintenance workflow. Dictate or enter a repair note, review the extracted fields, and explicitly confirm the repair attempt. Show that it remains unverified. Separately verify it with test evidence and explicit confirmation; show that successful verification resolves the fault and adds searchable knowledge. This is a software workflow demonstration, not a physical repair. |
| 2:05–2:40 | Briefly show the deterministic examination readiness page, a registered computer's diagnostic and QR section, monitoring pilot status (clearly distinguish the separately provisioned pilot from fictional demo PCs), and database-derived analytics. Do not claim physical exam execution or actual sample-device health. |
| 2:40–3:00 | Close with the mission: uninterrupted practical education for every student. Mention remaining validation honestly; live OpenAI requests and Windows/Linux physical agent testing remain unverified. |

## Safety and truthful-demo notes

- Seed computers, users, faults, repairs and diagnostics are fictional demonstration records. They do not describe incidents collected from KMIT or another institution.
- PC-23 and PC-03 belong to the seeded demo dataset. Keep PC-23's persistent open demonstration fault intact; use a fresh isolated database for repair mutations.
- The interpretation fallback is labelled `local_rules`; it is deterministic extraction, not a live LLM. Use `live_ai` only when the optional configured provider was actually used.
- The external Wispr Flow workflow is dictation into editable text. LabNexus does not control Wispr Flow, capture audio, or verify which app inserted text.
- The project team reports successful Wispr Flow dictation/interpretation and successful QR download/independent scan. These manual confirmations are not Codex-executed checks.
- QR content is a computer-details destination URL, not authentication. A `localhost` QR is only reachable on the device running the app; cross-device scans need a reachable configured base URL.
- Readiness and analytics are derived from stored records; sample timestamps are not refreshed to improve a demo result.
