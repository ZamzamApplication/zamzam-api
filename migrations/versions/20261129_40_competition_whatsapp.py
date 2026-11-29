"""Daily WhatsApp standings image per competition."""
from alembic import op
import sqlalchemy as sa

revision = "20261129_40"
down_revision = "20261129_39"
branch_labels = None
depends_on = None

COLUMNS = [
    sa.Column("whatsapp_group_id", sa.String(255), nullable=True),
    sa.Column("whatsapp_send_time", sa.String(5), nullable=True),
    sa.Column("whatsapp_timezone", sa.String(64), nullable=False, server_default="Africa/Cairo"),
    sa.Column("whatsapp_last_sent_on", sa.Date(), nullable=True),
    sa.Column("whatsapp_last_error", sa.Text(), nullable=True),
]


def upgrade():
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("competitions")}
    for column in COLUMNS:
        if column.name not in existing:
            op.add_column("competitions", column)


def downgrade():
    with op.batch_alter_table("competitions") as batch:
        for column in reversed(COLUMNS):
            batch.drop_column(column.name)
