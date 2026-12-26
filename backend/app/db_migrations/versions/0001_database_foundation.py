"""Initial dual-engine schema, including the pre-Alembic SQLite upgrade.

Revision ID: 0001_database_foundation
Revises: None

Frozen schema: do not derive the revision from current ORM models.
Unversioned SQLite installations are adopted additively; no tables or records
are rebuilt or removed. Unversioned PostgreSQL must be empty.
"""
from alembic import op
import sqlalchemy as sa

from app.db_migrations.integrity_v1 import install_integrity_rules

revision = "0001_database_foundation"
down_revision = None
branch_labels = None
depends_on = None


def _create_table(name, *args, **kwargs):
    if not sa.inspect(op.get_bind()).has_table(name):
        op.create_table(name, *args, **kwargs)


def _create_index(name, table, columns, **kwargs):
    if name not in {index["name"] for index in sa.inspect(op.get_bind()).get_indexes(table)}:
        op.create_index(name, table, columns, **kwargs)


def _adopt_legacy_sqlite(bind):
    # These columns are the only historical additive schema changes. Existing
    # SQLite tables and constraints remain untouched, including old records.
    additions = {
        "computers": (
            sa.Column("display_name", sa.String(120), nullable=True),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("monitoring_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        ),
        "diagnostics": (sa.Column("metric_data", sa.JSON(), nullable=True),),
    }
    inspector = sa.inspect(bind)
    for table, columns in additions.items():
        if inspector.has_table(table):
            existing = {column["name"] for column in inspector.get_columns(table)}
            for column in columns:
                if column.name not in existing:
                    op.add_column(table, column)


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        _adopt_legacy_sqlite(bind)
    elif bind.dialect.name == "postgresql":
        if set(sa.inspect(bind).get_table_names()) - {"alembic_version"}:
            raise RuntimeError("Refusing to adopt an unversioned non-empty PostgreSQL database.")
    else:
        raise RuntimeError("Unsupported database engine.")
    _create_table('exam_profiles',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('subject', sa.String(length=120), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('required_checks', sa.JSON(), nullable=False),
    sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('is_demo', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_exam_profiles')),
    sa.UniqueConstraint('name', name=op.f('uq_exam_profiles_name'))
    )
    _create_index('ix_exam_profiles_subject_active', 'exam_profiles', ['subject', 'is_active'], unique=False)
    _create_table('labs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('lab_code', sa.String(length=64), nullable=False),
    sa.Column('name', sa.String(length=160), nullable=False),
    sa.Column('location', sa.String(length=240), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('is_demo', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_labs')),
    sa.UniqueConstraint('lab_code', name=op.f('uq_labs_lab_code'))
    )
    _create_table('monitoring_icons',
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.Column('png', sa.LargeBinary(), nullable=False),
    sa.PrimaryKeyConstraint('sha256', name=op.f('pk_monitoring_icons'))
    )
    _create_table('monitoring_operator_sessions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('session_id_hash', sa.String(length=64), nullable=False),
    sa.Column('credential_version', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_activity_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_monitoring_operator_sessions'))
    )
    _create_index(op.f('ix_monitoring_operator_sessions_credential_version'), 'monitoring_operator_sessions', ['credential_version'], unique=False)
    _create_index(op.f('ix_monitoring_operator_sessions_expires_at'), 'monitoring_operator_sessions', ['expires_at'], unique=False)
    _create_index(op.f('ix_monitoring_operator_sessions_session_id_hash'), 'monitoring_operator_sessions', ['session_id_hash'], unique=True)
    _create_table('staff_accounts',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('username', sa.String(length=80), nullable=False),
    sa.Column('password_hash', sa.Text(), nullable=False),
    sa.Column('role', sa.String(length=32), nullable=False),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.CheckConstraint("role IN ('admin','faculty','lab_assistant')", name=op.f('ck_staff_accounts_staff_role_supported')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_staff_accounts')),
    sa.UniqueConstraint('username', name=op.f('uq_staff_accounts_username'))
    )
    _create_table('users',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=160), nullable=False),
    sa.Column('email', sa.String(length=320), nullable=False),
    sa.Column('role', sa.String(length=32), nullable=False),
    sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('is_demo', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("role IN ('admin', 'faculty', 'lab_assistant')", name=op.f('ck_users_role_supported')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_users')),
    sa.UniqueConstraint('email', name=op.f('uq_users_email'))
    )
    _create_index('ix_users_role_active', 'users', ['role', 'is_active'], unique=False)
    _create_table('computers',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('lab_id', sa.Integer(), nullable=False),
    sa.Column('pc_code', sa.String(length=32), nullable=False),
    sa.Column('hostname', sa.String(length=255), nullable=True),
    sa.Column('operating_system', sa.String(length=160), nullable=True),
    sa.Column('display_name', sa.String(length=120), nullable=True),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('monitoring_enabled', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('status', sa.String(length=24), server_default='unchecked', nullable=False),
    sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('is_demo', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("status IN ('healthy', 'attention', 'critical', 'offline', 'unchecked')", name=op.f('ck_computers_status_supported')),
    sa.ForeignKeyConstraint(['lab_id'], ['labs.id'], name=op.f('fk_computers_lab_id_labs'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_computers')),
    sa.UniqueConstraint('lab_id', 'pc_code', name='uq_computers_lab_pc_code')
    )
    _create_index('ix_computers_status', 'computers', ['status'], unique=False)
    _create_table('staff_labs',
    sa.Column('staff_id', sa.Integer(), nullable=False),
    sa.Column('lab_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['lab_id'], ['labs.id'], name=op.f('fk_staff_labs_lab_id_labs'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['staff_id'], ['staff_accounts.id'], name=op.f('fk_staff_labs_staff_id_staff_accounts'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('staff_id', 'lab_id', name=op.f('pk_staff_labs'))
    )
    _create_table('staff_sessions',
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('staff_id', sa.Integer(), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['staff_id'], ['staff_accounts.id'], name=op.f('fk_staff_sessions_staff_id_staff_accounts'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('token_hash', name=op.f('pk_staff_sessions'))
    )
    _create_index(op.f('ix_staff_sessions_staff_id'), 'staff_sessions', ['staff_id'], unique=False)
    _create_table('agent_credentials',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('computer_id', sa.Integer(), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_used_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['computer_id'], ['computers.id'], name=op.f('fk_agent_credentials_computer_id_computers'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_agent_credentials')),
    sa.UniqueConstraint('computer_id', name='uq_agent_credentials_computer')
    )
    _create_index(op.f('ix_agent_credentials_token_hash'), 'agent_credentials', ['token_hash'], unique=True)
    _create_table('agent_enrollments',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('computer_id', sa.Integer(), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('check_interval_seconds', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('consumed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['computer_id'], ['computers.id'], name=op.f('fk_agent_enrollments_computer_id_computers'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_agent_enrollments'))
    )
    _create_index('ix_agent_enrollments_computer_expiry', 'agent_enrollments', ['computer_id', 'expires_at'], unique=False)
    _create_index(op.f('ix_agent_enrollments_expires_at'), 'agent_enrollments', ['expires_at'], unique=False)
    _create_index(op.f('ix_agent_enrollments_token_hash'), 'agent_enrollments', ['token_hash'], unique=True)
    _create_table('agent_monitoring_capabilities',
    sa.Column('computer_id', sa.Integer(), nullable=False),
    sa.Column('extended_enabled', sa.Boolean(), nullable=False),
    sa.Column('reported_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['computer_id'], ['computers.id'], name=op.f('fk_agent_monitoring_capabilities_computer_id_computers'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('computer_id', name=op.f('pk_agent_monitoring_capabilities'))
    )
    _create_table('computer_icons',
    sa.Column('computer_id', sa.Integer(), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.ForeignKeyConstraint(['computer_id'], ['computers.id'], name=op.f('fk_computer_icons_computer_id_computers'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['sha256'], ['monitoring_icons.sha256'], name=op.f('fk_computer_icons_sha256_monitoring_icons'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('computer_id', 'sha256', name=op.f('pk_computer_icons'))
    )
    _create_table('diagnostics',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('computer_id', sa.Integer(), nullable=False),
    sa.Column('check_name', sa.String(length=80), nullable=False),
    sa.Column('check_category', sa.String(length=80), nullable=False),
    sa.Column('result', sa.String(length=24), nullable=False),
    sa.Column('measured_value', sa.Float(), nullable=True),
    sa.Column('metric_data', sa.JSON(), nullable=True),
    sa.Column('details', sa.Text(), nullable=True),
    sa.Column('data_source', sa.String(length=24), nullable=False),
    sa.Column('is_demo', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('checked_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("(data_source = 'sample') = is_demo", name=op.f('ck_diagnostics_sample_source_is_demo')),
    sa.CheckConstraint("check_name IN ('mysql_installed', 'mysql_service_running', 'mysql_connection', 'mysql_query_execution', 'python_installed', 'java_installed', 'java_compiler_available', 'java_program_execution', 'python_program_execution', 'jupyter_installed', 'numpy_installed', 'pandas_installed', 'sklearn_installed', 'nodejs_installed', 'browser_available', 'network_connected', 'disk_space', 'cpu_usage', 'ram_usage')", name=op.f('ck_diagnostics_check_name_supported')),
    sa.CheckConstraint("data_source IN ('agent', 'manual', 'sample')", name=op.f('ck_diagnostics_data_source_supported')),
    sa.CheckConstraint("result IN ('passed', 'failed', 'warning', 'unknown', 'unsupported')", name=op.f('ck_diagnostics_result_supported')),
    sa.CheckConstraint('length(trim(check_category)) > 0', name=op.f('ck_diagnostics_category_not_empty')),
    sa.ForeignKeyConstraint(['computer_id'], ['computers.id'], name=op.f('fk_diagnostics_computer_id_computers'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_diagnostics'))
    )
    _create_index('ix_diagnostics_computer_check_latest', 'diagnostics', ['computer_id', 'check_name', 'checked_at'], unique=False)
    _create_table('faults',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('computer_id', sa.Integer(), nullable=False),
    sa.Column('reported_by_id', sa.Integer(), nullable=False),
    sa.Column('application', sa.String(length=120), nullable=True),
    sa.Column('title', sa.String(length=240), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('reported_symptoms', sa.Text(), nullable=False),
    sa.Column('severity', sa.String(length=24), server_default='unknown', nullable=False),
    sa.Column('status', sa.String(length=24), server_default='open', nullable=False),
    sa.Column('input_method', sa.String(length=32), server_default='manual', nullable=False),
    sa.Column('transcription', sa.Text(), nullable=True),
    sa.Column('is_demo', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('reported_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("input_method IN ('wispr_flow_dictation', 'manual', 'monitoring_agent', 'other_voice')", name=op.f('ck_faults_input_method_supported')),
    sa.CheckConstraint("severity IN ('unknown', 'low', 'medium', 'high', 'critical')", name=op.f('ck_faults_severity_supported')),
    sa.CheckConstraint("status IN ('open', 'in_progress', 'resolved', 'escalated')", name=op.f('ck_faults_status_supported')),
    sa.ForeignKeyConstraint(['computer_id'], ['computers.id'], name=op.f('fk_faults_computer_id_computers'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['reported_by_id'], ['users.id'], name=op.f('fk_faults_reported_by_id_users'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_faults'))
    )
    _create_index('ix_faults_application', 'faults', ['application'], unique=False)
    _create_index(op.f('ix_faults_computer_id'), 'faults', ['computer_id'], unique=False)
    _create_index(op.f('ix_faults_reported_by_id'), 'faults', ['reported_by_id'], unique=False)
    _create_index('ix_faults_status_reported_at', 'faults', ['status', 'reported_at'], unique=False)
    _create_table('monitoring_snapshots',
    sa.Column('computer_id', sa.Integer(), nullable=False),
    sa.Column('checked_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('payload', sa.JSON(), nullable=False),
    sa.ForeignKeyConstraint(['computer_id'], ['computers.id'], name=op.f('fk_monitoring_snapshots_computer_id_computers'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('computer_id', name=op.f('pk_monitoring_snapshots'))
    )
    _create_table('resource_samples',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('computer_id', sa.Integer(), nullable=False),
    sa.Column('checked_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('cpu_percent', sa.Float(), nullable=True),
    sa.Column('ram_percent', sa.Float(), nullable=True),
    sa.ForeignKeyConstraint(['computer_id'], ['computers.id'], name=op.f('fk_resource_samples_computer_id_computers'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_resource_samples')),
    sa.UniqueConstraint('computer_id', 'checked_at', name=op.f('uq_resource_samples_computer_id'))
    )
    _create_index(op.f('ix_resource_samples_checked_at'), 'resource_samples', ['checked_at'], unique=False)
    _create_index('ix_resource_samples_computer_time', 'resource_samples', ['computer_id', 'checked_at'], unique=False)
    _create_table('student_complaints',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('lab_id', sa.Integer(), nullable=False),
    sa.Column('computer_id', sa.Integer(), nullable=False),
    sa.Column('category', sa.String(length=16), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('normalized', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('reported_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("(status = 'pending' AND resolved_at IS NULL) OR (status = 'solved' AND resolved_at IS NOT NULL)", name=op.f('ck_student_complaints_complaint_resolution')),
    sa.CheckConstraint("category IN ('software','hardware')", name=op.f('ck_student_complaints_complaint_category')),
    sa.CheckConstraint("status IN ('pending','solved')", name=op.f('ck_student_complaints_complaint_status')),
    sa.CheckConstraint('length(trim(description)) BETWEEN 3 AND 1000', name=op.f('ck_student_complaints_complaint_description_length')),
    sa.ForeignKeyConstraint(['computer_id'], ['computers.id'], name=op.f('fk_student_complaints_computer_id_computers'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['lab_id'], ['labs.id'], name=op.f('fk_student_complaints_lab_id_labs'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_student_complaints'))
    )
    _create_index('ix_complaints_status_lab', 'student_complaints', ['status', 'lab_id'], unique=False)
    if bind.dialect.name == "sqlite":
        _create_index('uq_complaint_pending_normalized', 'student_complaints',
                      ['lab_id', 'computer_id', 'category', 'normalized'], unique=True,
                      sqlite_where=sa.text("status = 'pending'"))
    else:
        # A 1000-character Unicode value can exceed PostgreSQL's B-tree entry
        # size. Hash the complete value (escape bytea input backslashes first).
        op.create_index('uq_complaint_pending_normalized_hash', 'student_complaints',
                        ['lab_id', 'computer_id', 'category',
                         sa.text("sha256(CAST(replace(normalized, chr(92), chr(92) || chr(92)) AS BYTEA))")],
                        unique=True, postgresql_where=sa.text("status = 'pending'"))
    _create_table('repairs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('fault_id', sa.Integer(), nullable=False),
    sa.Column('performed_by_id', sa.Integer(), nullable=False),
    sa.Column('repair_description', sa.Text(), nullable=False),
    sa.Column('verification_details', sa.Text(), nullable=True),
    sa.Column('verification_status', sa.String(length=24), server_default='unverified', nullable=False),
    sa.Column('verified_by_id', sa.Integer(), nullable=True),
    sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('input_method', sa.String(length=32), server_default='manual', nullable=False),
    sa.Column('transcription', sa.Text(), nullable=True),
    sa.Column('is_demo', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("input_method IN ('wispr_flow_dictation', 'manual', 'monitoring_agent', 'other_voice')", name=op.f('ck_repairs_input_method_supported')),
    sa.CheckConstraint("verification_status <> 'verified' OR (verification_details IS NOT NULL AND length(trim(verification_details)) > 0 AND verified_by_id IS NOT NULL AND verified_at IS NOT NULL)", name=op.f('ck_repairs_verified_requires_evidence')),
    sa.CheckConstraint("verification_status IN ('unverified', 'verified', 'failed')", name=op.f('ck_repairs_verification_status_supported')),
    sa.ForeignKeyConstraint(['fault_id'], ['faults.id'], name=op.f('fk_repairs_fault_id_faults'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['performed_by_id'], ['users.id'], name=op.f('fk_repairs_performed_by_id_users'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['verified_by_id'], ['users.id'], name=op.f('fk_repairs_verified_by_id_users'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_repairs'))
    )
    _create_index('ix_repairs_fault_created_at', 'repairs', ['fault_id', 'created_at'], unique=False)
    _create_index(op.f('ix_repairs_performed_by_id'), 'repairs', ['performed_by_id'], unique=False)
    _create_index('ix_repairs_verification_status', 'repairs', ['verification_status'], unique=False)
    _create_index(op.f('ix_repairs_verified_by_id'), 'repairs', ['verified_by_id'], unique=False)
    _create_table('knowledge_base',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('repair_id', sa.Integer(), nullable=False),
    sa.Column('application', sa.String(length=120), nullable=True),
    sa.Column('problem_title', sa.String(length=240), nullable=False),
    sa.Column('symptoms', sa.Text(), nullable=False),
    sa.Column('solution', sa.Text(), nullable=False),
    sa.Column('keywords', sa.Text(), nullable=True),
    sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('is_demo', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint('length(trim(problem_title)) > 0', name=op.f('ck_knowledge_base_problem_title_not_empty')),
    sa.CheckConstraint('length(trim(solution)) > 0', name=op.f('ck_knowledge_base_solution_not_empty')),
    sa.CheckConstraint('length(trim(symptoms)) > 0', name=op.f('ck_knowledge_base_symptoms_not_empty')),
    sa.ForeignKeyConstraint(['repair_id'], ['repairs.id'], name=op.f('fk_knowledge_base_repair_id_repairs'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_knowledge_base')),
    sa.UniqueConstraint('repair_id', name=op.f('uq_knowledge_base_repair_id'))
    )
    _create_index('ix_knowledge_base_application_active', 'knowledge_base', ['application', 'is_active'], unique=False)

    install_integrity_rules(bind)


def downgrade():
    raise RuntimeError("Destructive downgrade is unsupported. Restore a verified backup instead.")
