"""Named per-tahfiz roles with fine-grained permissions.

Seeds the three built-in roles in every tahfiz and links every existing
membership and pending invitation to the built-in role matching its legacy
``role`` column, so nobody's access changes.
"""
import json
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa

revision = "20261130_42"
down_revision = "20261129_41"
branch_labels = None
depends_on = None

ALL_PERMISSIONS = sorted([
    "finance.view", "finance.manage",
    "competitions.view", "competitions.score", "competitions.manage",
    "halaqat.view", "halaqat.record", "halaqat.manage",
    "students.view", "students.manage", "registration.manage",
    "reports.view",
    "trips.view", "trips.manage",
    "staff.manage", "settings.manage", "audit.view", "data.export",
])
# Frozen copy of app.permissions.SYSTEM_ROLE_DEFAULTS at the time of this migration.
SYSTEM_ROLES = [
    ("admin", "مدير", ALL_PERMISSIONS),
    ("sheikh", "شيخ", ["competitions.score", "competitions.view", "halaqat.record", "halaqat.view", "reports.view"]),
    ("auditor", "مدقق مالي", ["finance.view"]),
]
LEGACY_TO_SYSTEM = {"admin": "admin", "super_admin": "admin", "sheikh": "sheikh", "auditor": "auditor"}


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "tahfiz_roles" not in tables:
        op.create_table(
            "tahfiz_roles",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("tahfiz_id", sa.Integer(), sa.ForeignKey("tahfiz.id"), nullable=False),
            sa.Column("name", sa.String(60), nullable=False),
            sa.Column("permissions", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("system_key", sa.String(20), nullable=True),
            sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("tahfiz_id", "name", name="uq_tahfiz_role_name"),
            sa.UniqueConstraint("tahfiz_id", "system_key", name="uq_tahfiz_role_system_key"),
        )
        op.create_index("ix_tahfiz_roles_tahfiz_id", "tahfiz_roles", ["tahfiz_id"])
    if "membership_roles" not in tables:
        op.create_table(
            "membership_roles",
            sa.Column(
                "membership_id", sa.Integer(),
                sa.ForeignKey("user_tahfiz_memberships.id", ondelete="CASCADE"), primary_key=True,
            ),
            sa.Column(
                "tahfiz_role_id", sa.Integer(),
                sa.ForeignKey("tahfiz_roles.id", ondelete="CASCADE"), primary_key=True,
            ),
        )
        op.create_index("ix_membership_roles_tahfiz_role_id", "membership_roles", ["tahfiz_role_id"])
    if "invitation_roles" not in tables:
        op.create_table(
            "invitation_roles",
            sa.Column(
                "invitation_id", sa.Integer(),
                sa.ForeignKey("tahfiz_invitations.id", ondelete="CASCADE"), primary_key=True,
            ),
            sa.Column(
                "tahfiz_role_id", sa.Integer(),
                sa.ForeignKey("tahfiz_roles.id", ondelete="CASCADE"), primary_key=True,
            ),
        )
        op.create_index("ix_invitation_roles_tahfiz_role_id", "invitation_roles", ["tahfiz_role_id"])

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    tahfiz_ids = [row[0] for row in bind.execute(sa.text("SELECT id FROM tahfiz")).fetchall()]
    for tahfiz_id in tahfiz_ids:
        existing_keys = {
            row[0] for row in bind.execute(
                sa.text("SELECT system_key FROM tahfiz_roles WHERE tahfiz_id = :t AND system_key IS NOT NULL"),
                {"t": tahfiz_id},
            ).fetchall()
        }
        for key, name, permissions in SYSTEM_ROLES:
            if key in existing_keys:
                continue
            bind.execute(
                sa.text(
                    "INSERT INTO tahfiz_roles (tahfiz_id, name, permissions, system_key, created_at, updated_at) "
                    "VALUES (:t, :n, :p, :k, :now, :now)"
                ),
                {"t": tahfiz_id, "n": name, "p": json.dumps(permissions), "k": key, "now": now},
            )

    role_ids = {
        (tahfiz_id, key): role_id
        for role_id, tahfiz_id, key in bind.execute(
            sa.text("SELECT id, tahfiz_id, system_key FROM tahfiz_roles WHERE system_key IS NOT NULL")
        ).fetchall()
    }

    memberships = bind.execute(sa.text(
        "SELECT m.id, m.tahfiz_id, m.role FROM user_tahfiz_memberships m "
        "WHERE NOT EXISTS (SELECT 1 FROM membership_roles r WHERE r.membership_id = m.id)"
    )).fetchall()
    for membership_id, tahfiz_id, role in memberships:
        role_id = role_ids.get((tahfiz_id, LEGACY_TO_SYSTEM.get(str(role))))
        if role_id is not None:
            bind.execute(
                sa.text("INSERT INTO membership_roles (membership_id, tahfiz_role_id) VALUES (:m, :r)"),
                {"m": membership_id, "r": role_id},
            )

    invitations = bind.execute(sa.text(
        "SELECT i.id, i.tahfiz_id, i.role FROM tahfiz_invitations i "
        "WHERE NOT EXISTS (SELECT 1 FROM invitation_roles r WHERE r.invitation_id = i.id)"
    )).fetchall()
    for invitation_id, tahfiz_id, role in invitations:
        role_id = role_ids.get((tahfiz_id, LEGACY_TO_SYSTEM.get(str(role))))
        if role_id is not None:
            bind.execute(
                sa.text("INSERT INTO invitation_roles (invitation_id, tahfiz_role_id) VALUES (:i, :r)"),
                {"i": invitation_id, "r": role_id},
            )


def downgrade():
    op.drop_index("ix_invitation_roles_tahfiz_role_id", table_name="invitation_roles")
    op.drop_table("invitation_roles")
    op.drop_index("ix_membership_roles_tahfiz_role_id", table_name="membership_roles")
    op.drop_table("membership_roles")
    op.drop_index("ix_tahfiz_roles_tahfiz_id", table_name="tahfiz_roles")
    op.drop_table("tahfiz_roles")
