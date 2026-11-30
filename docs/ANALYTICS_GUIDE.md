# Fault and Repair Analytics

## Scope and filters

`GET /api/analytics` is read-only and demo-scoped. It supports `lab_id`, `period=7d|30d|all`, and optional inclusive UTC calendar `start_date` and `end_date`. The default period is the last 30 days through the current UTC date. Invalid reversed ranges are rejected. Results carry `data_scope=demo` and `is_demo=true`.

The service aggregates complete database query results, not a frontend page of paginated faults. Laboratory status counts cover all demo computers in the selected labs. Fault report/application/computer groupings use records reported during the chosen date window. `most_unresolved_computers` reflects current unresolved statuses across available history, even when the report window is narrower.

## Metrics

- Fault totals, status and severity distributions count reports in period.
- Application groups include total and current status distribution for those period reports.
- Laboratory groups include period fault/unresolved counts and current computer health status distribution.
- Most affected computers count reports in period; most unresolved reflects current state.
- Potential recurrence groups use the existing application and normalized symptom concepts; they identify related reports, not a confirmed common cause.
- Repair attempts are grouped by their current verification status when created in the selected period. The verification rate is verified attempts divided by all attempts created in that period, using current state; it is not a historical snapshot.
- `verified_during_period` uses the server verification timestamp.
- Average and median resolution time use only resolved faults where both timestamps exist and `resolved_at >= reported_at`; the valid-record denominator is returned.
- Knowledge counts include active demo entries tied to verified repairs with verification details. Knowledge created in period uses entry creation time.
- The bounded 30-day daily series separately counts faults reported, repairs verified and knowledge entries created.

No user-facing statistic claims that LabNexus improved resolution time, predicts failures, or measures solution success. No knowledge usage events currently exist.

## Manual verification

Try `GET /api/analytics?period=all`, then filter with a lab ID from `GET /api/labs`; compare totals to the fault and repair endpoints. Use `period=7d` or explicit UTC dates to check date filtering. Verify that records returned are marked demo.

## Limitations

This prototype is limited to fictional demo records because product APIs remain demo-scoped until production identity and authorization exist. Trend timestamps use UTC and SQLite date aggregation. Recurrence labels are a troubleshooting signal only and may group symptoms with different causes.
