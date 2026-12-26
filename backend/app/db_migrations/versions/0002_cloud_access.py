"""Add cloud access metadata without modifying existing local records."""
from alembic import op
import sqlalchemy as sa

revision = "0002_cloud_access"
down_revision = "0001_database_foundation"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "cloud_staff_identities",
        sa.Column("staff_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["staff_id"], ["staff_accounts.id"], ondelete="RESTRICT", name="fk_cloud_staff_identities_staff_id_staff_accounts"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT", name="fk_cloud_staff_identities_user_id_users"),
        sa.PrimaryKeyConstraint("staff_id", name="pk_cloud_staff_identities"),
        sa.UniqueConstraint("user_id", name="uq_cloud_staff_identities_user_id"),
    )
    op.create_table(
        "cloud_student_grants",
        sa.Column("lab_id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["lab_id"], ["labs.id"], ondelete="CASCADE", name="fk_cloud_student_grants_lab_id_labs"),
        sa.PrimaryKeyConstraint("lab_id", name="pk_cloud_student_grants"),
        sa.UniqueConstraint("token_hash", name="uq_cloud_student_grants_token_hash"),
    )
    op.create_table(
        "cloud_rate_buckets",
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("window_start", sa.Integer(), nullable=False),
        sa.Column("hits", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("key", "window_start", name="pk_cloud_rate_buckets"),
        sa.CheckConstraint("hits > 0", name="ck_cloud_rate_buckets_positive_hits"),
    )
    op.create_index("ix_cloud_rate_buckets_window", "cloud_rate_buckets", ["window_start"])


def downgrade():
    raise RuntimeError("Restore a verified backup instead of destructive downgrade.")
