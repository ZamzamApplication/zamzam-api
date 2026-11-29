"""Idempotent student creation for offline mobile clients."""
from alembic import op
import sqlalchemy as sa

revision = "20261129_39"
down_revision = "20261126_38"
branch_labels = None
depends_on = None


def upgrade():
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("students")}
    if "client_request_id" not in existing:
        with op.batch_alter_table("students") as batch:
            batch.add_column(sa.Column("client_request_id", sa.String(64), nullable=True))
            batch.create_unique_constraint("uq_students_tenant_client_request", ["tahfiz_id", "client_request_id"])


def downgrade():
    with op.batch_alter_table("students") as batch:
        batch.drop_constraint("uq_students_tenant_client_request", type_="unique")
        batch.drop_column("client_request_id")
