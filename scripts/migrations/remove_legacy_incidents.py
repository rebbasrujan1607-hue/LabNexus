"""One-time offline SQLite cleanup. No application imports or automatic execution."""

import argparse
import os
from pathlib import Path
import re
import sqlite3
import tempfile


LEGACY_TABLES = (
    "incident_events", "incident_evidence", "incident_faults", "incident_computers",
    "incident_correlations", "correlation_events", "incidents",
    "demo_simulation_commands", "demo_simulation_run_events",
    "demo_simulation_observations", "demo_simulation_runs",
)
FAULT_COLUMNS = {"simulation_run_id", "simulation_request_key"}
FAULT_TRIGGERS = {
    "simulated_faults_require_fictional_run", "simulated_faults_require_fictional_run_update",
    "simulated_faults_are_append_only_update", "simulated_faults_are_append_only_delete",
}
FAULT_INDEXES = {"ix_faults_simulation_run_id", "ux_faults_simulation_request_key"}
DEMO_LABS = ("DEMO-DBMS-LAB", "DEMO-PROG-LAB", "DEMO-ML-LAB")
ROOT = Path(__file__).resolve().parents[2]


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def tables(db):
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def columns(db, table):
    return {r[1] for r in db.execute(f"PRAGMA table_xinfo({quote(table)})")}


def check_integrity(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise RuntimeError("SQLite integrity check failed; no cleanup performed.")
    if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise RuntimeError("SQLite foreign-key check failed; no cleanup performed.")


def split_definitions(sql):
    """Split a CREATE TABLE body at top-level commas, respecting SQL quotes."""
    start, end = sql.index("("), sql.rindex(")")
    body = sql[start + 1:end]
    parts, begin, depth, delimiter, i = [], 0, 0, None, 0
    while i < len(body):
        ch = body[i]
        if delimiter:
            if ch == delimiter:
                if i + 1 < len(body) and body[i + 1] == delimiter:
                    i += 1
                else:
                    delimiter = None
        elif ch in "'\"`[":
            delimiter = "]" if ch == "[" else ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(body[begin:i].strip())
            begin = i + 1
        i += 1
    if delimiter or depth:
        raise RuntimeError("Unsupported faults table definition.")
    parts.append(body[begin:].strip())
    return parts, sql[end + 1:]


def clean_fault_schema(db):
    """Rebuild only faults when necessary, retaining other columns and constraints."""
    removed = columns(db, "faults") & FAULT_COLUMNS
    if not removed:
        return
    sql = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='faults'").fetchone()[0]
    definitions, suffix = split_definitions(sql)
    pattern = re.compile(r"\b(?:simulation_run_id|simulation_request_key)\b", re.I)
    kept = [part for part in definitions if not pattern.search(part)]
    if len(kept) == len(definitions):
        raise RuntimeError("Cannot safely remove simulation columns from faults.")
    objects = db.execute("SELECT type,name,sql FROM sqlite_master WHERE tbl_name='faults' AND type IN ('index','trigger') AND sql IS NOT NULL").fetchall()
    restore = []
    for kind, name, statement in objects:
        if name in FAULT_INDEXES or name in FAULT_TRIGGERS:
            continue
        if pattern.search(statement):
            raise RuntimeError("An unrecognized faults index or trigger uses legacy columns.")
        restore.append(statement)
    if "__labnexus_faults_clean" in tables(db):
        raise RuntimeError("A temporary cleanup table already exists.")
    info = db.execute('PRAGMA table_xinfo("faults")').fetchall()
    names = [r[1] for r in info if r[1] not in removed and r[6] == 0]
    fields = ",".join(map(quote, names))
    db.execute('CREATE TABLE "__labnexus_faults_clean" (' + ",".join(kept) + ")" + suffix)
    db.execute(f'INSERT INTO "__labnexus_faults_clean" ({fields}) SELECT {fields} FROM faults')
    db.execute('DROP TABLE faults')
    db.execute('ALTER TABLE "__labnexus_faults_clean" RENAME TO faults')
    for statement in restore:
        db.execute(statement)


def clean(db):
    present = tables(db)
    if not (present.intersection(LEGACY_TABLES) or ("faults" in present and columns(db, "faults") & FAULT_COLUMNS)):
        return {"diagnostics": 0, "faults": 0, "tables": 0}
    # Refuse unknown dependencies rather than dropping an unrelated table or record.
    for table in present - set(LEGACY_TABLES):
        for fk in db.execute(f"PRAGMA foreign_key_list({quote(table)})"):
            if fk[2] in LEGACY_TABLES and not (table == "faults" and fk[3] == "simulation_run_id"):
                raise RuntimeError("An unrelated table references legacy data; manual review required.")
    for name, sql in db.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger' AND sql IS NOT NULL"):
        owner = db.execute("SELECT tbl_name FROM sqlite_master WHERE type='trigger' AND name=?", (name,)).fetchone()[0]
        if owner not in LEGACY_TABLES and any(re.search(r"\b" + re.escape(t) + r"\b", sql, re.I) for t in LEGACY_TABLES):
            if name not in FAULT_TRIGGERS:
                raise RuntimeError("An unrecognized trigger references legacy data.")
    diagnostics, faults = [], []
    if "demo_simulation_observations" in present:
        if not {"demo_simulation_runs", "diagnostics", "computers", "labs"} <= present:
            raise RuntimeError("Incomplete simulation provenance.")
        rows = db.execute("""SELECT o.diagnostic_id, d.is_demo, d.data_source, c.is_demo, l.is_demo, l.lab_code, r.id, d.details
          FROM demo_simulation_observations o LEFT JOIN diagnostics d ON d.id=o.diagnostic_id
          LEFT JOIN computers c ON c.id=d.computer_id LEFT JOIN labs l ON l.id=c.lab_id
          LEFT JOIN demo_simulation_runs r ON r.id=o.simulation_run_id""").fetchall()
        if any(not (d and ds == "sample" and c and l and code in DEMO_LABS and run and
                    isinstance(details, str) and details.startswith("SIMULATED"))
               for _, d, ds, c, l, code, run, details in rows):
            raise RuntimeError("Simulation diagnostic provenance is ambiguous; no cleanup performed.")
        diagnostics = [row[0] for row in rows]
    if "faults" in present and "simulation_run_id" in columns(db, "faults"):
        rows = db.execute("""SELECT f.id, f.is_demo, c.is_demo, l.is_demo, l.lab_code, r.id, f.simulation_request_key
          FROM faults f LEFT JOIN computers c ON c.id=f.computer_id LEFT JOIN labs l ON l.id=c.lab_id
          LEFT JOIN demo_simulation_runs r ON r.id=f.simulation_run_id WHERE f.simulation_run_id IS NOT NULL""").fetchall() if "demo_simulation_runs" in present else []
        if "demo_simulation_runs" not in present and db.execute("SELECT 1 FROM faults WHERE simulation_run_id IS NOT NULL LIMIT 1").fetchone():
            raise RuntimeError("Missing simulation run provenance.")
        if any(not (f and c and l and code in DEMO_LABS and run and key and key.startswith(run + ":"))
               for _, f, c, l, code, run, key in rows):
            raise RuntimeError("Simulation fault provenance is ambiguous; no cleanup performed.")
        faults = [row[0] for row in rows]
        if faults and "repairs" in present:
            if any(db.execute("SELECT 1 FROM repairs WHERE fault_id=? LIMIT 1", (fid,)).fetchone() for fid in faults):
                raise RuntimeError("A simulated fault has a repair; manual review required.")
    for name in FAULT_TRIGGERS:
        db.execute(f"DROP TRIGGER IF EXISTS {quote(name)}")
    for table in LEGACY_TABLES:
        if table in present:
            db.execute(f"DROP TABLE {quote(table)}")
    # The pre-existing diagnostics policy is append-only. Restore it in the same
    # transaction after removing only the verified simulation-linked rows.
    diagnostic_guard = None
    if diagnostics:
        row = db.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name='diagnostics_are_append_only_delete'").fetchone()
        if row:
            diagnostic_guard = row[0]
            db.execute('DROP TRIGGER "diagnostics_are_append_only_delete"')
    db.executemany("DELETE FROM diagnostics WHERE id=?", [(i,) for i in diagnostics])
    if diagnostic_guard:
        db.execute(diagnostic_guard)
    db.executemany("DELETE FROM faults WHERE id=?", [(i,) for i in faults])
    if "faults" in present:
        clean_fault_schema(db)
    return {"diagnostics": len(diagnostics), "faults": len(faults), "tables": len(present.intersection(LEGACY_TABLES))}


def run(database, backup_dir):
    database, backup_dir = Path(database).resolve(), Path(backup_dir).resolve()
    if not database.is_file() or database.is_relative_to(backup_dir):
        raise ValueError("Provide an existing database and a separate backup directory.")
    if backup_dir.is_relative_to(ROOT) or database == backup_dir:
        raise ValueError("Backups must be outside the repository.")
    if any(part.casefold() in {"cloudstorage", "mobile documents", "dropbox", "onedrive", "google drive"} or part.casefold().startswith("onedrive - ") for part in backup_dir.parts):
        raise ValueError("Choose a private backup location outside cloud storage.")
    db = sqlite3.connect(database.as_uri() + "?mode=rw", uri=True, timeout=5, isolation_level=None)
    try:
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("PRAGMA legacy_alter_table=ON")
        db.execute("BEGIN IMMEDIATE")
        check_integrity(db)
        present = tables(db)
        if not (present.intersection(LEGACY_TABLES) or ("faults" in present and columns(db, "faults") & FAULT_COLUMNS)):
            db.execute("ROLLBACK")
            return {"diagnostics": 0, "faults": 0, "tables": 0}, None
        backup_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        private_dir = Path(tempfile.mkdtemp(prefix="labnexus-backup-", dir=backup_dir))
        os.chmod(private_dir, 0o700)
        backup = private_dir / "labnexus.sqlite"
        target = sqlite3.connect(backup)
        try:
            # A separate reader sees the committed snapshot while the write lock is held.
            reader = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)
            try:
                reader.backup(target)
            finally:
                reader.close()
            check_integrity(target)
        finally:
            target.close()
            os.chmod(backup, 0o600)
        result = clean(db)
        check_integrity(db)
        db.execute("COMMIT")
        return result, backup
    except Exception:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--backup-dir", required=True, type=Path)
    parser.add_argument("--confirm-offline", action="store_true", help="Confirm all LabNexus services using this database are stopped")
    args = parser.parse_args()
    if not args.confirm_offline:
        parser.error("Stop services first and pass --confirm-offline.")
    result, backup = run(args.database, args.backup_dir)
    print("Cleanup:", result)
    print("Private backup:", backup if backup else "not needed; already clean")
