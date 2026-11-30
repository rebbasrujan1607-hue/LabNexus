# Examination Readiness

## Assessment model

`POST /api/exam-readiness/check` uses the five persisted demo examination profiles and their `required_checks` JSON. It selects demo computers in one demo laboratory (or a validated subset), fetches the latest `sample` diagnostic for each required check, and compares the result with the profile's expected result. The endpoint is read-only and does not alter diagnostics, computer health, or faults.

Readiness is distinct from general computer health. A healthy computer can remain not ready or unchecked for a particular subject when academic checks are missing, unknown, unsupported, stale, or failed.

## Check states and classification precedence

Each required check is reported as `passed`, `failed`, `warning`, `unknown`, `unsupported`, `missing`, or `stale`. A passing result must be the latest recorded result, have the exact expected result, and be inside the configured `DEMO_READINESS_STALE_SECONDS` window (default 86400 seconds). Existing sample timestamps are not changed.

Computer classification precedence is:

1. `offline`: recorded sample status says offline, or a recorded heartbeat is older than the sample freshness window.
2. `not_ready`: at least one fresh required check failed or mismatched.
3. `attention`: at least one required check has warning.
4. `unchecked`: any required result is missing, stale, unknown, or unsupported, or required evidence is otherwise incomplete.
5. `ready`: every required check has a fresh exact passing result.

All check explanations are retained even when another classification wins. New or never-seen computers do not become offline from the absence of a heartbeat alone; without evidence they remain unchecked. Demo records use only sample diagnostics. Real agent diagnostics are not exposed through this demo endpoint; a real operator-protected assessment path has not been added.

The denominator includes every selected computer. Percentage is `ready / total × 100`; empty selections report zero computers and `0.0%`, never 100%.

## Profiles

The endpoint reads the existing stored requirements for DBMS, Java, Python, Machine Learning, and Web Development. No second requirements list is maintained in the assessment service.

## Voice assistant

Local rule interpretation supports clear subject prompts such as “DBMS practical ki lab ready ga undha?” The profile is resolved from the stored profiles. If a lab cannot be resolved unambiguously, the response asks for laboratory context rather than selecting arbitrarily. The frontend can select a lab and re-submit the text. Assessment responses are computed from stored sample records, not a live computer test.

## Manual verification

1. Start the backend and open `/docs`.
2. Retrieve `GET /api/exam-profiles` and `GET /api/labs`.
3. Submit their IDs to `POST /api/exam-readiness/check`.
4. Inspect status counts and each computer's check explanations.
5. Confirm PC-23's MySQL service check remains unknown in the sample Programming Laboratory.
6. Try a Java voice request without a lab; confirm the API asks for lab context.

## Limitations

Sample evidence freshness defaults to one day, with the existing sample timestamps retained. The demo profile list includes program execution requirements but the monitoring agent does not yet execute academic programs; such missing/unsupported data cannot pass. No readiness claim is made about a physical lab.
