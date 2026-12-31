-- Run with psql -X -v ON_ERROR_STOP=1 as migration owner AFTER migrations.
-- Dedicated database and pre-created login only. No credentials or role creation.
BEGIN;
SET LOCAL search_path=pg_catalog;
DO $$
BEGIN
 IF current_database() <> 'labnexus' OR NOT EXISTS (
   SELECT 1 FROM pg_roles r WHERE rolname='labnexus_runtime' AND rolcanlogin
     AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls)
     AND NOT has_database_privilege(r.oid,current_database(),'CREATE')
     AND NOT EXISTS (SELECT FROM pg_auth_members WHERE member=r.oid)
     AND NOT EXISTS (SELECT FROM pg_namespace n WHERE n.nspname !~ '^pg_'
                     AND has_schema_privilege(r.oid,n.oid,'CREATE'))
     AND NOT EXISTS (SELECT FROM pg_class WHERE relowner=r.oid)
 ) THEN RAISE EXCEPTION 'Unexpected database, missing login or excessive runtime privileges'; END IF;
END $$;
GRANT CONNECT ON DATABASE labnexus TO labnexus_runtime;
GRANT USAGE ON SCHEMA public TO labnexus_runtime;
GRANT SELECT, INSERT, UPDATE ON TABLE public.agent_credentials TO labnexus_runtime;
GRANT SELECT, INSERT, UPDATE ON TABLE public.agent_enrollments TO labnexus_runtime;
GRANT SELECT, INSERT, UPDATE ON TABLE public.agent_monitoring_capabilities TO labnexus_runtime;
GRANT SELECT ON TABLE public.alembic_version TO labnexus_runtime;
GRANT SELECT, INSERT ON TABLE public.cloud_agent_reports TO labnexus_runtime;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.cloud_rate_buckets TO labnexus_runtime;
GRANT SELECT, INSERT ON TABLE public.cloud_staff_identities TO labnexus_runtime;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.cloud_student_grants TO labnexus_runtime;
GRANT SELECT, INSERT, DELETE ON TABLE public.computer_icons TO labnexus_runtime;
GRANT SELECT, INSERT, UPDATE ON TABLE public.computers TO labnexus_runtime;
GRANT SELECT, INSERT, UPDATE ON TABLE public.diagnostic_states TO labnexus_runtime;
GRANT SELECT, INSERT ON TABLE public.diagnostics TO labnexus_runtime;
GRANT SELECT ON TABLE public.exam_profiles TO labnexus_runtime;
GRANT SELECT, INSERT, UPDATE ON TABLE public.faults TO labnexus_runtime;
GRANT SELECT, INSERT, UPDATE ON TABLE public.knowledge_base TO labnexus_runtime;
GRANT SELECT, INSERT, UPDATE ON TABLE public.labs TO labnexus_runtime;
GRANT SELECT, INSERT ON TABLE public.monitoring_icons TO labnexus_runtime;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.monitoring_snapshots TO labnexus_runtime;
GRANT SELECT, INSERT, UPDATE ON TABLE public.repairs TO labnexus_runtime;
GRANT SELECT, INSERT, UPDATE ON TABLE public.resource_sample_buckets TO labnexus_runtime;
GRANT SELECT ON TABLE public.resource_samples TO labnexus_runtime;
GRANT SELECT, INSERT, UPDATE ON TABLE public.staff_accounts TO labnexus_runtime;
GRANT SELECT, INSERT, DELETE ON TABLE public.staff_labs TO labnexus_runtime;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.staff_sessions TO labnexus_runtime;
GRANT SELECT, INSERT, UPDATE ON TABLE public.student_complaints TO labnexus_runtime;
GRANT SELECT, INSERT, UPDATE ON TABLE public.users TO labnexus_runtime;
GRANT USAGE ON SEQUENCE public.agent_credentials_id_seq TO labnexus_runtime;
GRANT USAGE ON SEQUENCE public.agent_enrollments_id_seq TO labnexus_runtime;
GRANT USAGE ON SEQUENCE public.computers_id_seq TO labnexus_runtime;
GRANT USAGE ON SEQUENCE public.diagnostic_states_id_seq TO labnexus_runtime;
GRANT USAGE ON SEQUENCE public.diagnostics_id_seq TO labnexus_runtime;
GRANT USAGE ON SEQUENCE public.faults_id_seq TO labnexus_runtime;
GRANT USAGE ON SEQUENCE public.knowledge_base_id_seq TO labnexus_runtime;
GRANT USAGE ON SEQUENCE public.labs_id_seq TO labnexus_runtime;
GRANT USAGE ON SEQUENCE public.repairs_id_seq TO labnexus_runtime;
GRANT USAGE ON SEQUENCE public.staff_accounts_id_seq TO labnexus_runtime;
GRANT USAGE ON SEQUENCE public.student_complaints_id_seq TO labnexus_runtime;
GRANT USAGE ON SEQUENCE public.users_id_seq TO labnexus_runtime;
-- Fail closed on unexpected effective DML, even if inherited via PUBLIC.
DO $$
DECLARE expected record;
BEGIN
 FOR expected IN
   SELECT c.oid, c.relname, coalesce(m.allowlist,'') AS allowed
   FROM pg_class c LEFT JOIN (VALUES
     ('agent_credentials', 'INSERT,SELECT,UPDATE'),
     ('agent_enrollments', 'INSERT,SELECT,UPDATE'),
     ('agent_monitoring_capabilities', 'INSERT,SELECT,UPDATE'),
     ('alembic_version', 'SELECT'),
     ('cloud_agent_reports', 'INSERT,SELECT'),
     ('cloud_rate_buckets', 'DELETE,INSERT,SELECT,UPDATE'),
     ('cloud_staff_identities', 'INSERT,SELECT'),
     ('cloud_student_grants', 'DELETE,INSERT,SELECT,UPDATE'),
     ('computer_icons', 'DELETE,INSERT,SELECT'),
     ('computers', 'INSERT,SELECT,UPDATE'),
     ('diagnostic_states', 'INSERT,SELECT,UPDATE'),
     ('diagnostics', 'INSERT,SELECT'),
     ('exam_profiles', 'SELECT'),
     ('faults', 'INSERT,SELECT,UPDATE'),
     ('knowledge_base', 'INSERT,SELECT,UPDATE'),
     ('labs', 'INSERT,SELECT,UPDATE'),
     ('monitoring_icons', 'INSERT,SELECT'),
     ('monitoring_snapshots', 'DELETE,INSERT,SELECT,UPDATE'),
     ('repairs', 'INSERT,SELECT,UPDATE'),
     ('resource_sample_buckets', 'INSERT,SELECT,UPDATE'),
     ('resource_samples', 'SELECT'),
     ('staff_accounts', 'INSERT,SELECT,UPDATE'),
     ('staff_labs', 'DELETE,INSERT,SELECT'),
     ('staff_sessions', 'DELETE,INSERT,SELECT,UPDATE'),
     ('student_complaints', 'INSERT,SELECT,UPDATE'),
     ('users', 'INSERT,SELECT,UPDATE')
   ) m(tbl,allowlist) ON c.relname=m.tbl
   WHERE c.relnamespace='public'::regnamespace AND c.relkind IN ('r','p','v','m','f')
 LOOP
   IF EXISTS (SELECT FROM unnest(ARRAY['SELECT','INSERT','DELETE','UPDATE','TRUNCATE','REFERENCES','TRIGGER']) p
              WHERE has_table_privilege('labnexus_runtime',expected.oid,p)
                    IS DISTINCT FROM (p=ANY(string_to_array(expected.allowed,',')))
                 OR has_table_privilege('labnexus_runtime',expected.oid,p||' WITH GRANT OPTION'))
   THEN RAISE EXCEPTION 'Review runtime privileges for %',expected.relname; END IF;
 END LOOP;
 IF EXISTS (
   SELECT FROM pg_class c WHERE c.relnamespace='public'::regnamespace AND c.relkind='S'
     AND (has_sequence_privilege('labnexus_runtime', c.oid, 'SELECT,UPDATE,USAGE WITH GRANT OPTION')
       OR has_sequence_privilege('labnexus_runtime', c.oid, 'USAGE') IS DISTINCT FROM
         (c.relname IN ('agent_credentials_id_seq',
                       'agent_enrollments_id_seq',
                       'computers_id_seq',
                       'diagnostic_states_id_seq',
                       'diagnostics_id_seq',
                       'faults_id_seq',
                       'knowledge_base_id_seq',
                       'labs_id_seq',
                       'repairs_id_seq',
                       'staff_accounts_id_seq',
                       'student_complaints_id_seq',
                       'users_id_seq')))
 ) THEN RAISE EXCEPTION 'Review runtime sequence permissions'; END IF;
 IF EXISTS (
   SELECT FROM pg_class c, unnest(ARRAY['SELECT','INSERT','UPDATE','REFERENCES']) p
   WHERE c.relnamespace='public'::regnamespace AND c.relkind IN ('r','p','v','m','f')
     AND ((has_any_column_privilege('labnexus_runtime',c.oid,p)
           AND NOT has_table_privilege('labnexus_runtime',c.oid,p))
          OR has_any_column_privilege('labnexus_runtime',c.oid,p||' WITH GRANT OPTION'))
 ) THEN RAISE EXCEPTION 'Review runtime column permissions'; END IF;
END $$;
COMMIT;
