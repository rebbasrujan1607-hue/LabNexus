# LabNexus Institutional Memory and Retrieval

## Architecture

Verified institutional memory remains in the existing `knowledge_base`, `repairs`, `faults`, `computers`, `labs`, `users`, and `diagnostics` tables. No duplicate store or search index is maintained. A verified repair creates its active knowledge row in the same transaction that records verification and resolves the fault. `/api/solutions/search` and voice interpretation call the same read-only retrieval service; newly committed repairs are therefore available on the next request.

The current product API is demo-scoped. Search returns only active demonstration entries whose repair, fault, computer, laboratory, performer, and verifier have compatible demo provenance and whose repair has verified status, non-empty evidence, verifier, and timestamp. It does not show failed or unverified attempts as recommendations.

## Retrieval pipeline

1. Validate and bound the user query, application, symptoms, computer, lab, fault, and result count.
2. Apply Unicode NFKC normalization, case folding, whitespace normalization, application aliases, and Unicode-aware tokenization.
3. Identify supported application and symptom concepts. Query/application mismatch excludes an entry. Distinct symptom concepts such as MySQL authentication and service failure are not collapsed; known incompatible combinations are excluded.
4. Read eligible verified entries and their source repair/fault/computer/lab. Candidate retrieval is bounded at 500 entries for this SQLite MVP.
5. Rank matching candidates, derive same-computer/lab/location and current diagnostic compatibility, and return an explanation and limitations.
6. Return no result when the relevance threshold is not met; no AI service, vector database, or paid retrieval service is involved.

### Vocabulary aliases

The service currently normalizes MySQL/My SQL/MySQL Server/MySQL Workbench/mysqld; Jupyter/Jupyter Notebook; Java/JDK/Javac/Java Development Kit; NumPy/Num Py; Pandas; Scikit-learn/Scikit Learn/sklearn; Node.js/NodeJS/Node JS; Python/Python 3; Network/Internet/Connectivity; and PATH/environment variable/system path.

Initial symptom patterns include application launch, stopped service, refused/failed connection, authentication rejection, missing package/module/import, command/PATH, network, disk space, and compilation. A limited transliterated phrase such as `open avvatledu` is recognized as an application launch symptom; this is not broad Telugu semantic coverage.

## Ranking rules

Scores are deterministic ranking aids, not probabilities of repair success:

| Signal | Weight |
|---|---:|
| Exact canonical application match | +4.0 |
| Each shared symptom concept | +3.0, capped at +4.0 |
| Related launch/service or launch/connection pattern | +2.0 per pattern |
| Query-token overlap | Up to +2.0 |
| Fuzzy phrase similarity | Up to +0.75 |
| Relevant same-computer history | +2.0 |
| Relevant history elsewhere in same lab | +0.4 |
| Verification recency | Up to +0.5, decreasing over one year |
| Another lab | No score bonus; source location remains explicit |

Entries below 2.5 are suppressed. A score of 7 or greater is `strong_match`; 4 to less than 7 is `related_issue`; 2.5 to less than 4 is `limited_match`. Provenance eligibility is a hard requirement, not a score.

Application exactness and symptom incompatibility are applied before scoring. Same-computer identity contributes only 2 points and cannot alone pass the 2.5 threshold. Recency cannot outweigh the application and symptom signals. Stable ordering uses score, verification timestamp, then entry ID.

## Diagnostics and applicability

Where a selected computer and application provide a mapped check, the service reads the latest recorded check for that computer. Evidence older than 24 hours, missing checks, `unknown`, and `unsupported` checks are insufficient evidence. Failed diagnostics only support a historical repair when the check matches the repair's documented subject (for example, a failed MySQL service check and a service restart). A passing relevant check is conflicting evidence. This assessment is advisory and does not prove the historical root cause applies today.

Responses include:

- `supporting_evidence`: fresh checks that support the documented repair subject.
- `conflicting_evidence`: fresh relevant checks that conflict with an assumption behind the repair.
- `insufficient_evidence`: no selected computer, missing/stale/unknown/unsupported checks, or no check that directly tests applicability.
- `missing_information` and `applicability_limitations`: plain-language reasons to inspect current state before acting.

Sample diagnostic records retain `data_source: sample` and `is_demo: true`; the UI labels them as demonstration information. No diagnostic result causes an automatic repair.

## Same-computer and cross-computer retrieval

When a current computer is known, each match states `same_computer`, `same_laboratory`, or `another_laboratory`. A missing computer has `unspecified` source location. Cross-laboratory search stays within this single demonstration institution; no cross-institution sharing exists. A user-supplied lab filter restricts candidates to that demo lab.

Voice interpretation distinguishes possible duplicate unresolved reports from similar resolved incidents (`possible_duplicates` versus `possible_recurring`). These are troubleshooting aids. They do not merge reports or assert the same root cause.

## Provenance and accumulation

Every recommendation includes its original problem, symptoms, solution, source PC and lab, related fault and repair identifiers, verification evidence, verifier, timestamp, and demo flag. The frontend links to the knowledge record and source computer. Successful repair verification remains the only application workflow that creates trusted knowledge. Failed and unverified attempts remain in history but are not searchable as trusted knowledge. The system accumulates records; it does not train or fine-tune a model.

## API

`POST /api/solutions/search` is read-only and requires `DEMO_MODE=true` under the existing local evaluation access boundary.

Example request:

```json
{
  "query": "PC-23 lo MySQL open avvatledu. Previous solution emaina undha?",
  "application": "MySQL",
  "reported_symptoms": "The MySQL client does not open.",
  "computer_id": 23,
  "limit": 5
}
```

The numeric computer ID is illustrative; resolve a PC code using the computer API. The response contains `items`, the total number of relevant results, bounded `limit`, demo-data indicator, and a no-results message when appropriate. Each item has the entry/repair/fault IDs, verified repair and evidence, source location, `match_category`, `match_explanation`, `diagnostic_compatibility`, limitations, and demo provenance. `POST /api/voice/interpret` returns these same ranked result fields in `knowledge_matches` for FIND_SOLUTION and combined REPORT_FAULT requests.

## Security and performance

The query is validated and limited to 2,000 characters; application is 120 characters; symptoms are 1,000 characters; results are 1–20. Candidate scans are capped at 500 entries. SQL is generated through SQLAlchemy expressions, not user SQL. Search is read-only. The existing demo-mode and demo/real access boundaries are not weakened. Retrieved repair text is untrusted historical content; do not run commands described in it. Campus records are not sent to the LLM provider.

## Test and manual verification

Run `PYTHONPATH=backend pytest backend/tests` from the repository root. Retrieval mutation tests use the isolated seeded API fixture, not the persistent application database. The primary sample scenario remains PC-23 in Programming Laboratory with an open MySQL report and unknown service diagnostic; PC-03 in DBMS Laboratory has the earlier verified repair.

With the app running, submit the example above to `/api/solutions/search` or enter it into the editable assistant and interpret it. Confirm PC-03 attribution and that PC-23's service check is reported as insufficient/unknown. Use a separate isolated demo database to verify a new repair and confirm it appears in a subsequent search.

## Current limitations

- Keyword, concept, and fuzzy-text rules are deterministic and suitable for a small MVP dataset; relevance has not been validated statistically.
- Only curated application aliases and phrase patterns are recognized. Telugu-English coverage is limited and unvalidated.
- Diagnostic compatibility is based on current recorded checks and documented repair text, not causal inference.
- This release is demo-scoped; production identity, authorization, lab policy, and institutional data access are not implemented.
- A maximum of 500 active demo candidates are considered per request; a larger corpus may need database-side full-text or semantic retrieval after measurement.
- No actual repair is automatically applied.
