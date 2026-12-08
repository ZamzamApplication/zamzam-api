"""Remember which standings image type each competition posts to WhatsApp daily."""
from alembic import op
import sqlalchemy as sa

revision = "20261207_44"
down_revision = "20261206_43"
branch_labels = None
depends_on = None


def upgrade():
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("competitions")}
    if "whatsapp_poster_view" not in existing:
        op.add_column("competitions", sa.Column("whatsapp_poster_view", sa.String(16), nullable=False, server_default="weekly"))


def downgrade():
    with op.batch_alter_table("competitions") as batch:
        batch.drop_column("whatsapp_poster_view")