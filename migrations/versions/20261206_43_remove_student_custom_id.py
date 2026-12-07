"""Retire the custom student number and rehouse students marked as ``00``.

Students whose custom ``students.student_id`` was the placeholder ``00`` are
moved to a sheikh named ``اخر`` inside their own tahfiz and set to the
``غير مقيد`` status before the column is removed. The system ``students.id``
primary key is untouched and becomes the student's displayed identifier.
"""

import json

from alembic import op
import sqlalchemy as sa

revision = "20261206_43"
down_revision = "20261130_42"
branch_labels = None
depends_on = None

PLACEHOLDER_STUDENT_NUMBER = "00"
REHOUSE_SHEIKH_NAME = "اخر"
NOT_ENROLLED_STATUS = "غير مقيد"


def _strip_legacy_field(raw: str | None) -> str:
    try:
        values = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return raw or "[]"
    if not isinstance(values, list):
        return raw or "[]"
    return json.dumps([value for value in values if value != "student_id"])


def _ensure_rehousing_sheikh(bind, tahfiz_id: int) -> int:
    sheikh_id = bind.execute(
        sa.text(
            "SELECT id FROM sheikhs "
            "WHERE tahfiz_id = :tahfiz_id AND TRIM(name) = :name "
            "ORDER BY id LIMIT 1"
        ),
        {"tahfiz_id": tahfiz_id, "name": REHOUSE_SHEIKH_NAME},
    ).scalar()
    if sheikh_id is not None:
        return sheikh_id
    bind.execute(
        sa.text(
            "INSERT INTO sheikhs "
            "(name, phone, whatsapp_group_id, attendance_all_students_access, tahfiz_id) "
            "VALUES (:name, NULL, NULL, 0, :tahfiz_id)"
        ),
        {"tahfiz_id": tahfiz_id, "name": REHOUSE_SHEIKH_NAME},
    )
    return bind.execute(
        sa.text(
            "SELECT id FROM sheikhs "
            "WHERE tahfiz_id = :tahfiz_id AND TRIM(name) = :name "
            "ORDER BY id DESC LIMIT 1"
        ),
        {"tahfiz_id": tahfiz_id, "name": REHOUSE_SHEIKH_NAME},
    ).scalar()


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "students" not in tables:
        return
    student_columns = {column["name"] for column in inspector.get_columns("students")}
    if "student_id" not in student_columns:
        return

    # 1. Preserve the affected students by moving them to a dedicated sheikh
    #    and marking them as not enrolled before the column disappears.
    tahfiz_ids = [
        row[0] for row in bind.execute(
            sa.text(
                "SELECT DISTINCT tahfiz_id FROM students "
                "WHERE TRIM(student_id) = :placeholder"
            ),
            {"placeholder": PLACEHOLDER_STUDENT_NUMBER},
        ).fetchall()
        if row[0] is not None
    ]
    for tahfiz_id in tahfiz_ids:
        sheikh_id = _ensure_rehousing_sheikh(bind, tahfiz_id)
        bind.execute(
            sa.text(
                "UPDATE students SET sheikh_id = :sheikh_id, status = :status "
                "WHERE tahfiz_id = :tahfiz_id AND TRIM(student_id) = :placeholder"
            ),
            {
                "sheikh_id": sheikh_id,
                "status": NOT_ENROLLED_STATUS,
                "tahfiz_id": tahfiz_id,
                "placeholder": PLACEHOLDER_STUDENT_NUMBER,
            },
        )
    # Rows without a tenant cannot be assigned to a sheikh, but they still must
    # leave the enrolled state before the column is removed.
    bind.execute(
        sa.text(
            "UPDATE students SET status = :status "
            "WHERE tahfiz_id IS NULL AND TRIM(student_id) = :placeholder"
        ),
        {
            "status": NOT_ENROLLED_STATUS,
            "placeholder": PLACEHOLDER_STUDENT_NUMBER,
        },
    )

    # 2. Existing registration forms may still list the retired field. Strip it
    #    so saving or rendering an old form does not require it again.
    if "student_registration_forms" in tables:
        forms = bind.execute(
            sa.text(
                "SELECT id, student_fields, required_student_fields "
                "FROM student_registration_forms"
            )
        ).fetchall()
        for form_id, student_fields, required_fields in forms:
            bind.execute(
                sa.text(
                    "UPDATE student_registration_forms "
                    "SET student_fields = :student_fields, "
                    "required_student_fields = :required_fields "
                    "WHERE id = :form_id"
                ),
                {
                    "form_id": form_id,
                    "student_fields": _strip_legacy_field(student_fields),
                    "required_fields": _strip_legacy_field(required_fields),
                },
            )

    # 3. Finally remove the retired custom student number column.
    with op.batch_alter_table("students") as batch:
        batch.drop_column("student_id")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "students" not in set(inspector.get_table_names()):
        return
    student_columns = {column["name"] for column in inspector.get_columns("students")}
    if "student_id" in student_columns:
        return
    with op.batch_alter_table("students") as batch:
        batch.add_column(sa.Column("student_id", sa.String(length=50), nullable=True))
