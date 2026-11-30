# LabNexus Voice and AI Guide

## Current voice interpretation behavior

LabNexus accepts text in an editable field. Wispr Flow remains an external dictation tool: focus the field, activate the shortcut configured in Wispr Flow, speak, review/correct the inserted text, choose the declared input source, then request interpretation. LabNexus does not control Wispr Flow, record audio, or verify how text was entered. The voice orb is decorative and does not indicate listening.

The supported intents are `REPORT_FAULT`, `FIND_SOLUTION`, `LOG_REPAIR`, `VERIFY_REPAIR`, `CHECK_PC_STATUS`, and `CHECK_EXAM_READINESS`. Each response also declares a `response_kind`: `action`, `clarification`, `greeting`, `help`, `unsupported`, or `unsafe_action`. Unknown text never defaults to `REPORT_FAULT`. Deterministic safety classification runs before an optional provider; provider intents must be compatible with the locally detected action. Local PC codes are resolved against registered computers; duplicate codes require lab context and unknown codes are reported without choosing another computer. Diagnostic values remain attributed to their stored source.

Greetings and help requests receive capability information. Unrelated text receives a supported-actions response. Requests to execute automatic computer-control or destructive commands are explicitly refused. These informational responses have no action intent and cannot show a fault/repair form. A vague technical symptom is classified as a clarification request. Empty or whitespace-only input is rejected by request validation. A greeting prefix is removed from reported symptom text when the rest of the utterance is a genuine fault report.

`VERIFY_REPAIR` is informational only: interpretation directs the user to the evidence-backed Repair History workflow. It does not verify a repair. A reported past repair remains `LOG_REPAIR` and unverified until the separate confirmation workflow is completed.

`POST /api/voice/interpret` is read-only. It never creates a fault, repair, verification, or knowledge record. A possible duplicate report is shown before fault creation. Fault creation and repair-attempt creation require a selected local demo role and an explicit user action through the existing APIs. A repair starts unverified. A separate authorized human must provide verification evidence and confirm the outcome through `/api/repairs/{id}/verify`; only a verified result resolves the fault and creates a source-attributed knowledge record.

The response identifies its source and result type:

- `live_ai`: a configured provider returned a valid structured result.
- `local_rules`: the small deterministic fallback handled the utterance. This is not live AI.

The API response includes `response_kind`, `response_message`, `requested_computer_code`, `intents`, and `confirmation_required`. Only an `action` result with an applicable `REPORT_FAULT` or `LOG_REPAIR` intent renders the corresponding mutation controls. Clarifications preserve the recognized details and request missing context. The voice interpretation endpoint itself remains read-only.

The fallback currently covers a limited set of English terms and Telugu-English transliterations used in examples, such as `PC-23 lo MySQL open avvatledu` and `status enti`. This is not a language coverage or accuracy claim. Evaluate real English, Telugu and mixed speech with Wispr Flow before claiming recognition performance.

**Manual verification note (November 30, 2026):** the project team reports successful Wispr Flow dictation insertion and interpretation, including the simulated PC-23 workflow. Codex did not independently observe this device test. A live OpenAI provider request has not been independently verified.

## Optional AI configuration

No `.env`, key, or AI provider is required to start the application. The local rule fallback is enabled by default. To opt in to the OpenAI Responses API, set these backend variables in a private local `.env`:

```env
AI_PROVIDER=openai
AI_API_KEY=your-private-provider-key
AI_MODEL=your-enabled-model-id
AI_BASE_URL=https://api.openai.com/v1
AI_TIMEOUT_SECONDS=15
AI_FALLBACK_ENABLED=true
```

`AI_MODEL` is deliberately not assigned a hardcoded default. Set a model identifier enabled for the account that owns the key. `AI_BASE_URL` may point to an authorized OpenAI-compatible Responses endpoint; compatibility must be checked with that provider. The adapter uses `POST {AI_BASE_URL}/responses`, JSON Schema Structured Outputs, bearer authentication, and `store: false`, following the [Responses API reference](https://developers.openai.com/api/reference/resources/responses/methods/create) and [Structured Outputs guide](https://developers.openai.com/api/docs/guides/structured-outputs).

Only the current utterance and an optional brief preceding user utterance are sent for extraction. LabNexus does not send retrieved repair records or diagnostic history to the model. Do not dictate passwords, student information, or other sensitive data. The API rejects obvious credential assignments. The provider processes text according to the provider account's terms, retention controls, location and availability. Provider use may incur account-specific charges; check current provider pricing and limits before enabling it. LabNexus makes no provider price guarantee.

If the provider is missing or fails and `AI_FALLBACK_ENABLED=true`, the API returns a clearly labeled local-rule interpretation with a message describing the fallback. If fallback is disabled, provider errors return a safe 503 response. Provider secrets and raw error bodies are not returned to the browser. No AI-generated command is executed.

## Manual evaluation

1. Start the backend and frontend using the root README instructions.
2. Open <http://localhost:5173/assistant>.
3. For a manual check, paste: `PC-23 lo MySQL open avvatledu. Previous solution emaina undha?` and leave input source at **Typed manually**. For a real dictation check, focus the same field, use the locally configured Wispr Flow shortcut, review the result, and choose **Wispr Flow used** only if Wispr Flow actually inserted it.
4. Click **Interpret text**. The default local setup should say **Local rules** and should retrieve the existing fictional verified MySQL repair with its source PC/lab and verification evidence.
5. To create a new report or repair, choose a local demo role in the header, review all fields, then press the corresponding explicit confirmation button. Example text is stored with `manual` input attribution.
6. New repair attempts remain unverified. Use the separate evidence field, check the confirmation box, and explicitly confirm a verified or failed outcome.
7. Inspect data through the fault, repair, knowledge, computer, and dashboard API endpoints or application pages. The persistent development PC-23 sample fault is not changed by automated tests.

The sample records are fictional evaluation data. They are not data from KMIT or any other institution, and sample diagnostics are not monitoring observations from physical PCs.

## Phase boundary and limitations

This phase does not implement audio transcription, direct Wispr Flow APIs/SDKs, chat persistence, production authentication, or semantic retrieval. Phase 2.7 adds separate token-authenticated monitoring agent ingestion; the voice status intent remains limited to demo records and cannot read the pilot device records. `CHECK_EXAM_READINESS` resolves stored demo profiles and, when lab context is unambiguous, calls the deterministic readiness service. Otherwise it asks for a lab. The result is based on stored sample diagnostics, never a physical test. The demo actor model is for local evaluation only and must not be exposed publicly.

## Phase 2.6 knowledge recommendations

FIND_SOLUTION and combined REPORT_FAULT interpretation now use the shared deterministic verified-solution retrieval service. Search is available without an AI key and does not send campus records to an LLM. The result cards show match category, source computer/lab, verification evidence, explanation, and current diagnostic compatibility. Same-computer history is prioritized only when symptoms also match; related resolved incidents are shown separately from possible unresolved duplicate reports. Recommendation generation remains read-only and never applies a repair. See [`KNOWLEDGE_RETRIEVAL_GUIDE.md`](KNOWLEDGE_RETRIEVAL_GUIDE.md) for retrieval ranking, vocabulary, diagnostic freshness, and limitations.
