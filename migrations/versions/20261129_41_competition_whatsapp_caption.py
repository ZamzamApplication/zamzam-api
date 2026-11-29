"""Editable caption for the daily WhatsApp standings image."""
from alembic import op
import sqlalchemy as sa

revision = "20261129_41"
down_revision = "20261129_40"
branch_labels = None
depends_on = None


def upgrade():
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("competitions")}
    if "whatsapp_caption" not in existing:
        op.add_column("competitions", sa.Column("whatsapp_caption", sa.Text(), nullable=True))


def downgrade():
    with op.batch_alter_table("competitions") as batch:
        batch.drop_column("whatsapp_caption")
