"""Frozen Phase 3 integrity rules shared by SQLite and PostgreSQL.

The PostgreSQL parent lookups hold row-share locks until commit. This prevents
concurrent parent provenance changes invalidating a successfully checked child.
The update-side checks use the lock already acquired on the updated row.
"""
from sqlalchemy.engine import Connection

# name, event/table clause, violation predicate, application-safe message.
RULES = (
    ('knowledge_base_requires_verified_repair_insert', 'BEFORE INSERT ON knowledge_base',
        """NOT EXISTS (
            SELECT 1 FROM repairs r
            WHERE r.id = NEW.repair_id
              AND r.verification_status = 'verified'
              AND r.verification_details IS NOT NULL
              AND trim(r.verification_details) <> ''
              AND r.verified_by_id IS NOT NULL
              AND r.verified_at IS NOT NULL
              AND r.is_demo = NEW.is_demo /*parent_lock*/)""",
        'knowledge entries require a verified repair with matching demo status'),
    ('knowledge_base_requires_verified_repair_update', 'BEFORE UPDATE OF repair_id, is_demo ON knowledge_base',
        """NOT EXISTS (
            SELECT 1 FROM repairs r
            WHERE r.id = NEW.repair_id
              AND r.verification_status = 'verified'
              AND r.verification_details IS NOT NULL
              AND trim(r.verification_details) <> ''
              AND r.verified_by_id IS NOT NULL
              AND r.verified_at IS NOT NULL
              AND r.is_demo = NEW.is_demo /*parent_lock*/)""",
        'knowledge entries require a verified repair with matching demo status'),
    ('verified_repair_cannot_be_downgraded_with_knowledge', 'BEFORE UPDATE OF verification_status, is_demo, fault_id, performed_by_id, verified_by_id ON repairs',
        """EXISTS (SELECT 1 FROM knowledge_base k WHERE k.repair_id = OLD.id)
          AND (NEW.verification_status <> 'verified' OR NEW.is_demo <> OLD.is_demo)""",
        'repair provenance cannot invalidate an existing knowledge entry'),
    ('diagnostics_are_append_only_update', 'BEFORE UPDATE ON diagnostics',
        """TRUE""",
        'diagnostic records are append-only'),
    ('diagnostics_are_append_only_delete', 'BEFORE DELETE ON diagnostics',
        """TRUE""",
        'diagnostic records are append-only'),
    ('computers_require_matching_lab_demo_flag', 'BEFORE INSERT ON computers',
        """NOT EXISTS (SELECT 1 FROM labs l WHERE l.id = NEW.lab_id AND l.is_demo = NEW.is_demo /*parent_lock*/)""",
        'computer and laboratory demo labels must match'),
    ('faults_require_matching_source_demo_flags', 'BEFORE INSERT ON faults',
        """NOT EXISTS (
            SELECT 1 FROM computers c, users u
            WHERE c.id = NEW.computer_id AND u.id = NEW.reported_by_id
              AND c.is_demo = NEW.is_demo AND u.is_demo = NEW.is_demo /*parent_lock*/)""",
        'fault, computer and reporting user demo labels must match'),
    ('repairs_require_matching_source_demo_flags', 'BEFORE INSERT ON repairs',
        """NOT EXISTS (
            SELECT 1 FROM faults f, users p
            WHERE f.id = NEW.fault_id AND p.id = NEW.performed_by_id
              AND f.is_demo = NEW.is_demo AND p.is_demo = NEW.is_demo /*parent_lock*/) OR (NEW.verified_by_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM users v WHERE v.id = NEW.verified_by_id AND v.is_demo = NEW.is_demo /*parent_lock*/))""",
        'repair and related records must have matching demo labels'),
    ('diagnostics_require_matching_computer_demo_flag', 'BEFORE INSERT ON diagnostics',
        """NOT EXISTS (SELECT 1 FROM computers c WHERE c.id = NEW.computer_id AND c.is_demo = NEW.is_demo /*parent_lock*/)""",
        'diagnostic and computer demo labels must match'),
    ('computers_preserve_demo_provenance_update', 'BEFORE UPDATE OF is_demo, lab_id ON computers',
        """NOT EXISTS (SELECT 1 FROM labs l WHERE l.id = NEW.lab_id AND l.is_demo = NEW.is_demo /*parent_lock*/)
          OR EXISTS (SELECT 1 FROM faults f WHERE f.computer_id = OLD.id AND f.is_demo <> NEW.is_demo)
          OR EXISTS (SELECT 1 FROM diagnostics d WHERE d.computer_id = OLD.id AND d.is_demo <> NEW.is_demo)""",
        'computer demo label must match its history and laboratory'),
    ('labs_preserve_demo_provenance_update', 'BEFORE UPDATE OF is_demo ON labs',
        """EXISTS (SELECT 1 FROM computers c WHERE c.lab_id = OLD.id AND c.is_demo <> NEW.is_demo)""",
        'laboratory demo label must match its computers'),
    ('users_preserve_demo_provenance_update', 'BEFORE UPDATE OF is_demo ON users',
        """EXISTS (SELECT 1 FROM faults f WHERE f.reported_by_id = OLD.id AND f.is_demo <> NEW.is_demo)
          OR EXISTS (SELECT 1 FROM repairs r WHERE (r.performed_by_id = OLD.id OR r.verified_by_id = OLD.id) AND r.is_demo <> NEW.is_demo)""",
        'user demo label must match its maintenance history'),
    ('faults_preserve_demo_provenance_update', 'BEFORE UPDATE OF is_demo, computer_id, reported_by_id ON faults',
        """NOT EXISTS (
            SELECT 1 FROM computers c, users u
            WHERE c.id = NEW.computer_id AND u.id = NEW.reported_by_id
              AND c.is_demo = NEW.is_demo AND u.is_demo = NEW.is_demo /*parent_lock*/) OR EXISTS (SELECT 1 FROM repairs r WHERE r.fault_id = OLD.id AND r.is_demo <> NEW.is_demo)""",
        'fault demo label must match its related history'),
    ('repairs_preserve_demo_provenance_update', 'BEFORE UPDATE OF is_demo, fault_id, performed_by_id, verified_by_id ON repairs',
        """NOT EXISTS (
            SELECT 1 FROM faults f, users u
            WHERE f.id = NEW.fault_id AND u.id = NEW.performed_by_id
              AND f.is_demo = NEW.is_demo AND u.is_demo = NEW.is_demo /*parent_lock*/) OR (NEW.verified_by_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM users v WHERE v.id = NEW.verified_by_id AND v.is_demo = NEW.is_demo /*parent_lock*/)) OR EXISTS (
            SELECT 1 FROM knowledge_base k WHERE k.repair_id = OLD.id AND k.is_demo <> NEW.is_demo
        )""",
        'repair demo label must match its related history'),
    ('agent_credentials_require_real_computer_insert', 'BEFORE INSERT ON agent_credentials',
        """NOT EXISTS (SELECT 1 FROM computers c WHERE c.id = NEW.computer_id AND c.is_demo = false /*parent_lock*/)""",
        'monitoring agents can only be bound to real computers'),
    ('agent_credentials_require_real_computer_update', 'BEFORE UPDATE OF computer_id ON agent_credentials',
        """NOT EXISTS (SELECT 1 FROM computers c WHERE c.id = NEW.computer_id AND c.is_demo = false /*parent_lock*/)""",
        'monitoring agents can only be bound to real computers'),
    ('complaint_lab_computer_insert', 'BEFORE INSERT ON student_complaints',
        """NOT EXISTS (SELECT 1 FROM computers c WHERE c.id = NEW.computer_id AND c.lab_id = NEW.lab_id /*parent_lock*/)""",
        'complaint computer must belong to laboratory'),
    ('complaint_lab_computer_update', 'BEFORE UPDATE OF lab_id, computer_id ON student_complaints',
        """NOT EXISTS (SELECT 1 FROM computers c WHERE c.id = NEW.computer_id AND c.lab_id = NEW.lab_id /*parent_lock*/)""",
        'complaint computer must belong to laboratory'),
    ('computers_preserve_complaint_lab', 'BEFORE UPDATE OF lab_id ON computers',
        """EXISTS (SELECT 1 FROM student_complaints c WHERE c.computer_id = OLD.id AND c.lab_id <> NEW.lab_id)""",
        'computer has complaints in its laboratory'),
)


def install_integrity_rules(connection: Connection) -> None:
    """Install the same 19 row-level checks on either supported database."""
    dialect = connection.dialect.name
    if dialect not in {"sqlite", "postgresql"}:
        raise ValueError("Unsupported integrity trigger dialect")
    for name, event, predicate, message in RULES:
        table = event.rsplit(" ON ", 1)[1]
        if dialect == "sqlite":
            connection.exec_driver_sql(f"DROP TRIGGER IF EXISTS {name}")
            condition = predicate.replace("/*parent_lock*/", "")
            connection.exec_driver_sql(
                f"CREATE TRIGGER {name} {event} WHEN {condition} "
                f"BEGIN SELECT RAISE(ABORT, '{message}'); END"
            )
        else:
            # Names, predicates, and messages are frozen source constants, never input.
            function = f"ln_{name}"
            condition = predicate.replace("/*parent_lock*/", "FOR SHARE")
            return_row = "OLD" if event.startswith("BEFORE DELETE") else "NEW"
            connection.exec_driver_sql(
                f"CREATE OR REPLACE FUNCTION {function}() RETURNS trigger "
                f"LANGUAGE plpgsql AS $$ BEGIN IF {condition} THEN "
                f"RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '{message}'; "
                f"END IF; RETURN {return_row}; END; $$"
            )
            connection.exec_driver_sql(f"DROP TRIGGER IF EXISTS {name} ON {table}")
            connection.exec_driver_sql(
                f"CREATE TRIGGER {name} {event} FOR EACH ROW EXECUTE FUNCTION {function}()"
            )
