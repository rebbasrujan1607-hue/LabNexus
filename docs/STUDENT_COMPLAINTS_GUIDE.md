# Phase 1: Student Complaints and staff access

## Local setup

Start LabNexus using the existing `./start-labnexus.sh` or `docker compose up --build`.
The first administrator must be provisioned on the local installation. In a separate
terminal, use one of the following commands and enter a unique password when prompted:

```bash
source .venv/bin/activate
PYTHONPATH=backend python -m app.manage_staff your-admin-username
```

For Compose, after the updated backend is running:

```bash
docker compose exec backend python -m app.manage_staff your-admin-username
```

The command adds an administrator; it does not replace existing users or data.
Sign in through **Staff sign in**, then use **Manage users** to provision faculty
and assistants and assign their laboratories. Account access changes revoke existing
staff sessions. The installation administrator manages staff accounts; students have
no account. Never share staff passwords or the monitoring operator token.

## Access and workflow

| Capability | Admin | Lab Faculty | Lab Assistant | Student |
|---|---|---|---|---|
| Monitoring, readiness, voice, computer history | Yes | Yes | Yes | No |
| View complaints | Yes | Assigned labs | Assigned labs | Shared anonymous list |
| Submit complaints | No | No | No | Yes |
| Mark solved | No | No | Assigned labs | No |
| Manage labs/computers | Yes | No | Assigned labs | No |
| Manage staff users | Yes | No | No | No |

Monitoring still requires its existing operator credential for protected diagnostics.
The staff session is separate from monitoring and agent credentials. Local staff
access is limited to the central installation. Compose trusts only the configured
frontend service as its proxy; keep the frontend port bound to host loopback.
Hosted previews retain their existing read-only fictional-data boundary and do not
enable the local complaint or staff APIs.

Open the local site and choose **Add Complaint**. Select a lab, its computer,
Software or Hardware, and enter a description without personal information.
Students need no login. A successful report is Pending. A duplicate displays
“This complaint already exists.” Assistants can confirm **Mark as Solved**;
faculty have read-only access. Lists refresh every 15 seconds and retain solved
history. A solved issue may be reported again.

## Matching and privacy

Descriptions are normalized using Unicode normalization, case folding, punctuation
removal and whitespace folding. A pending match must share lab, computer and category.
For selected known components, a single explicit symptom (launch, installation,
authentication, connection, flicker or power) can also match. Unknown or ambiguous
symptoms are accepted unless the normalized text matches exactly. This is a
conservative rule system, not general language understanding; no external AI or
similarity probability is used.

SQLite submissions take a write lock before checking pending matches. A partial
unique index also protects normalized exact matches. Resolution uses a conditional
update so retries preserve the first timestamp. New tables are created additively;
existing users and maintenance records remain unchanged.

Complaint records contain no student identity fields. Free text can still contain
personal information if a student enters it. The form asks students not to include
it. Server, browser or infrastructure access logs may record requests and network
addresses; do not interpret this as guaranteed anonymity. Do not configure body
logging. The local rate limiter is process scoped and does not identify students.

## Manual verification

1. Open the local site signed out. Submit a hardware complaint for an existing lab
   and computer, then submit an equivalent description. Verify the duplicate message.
2. Sign in as assigned faculty and check filters and read-only access.
3. Sign in as the assigned assistant, confirm **Mark as Solved**, then sign out.
   The student list refreshes automatically. Submit the same problem again.
4. Try a staff account assigned to a different lab and verify its staff view cannot
   access or resolve that lab's complaints. Check monitoring using the usual
   operator session and agent commands.

The matching and access tests use temporary SQLite databases. The local web
acceptance flow can be tested without changing existing installation records.
