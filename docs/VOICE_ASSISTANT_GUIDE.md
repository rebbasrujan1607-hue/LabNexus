# Voice Assistant troubleshooting

Open Voice assistant as signed-in staff. Type a request or focus the text area and use your device's Wispr Flow shortcut, then review it and select **Interpret Text**. LabNexus does not record audio or control Wispr Flow. No input-source declaration is required.

Examples: “MySQL is not opening on PC-23. How can I fix it and are other computers affected?” or “What is the current status of PC-23?” If a code occurs in multiple labs, select the lab and interpret again. Use the exact registered code for other devices.

## Evidence and access

The read-only interpretation endpoint returns structured guidance alongside the existing interpretation response. Staff reads are restricted to assigned labs; administrators have installation scope. Real monitoring records additionally require a valid Monitoring Pilot operator session. Without it, only accessible fictional samples are searched. The hosted public demo remains fictional and read-only. Sign into Monitoring Pilot locally to establish the operator session. Agent credentials cannot unlock browser access.

The assistant reads the latest stored checks, marks their age, and distinguishes unresolved reports, pending anonymous complaints, historical resolved reports and verified repair entries. It counts distinct other computers, not reports. A failed check is evidence of that check only; a missing executable does not prove an application is uninstalled. Sample data is labeled and is not live monitoring. Missing or stale observations cannot establish current health.

## Guidance

Local rules select fixed, conditional checks for supported applications and common hardware or network symptoms. Commands are displayed for human review and can be copied; LabNexus never runs them. Unknown operating systems receive general guidance rather than platform-specific commands. A verified historical solution is not proof of the present cause. Contact an authorized lab assistant for changes requiring elevated permissions or inconclusive checks.

The optional existing AI adapter may interpret user text when explicitly configured. Retrieved records are not sent to it. The response identifies local rules or the configured provider; no external AI is required. Interpretation never creates a fault, resolves a complaint or verifies a repair. Existing record actions require separate explicit confirmation and authorization.

## Limits

Matching uses conservative application and symptom rules, not a comprehensive semantic diagnosis. A missing match can mean insufficient evidence or limited access. The existing monitoring agent does not inventory open applications or prove hardware root causes. Real monitoring access depends on the local operator session and staff lab assignments.



## Response sections

Troubleshooting does not open the full computer status. Ask for the computer's current status to see it, or name a specific check (for example, Python installation) to see only that check. Combined requests show both requested sections. Steps are numbered individually; timestamps use the browser's local timezone. Historical results based only on an application name are labeled as such.

Describe the symptom in natural language, for example “the terminal does not recognize the Python command,” “MySQL service is not starting,” or “Jupyter is unable to launch.” LabNexus treats these as reported symptoms, not verified findings. General definitions and explicit statements that there is no fault do not request troubleshooting. Ask separately for current status, similar faults or previous solutions when needed.

## Phase 3.1 verification status

The optional Gemini troubleshooting adapter is disabled in the shared application by default. Enabling it requires local development mode, explicit staff eligibility and free-tier confirmations, and a backend API key. Status and history retrieval remain independent of Gemini. Local rules remain available when generation or validation fails.

Developer-only tests previously received HTTP 200 for plain generation and minimal structured output with `gemini-3.5-flash-lite`. Complete troubleshooting responses were rejected locally; those earlier responses were not retained, so the exact cause is unknown. The latest single structured request returned HTTP 503 and produced no troubleshooting response. **Live troubleshooting is not verified.** Offline tests cover normalization, schema checks and command safety; they do not establish live success.

The developer utility can save sanitized synthetic responses in a private temporary directory for offline review when generation succeeds. Keep these replays private. Do not enable shared Gemini access or send institutional data without the required approval.

## Phase 3.2: Groq action selection

The optional Groq adapter is disabled by default. It selects only reviewed registry IDs for supported troubleshooting contexts; local rules remain the fallback. Status and historical retrieval stay independent. See the [Groq guide](GROQ_TROUBLESHOOTING_GUIDE.md) for coverage, privacy and approval requirements.

## Phase 3.3: general-purpose answers

With explicit consent, the isolated developer demo can send a reviewed synthetic question to Groq. Questions need no local topic or intent match. Its display-only Markdown is separate from locally retrieved status and history. Local rules remain available if Groq is disabled or fails. See [Groq troubleshooting](GROQ_TROUBLESHOOTING_GUIDE.md).
