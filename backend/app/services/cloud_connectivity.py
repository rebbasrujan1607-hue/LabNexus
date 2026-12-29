"""Opt-in inactive-host startup probe. No HTTP endpoint, writes, or raw errors."""
from sqlalchemy import text


# Ignore managed extension objects, but count ordinary user relations, routines,
# and independently defined types across every non-system schema.
_EMPTY_DATABASE = text("""
    SELECT NOT (
        EXISTS (
            SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE left(n.nspname, 3) <> 'pg_' AND n.nspname <> 'information_schema'
              AND c.relkind IN ('r','p','v','m','f','S','c')
              AND NOT EXISTS (SELECT 1 FROM pg_depend d
                  WHERE d.classid='pg_catalog.pg_class'::regclass
                    AND d.objid=c.oid AND d.deptype='e')
        ) OR EXISTS (
            SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
            WHERE left(n.nspname, 3) <> 'pg_' AND n.nspname <> 'information_schema'
              AND NOT EXISTS (SELECT 1 FROM pg_depend d
                  WHERE d.classid='pg_catalog.pg_proc'::regclass
                    AND d.objid=p.oid AND d.deptype='e')
        ) OR EXISTS (
            SELECT 1 FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace
            WHERE left(n.nspname, 3) <> 'pg_' AND n.nspname <> 'information_schema'
              AND t.typtype IN ('d','e','r','m')
              AND NOT EXISTS (SELECT 1 FROM pg_depend d
                  WHERE d.classid='pg_catalog.pg_type'::regclass
                    AND d.objid=t.oid AND d.deptype='e')
        )
    )
""")

_ROLE_CHECKS = text("""
    SELECT current_database()::text = :expected_database AS database_matches,
           current_user = session_user AND current_user::text = :expected_role AS role_matches,
           r.rolcanlogin AND NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole
               OR r.rolreplication OR r.rolbypassrls)
               AND NOT EXISTS (
                   SELECT 1 FROM pg_roles other
                   WHERE other.oid <> r.oid AND pg_has_role(r.oid, other.oid, 'MEMBER')
               )
               AND NOT pg_has_role(r.oid, db.datdba, 'MEMBER')
               AND NOT has_database_privilege(current_user, current_database(), 'CREATE')
               AND has_database_privilege(current_user, current_database(), 'CONNECT')
               AND NOT EXISTS (
                   SELECT 1 FROM pg_namespace n
                   WHERE left(n.nspname, 3) <> 'pg_' AND n.nspname <> 'information_schema'
                     AND (pg_has_role(r.oid, n.nspowner, 'MEMBER')
                          OR has_schema_privilege(r.oid, n.oid, 'CREATE'))
               ) AS runtime_restricted,
           current_schema() = 'public'
               AND has_schema_privilege(current_user, 'public', 'USAGE')
               AND NOT has_schema_privilege(current_user, 'public', 'CREATE') AS schema_ready,
           NOT has_database_privilege(current_user, current_database(), 'TEMP') AS no_temp
    FROM pg_roles r JOIN pg_database db ON db.datname=current_database()
    WHERE r.rolname=current_user
""")


CONNECTIVITY_FLAGS = (
    "configured_verify_full", "target_matches", "connected", "verified_tls", "read_only",
    "postgresql_18", "postgresql_18_7", "database_matches", "role_matches", "runtime_restricted",
    "schema_ready", "no_temp", "database_empty", "no_migration_revision", "checks_completed",
)


def runtime_role_checks(connection, *, expected_database, expected_role):
    """Read-only target, role and schema checks shared with pilot startup."""
    return connection.execute(_ROLE_CHECKS, {
        "expected_role": expected_role, "expected_database": expected_database,
    }).mappings().one()


def probe_cloud_connectivity(engine, *, expected_database: str, expected_role: str,
                             on_progress=None, on_failure=None) -> dict[str, bool]:
    """Run the existing read-only checks; optional callbacks are internal diagnostics."""
    result = dict.fromkeys(CONNECTIVITY_FLAGS, False)
    try:
        if (engine.dialect.name != "postgresql" or engine.url.query.get("sslmode") != "verify-full"
                or not engine.url.query.get("sslrootcert")):
            return result
        result["configured_verify_full"] = True
        if engine.url.database != expected_database or engine.url.username != expected_role:
            return result
        result["target_matches"] = True
        with engine.connect() as connection:
            result["connected"] = True
            if on_progress:
                on_progress(result)
            if not connection.connection.driver_connection.pgconn.ssl_in_use:
                return result
            # Successful verify-full connection also verifies hostname and CA.
            result["verified_tls"] = True
            if on_progress:
                on_progress(result)
            connection.execute(text("SET TRANSACTION READ ONLY"))
            connection.execute(text("SET LOCAL statement_timeout = '5s'"))
            result["read_only"] = connection.scalar(text("SHOW transaction_read_only")) == "on"
            if not result["read_only"]:
                return result
            version = int(connection.scalar(text("SELECT current_setting('server_version_num')")))
            result["postgresql_18"] = 180000 <= version < 190000
            result["postgresql_18_7"] = version == 180007
            row = runtime_role_checks(connection, expected_database=expected_database,
                                      expected_role=expected_role)
            for key in ("database_matches", "role_matches", "runtime_restricted", "schema_ready", "no_temp"):
                result[key] = row[key] is True
            result["database_empty"] = connection.scalar(_EMPTY_DATABASE) is True
            result["no_migration_revision"] = connection.scalar(
                text("SELECT to_regclass('public.alembic_version') IS NULL")) is True
            result["checks_completed"] = True
            # Connection context rolls back SET LOCAL and all read-only work.
    except Exception as error:
        # Do not log exceptions, DSNs, role names, endpoint names or SQL values.
        result["checks_completed"] = False
        if on_failure:
            on_failure(error)
    finally:
        # Do not leave a diagnostic connection keeping an inactive service warm.
        try:
            engine.dispose()
        except Exception as error:
            result["checks_completed"] = False
            if on_failure:
                on_failure(error)
        if on_progress:
            on_progress(result)
    return result
