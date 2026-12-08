import enum
import json
from datetime import date, datetime

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Enum, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.time import utcnow


class PersonalPlan(Base):
    """Personal builder output, owned by a user rather than a Tahfiz."""

    __tablename__ = "personal_plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    configuration: Mapped[str] = mapped_column(Text)
    study_dates: Mapped[str] = mapped_column(Text, default="[]")
    completed_dates: Mapped[str] = mapped_column(Text, default="[]")
    assignment_ids: Mapped[str] = mapped_column(Text, default="{}")
    completed_items: Mapped[str] = mapped_column(Text, default="{}")
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    share_mode: Mapped[str] = mapped_column(String(16), default="private")
    share_token: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class StudentStatus(str, enum.Enum):
    enrolled = "مقيد"
    excluded = "مستبعد"
    discontinued = "منقطع"
    guest = "ضيف"
    not_enrolled = "غير مقيد"


ACTIVE_STUDENT_STATUSES = (StudentStatus.enrolled, StudentStatus.guest)

# Enrolled roster plus غير مقيد for session attendance (not reports/subscriptions).
SESSION_ATTENDANCE_ROSTER_STATUSES = (
    StudentStatus.enrolled,
    StudentStatus.guest,
    StudentStatus.not_enrolled,
)


class AttendanceStatus(str, enum.Enum):
    present = "حاضر"  # noqa: F821
    absent = "غياب"  # noqa: F821
    excused = "غياب بعذر"  # noqa: F821
    not_applicable = "لا ينطبق"  # noqa: F821


DEFAULT_ATTENDANCE_STATUSES = [status.value for status in AttendanceStatus]
DEFAULT_PRESENT_STATUS = AttendanceStatus.present.value
DEFAULT_ABSENT_STATUS = AttendanceStatus.absent.value
DEFAULT_EXCUSED_ABSENCE_STREAK_LIMIT = 3
DEFAULT_EXCUSED_ABSENCE_RESET_STATUSES = [AttendanceStatus.present.value]
DEFAULT_ATTENDANCE_STREAK_STATUS = AttendanceStatus.excused.value
DEFAULT_PROGRESS_CATEGORIES = ["new_memorization", "recent_revision"]
DEFAULT_PROGRESS_QUALITY_OPTIONS = [
    {"value": 5, "label": "ممتاز"},
    {"value": 4, "label": "جيد جداً"},
    {"value": 3, "label": "جيد"},
    {"value": 2, "label": "مقبول"},
    {"value": 1, "label": "يحتاج متابعة"},
]
ATTENDANCE_STATUS_COLOR_KEYS = ("green", "slate", "amber", "sky", "violet", "rose")
DEFAULT_ATTENDANCE_STATUS_COLORS = {
    AttendanceStatus.present.value: "green",
    AttendanceStatus.absent.value: "slate",
    AttendanceStatus.excused.value: "amber",
    AttendanceStatus.not_applicable.value: "sky",
}
DEFAULT_EXPENSE_CATEGORIES = [
    {"id": "rent", "label": "إيجار", "enabled": True},
    {"id": "salaries", "label": "رواتب", "enabled": True},
    {"id": "utilities", "label": "مرافق", "enabled": True},
    {"id": "maintenance", "label": "صيانة", "enabled": True},
    {"id": "supplies", "label": "مستلزمات", "enabled": True},
    {"id": "transportation", "label": "انتقالات", "enabled": True},
    {"id": "other", "label": "أخرى", "enabled": True},
]
DEFAULT_EXCEL_EXPORT_TEMPLATES = {
    "attendance": {
        "header_font_family": "Arial",
        "header_font_size": 12,
        "header_bold": True,
        "header_background_color": "#FFFFFF",
        "header_font_color": "#000000",
        "cell_font_family": "Arial",
        "cell_font_size": 11,
        "cell_bold": False,
        "cell_font_color": "#000000",
        "date_font_family": "Arial",
        "date_font_size": 12,
        "date_bold": True,
        "date_font_color": "#000000",
        "attendance_date_format": "weekday_day_month_year",
        "columns": [
            {"id": "serial", "label": "م", "enabled": False, "custom": False, "width": 6, "header_font_size": 12},
            {"id": "student", "label": "الطالب", "enabled": True, "custom": False, "width": 24, "header_font_size": 12},
            {"id": "sheikh", "label": "الشيخ", "enabled": True, "custom": False, "width": 20, "header_font_size": 12},
            {"id": "subscription_amount", "label": "مبلغ الاشتراك", "enabled": True, "custom": False, "width": 16, "header_font_size": 12},
            {
                "id": "memorization", "label": "الحفظ", "enabled": True, "custom": False,
                "width": 18, "header_font_size": 12,
                "subcolumns": [
                    {"id": "from", "label": "من", "width": 18},
                    {"id": "to", "label": "إلى", "width": 18},
                ],
            },
            {
                "id": "revision", "label": "المراجعة", "enabled": True, "custom": False,
                "width": 18, "header_font_size": 12,
                "subcolumns": [
                    {"id": "from", "label": "من", "width": 18},
                    {"id": "to", "label": "إلى", "width": 18},
                ],
            },
            {"id": "attendance", "label": "الحضور", "enabled": True, "custom": False, "width": 18, "header_font_size": 12},
        ],
    },
    "statistics": {
        "header_font_family": "Arial",
        "header_font_size": 12,
        "header_bold": True,
        "header_background_color": "#FFFFFF",
        "header_font_color": "#000000",
        "cell_font_family": "Arial",
        "cell_font_size": 11,
        "cell_bold": False,
        "cell_font_color": "#000000",
        "date_font_family": "Arial",
        "date_font_size": 12,
        "date_bold": True,
        "date_font_color": "#000000",
        "attendance_date_format": "weekday_day_month_year",
        "columns": [
            {"id": "serial", "label": "م", "enabled": False, "custom": False, "width": 6, "header_font_size": 12},
            {"id": "student", "label": "الطالب", "enabled": True, "custom": False, "width": 24, "header_font_size": 12},
            {"id": "sheikh", "label": "الشيخ", "enabled": True, "custom": False, "width": 20, "header_font_size": 12},
            {"id": "sessions", "label": "إجمالي الحلقات", "enabled": True, "custom": False, "width": 16, "header_font_size": 12},
            {"id": "statuses", "label": "حالات الحضور", "enabled": True, "custom": False, "width": 14, "header_font_size": 12},
            {"id": "rate", "label": "نسبة الحضور", "enabled": True, "custom": False, "width": 16, "header_font_size": 12},
        ],
    },
    "progress": {
        "header_font_family": "Arial",
        "header_font_size": 12,
        "header_bold": True,
        "header_background_color": "#FFFFFF",
        "header_font_color": "#000000",
        "cell_font_family": "Arial",
        "cell_font_size": 11,
        "cell_bold": False,
        "cell_font_color": "#000000",
        "date_font_family": "Arial",
        "date_font_size": 12,
        "date_bold": True,
        "date_font_color": "#000000",
        "attendance_date_format": "weekday_day_month_year",
        "columns": [
            {"id": "serial", "label": "م", "enabled": False, "custom": False, "width": 6, "header_font_size": 12},
            {"id": "student", "label": "الطالب", "enabled": True, "custom": False, "width": 24, "header_font_size": 12},
            {"id": "entries", "label": "عدد سجلات المتابعة", "enabled": True, "custom": False, "width": 20, "header_font_size": 12},
            {"id": "quality", "label": "متوسط التقييم", "enabled": True, "custom": False, "width": 18, "header_font_size": 12},
            {"id": "mistakes", "label": "إجمالي الأخطاء", "enabled": True, "custom": False, "width": 18, "header_font_size": 12},
            {"id": "latestRange", "label": "آخر مقدار", "enabled": True, "custom": False, "width": 28, "header_font_size": 12},
        ],
    },
}


def attendance_status_options(tahfiz: "Tahfiz") -> list[str]:
    try:
        values = json.loads(tahfiz.attendance_statuses)
    except (TypeError, ValueError):
        return DEFAULT_ATTENDANCE_STATUSES.copy()
    if not isinstance(values, list):
        return DEFAULT_ATTENDANCE_STATUSES.copy()
    normalized = [value.strip() for value in values if isinstance(value, str) and value.strip()]
    return normalized or DEFAULT_ATTENDANCE_STATUSES.copy()


def progress_category_options(tahfiz: "Tahfiz") -> list[str]:
    try:
        values = json.loads(tahfiz.progress_categories)
    except (AttributeError, TypeError, ValueError):
        return DEFAULT_PROGRESS_CATEGORIES.copy()
    if not isinstance(values, list):
        return DEFAULT_PROGRESS_CATEGORIES.copy()
    normalized = list(dict.fromkeys(
        value for value in values
        if isinstance(value, str) and value.strip() == value and value and value.isprintable()
        and len(value) <= 50 and value not in {"test", "الحفظ", "المراجعة", "المراجعة البعيدة"}
    ))
    if "new_memorization" not in normalized:
        normalized.insert(0, "new_memorization")
    return normalized[:20]


def progress_quality_options(tahfiz: "Tahfiz") -> list[dict]:
    try:
        values = json.loads(tahfiz.progress_quality_options)
    except (AttributeError, TypeError, ValueError):
        return [option.copy() for option in DEFAULT_PROGRESS_QUALITY_OPTIONS]
    if not isinstance(values, list):
        return [option.copy() for option in DEFAULT_PROGRESS_QUALITY_OPTIONS]
    normalized = [
        {"value": item.get("value"), "label": item.get("label", "").strip()}
        for item in values
        if isinstance(item, dict) and isinstance(item.get("label"), str)
    ]
    if len(normalized) != 5 or {item["value"] for item in normalized} != {1, 2, 3, 4, 5} or any(not item["label"] for item in normalized):
        return [option.copy() for option in DEFAULT_PROGRESS_QUALITY_OPTIONS]
    return normalized


def excel_export_template_options(tahfiz: "Tahfiz") -> dict:
    try:
        values = json.loads(tahfiz.excel_export_templates)
    except (AttributeError, TypeError, ValueError):
        values = {}
    if not isinstance(values, dict):
        values = {}
    templates: dict[str, dict] = {}
    for key, default in DEFAULT_EXCEL_EXPORT_TEMPLATES.items():
        configured = values.get(key)
        if not isinstance(configured, dict) or not isinstance(configured.get("columns"), list):
            templates[key] = json.loads(json.dumps(default))
            continue
        template = json.loads(json.dumps(configured))
        for setting, setting_default in default.items():
            if setting != "columns" and setting not in template:
                template[setting] = setting_default
        if key == "attendance":
            semantic_labels = {"الحفظ": "memorization", "المراجعة": "revision"}
            for column in template["columns"]:
                normalized_label = str(column.get("label", "")).strip()
                semantic_id = semantic_labels.get(normalized_label)
                subcolumns = column.get("subcolumns")
                if not semantic_id or not column.get("custom") or not isinstance(subcolumns, list) or len(subcolumns) != 2:
                    continue
                normalized_subcolumn_labels = [str(item.get("label", "")).strip().replace("الي", "إلى") for item in subcolumns]
                if normalized_subcolumn_labels != ["من", "إلى"]:
                    continue
                column["id"] = semantic_id
                column["custom"] = False
                column["subcolumns"] = [
                    {**subcolumns[0], "id": "from", "label": "من"},
                    {**subcolumns[1], "id": "to", "label": "إلى"},
                ]
        fallback_header_size = int(template.get("header_font_size") or default["header_font_size"])
        for column in template["columns"]:
            if isinstance(column, dict):
                column.pop("header_font_family", None)
                if not isinstance(column.get("header_font_size"), int):
                    column["header_font_size"] = fallback_header_size
        configured_ids = {
            column.get("id")
            for column in template["columns"]
            if isinstance(column, dict)
        }
        missing_columns = [
            json.loads(json.dumps(column))
            for column in default["columns"]
            if column["id"] not in configured_ids
        ]
        template["columns"] = missing_columns + template["columns"]
        templates[key] = template
    return templates


def expense_category_options(tahfiz: "Tahfiz") -> list[dict]:
    try:
        values = json.loads(tahfiz.expense_categories)
    except (AttributeError, TypeError, ValueError):
        values = []
    if not isinstance(values, list):
        values = []
    normalized = [
        {"id": value["id"].strip(), "label": value["label"].strip(), "enabled": value.get("enabled", True) is not False}
        for value in values
        if isinstance(value, dict)
        and isinstance(value.get("id"), str)
        and value["id"].strip()
        and isinstance(value.get("label"), str)
        and value["label"].strip()
    ]
    return normalized or json.loads(json.dumps(DEFAULT_EXPENSE_CATEGORIES, ensure_ascii=False))


def excused_absence_reset_status_options(tahfiz: "Tahfiz") -> list[str]:
    try:
        values = json.loads(tahfiz.excused_absence_reset_statuses)
    except (TypeError, ValueError):
        return DEFAULT_EXCUSED_ABSENCE_RESET_STATUSES.copy()
    if not isinstance(values, list):
        return DEFAULT_EXCUSED_ABSENCE_RESET_STATUSES.copy()
    normalized = [
        value.strip()
        for value in values
        if isinstance(value, str)
        and value.strip()
        and value.strip() != attendance_streak_status_option(tahfiz)
    ]
    return list(dict.fromkeys(normalized))


def attendance_streak_status_option(tahfiz: "Tahfiz") -> str:
    statuses = attendance_status_options(tahfiz)
    configured = (tahfiz.attendance_streak_status or "").strip()
    if configured in statuses:
        return configured
    if DEFAULT_ATTENDANCE_STREAK_STATUS in statuses:
        return DEFAULT_ATTENDANCE_STREAK_STATUS
    return statuses[0]


def present_status_option(tahfiz: "Tahfiz") -> str:
    statuses = attendance_status_options(tahfiz)
    configured = (getattr(tahfiz, "present_status", None) or "").strip()
    if configured in statuses:
        return configured
    if DEFAULT_PRESENT_STATUS in statuses:
        return DEFAULT_PRESENT_STATUS
    colors = attendance_status_color_options(tahfiz)
    green_status = next((status for status in statuses if colors.get(status) == "green"), None)
    if green_status:
        return green_status
    return statuses[0]


def absent_status_option(tahfiz: "Tahfiz") -> str:
    statuses = attendance_status_options(tahfiz)
    configured = (getattr(tahfiz, "absent_status", None) or "").strip()
    if configured in statuses:
        return configured
    if DEFAULT_ABSENT_STATUS in statuses:
        return DEFAULT_ABSENT_STATUS
    colors = attendance_status_color_options(tahfiz)
    slate_status = next((status for status in statuses if colors.get(status) == "slate"), None)
    if slate_status:
        return slate_status
    present_status = present_status_option(tahfiz)
    return next((status for status in statuses if status != present_status), statuses[0])


def attendance_status_color_options(tahfiz: "Tahfiz") -> dict[str, str]:
    statuses = attendance_status_options(tahfiz)
    try:
        values = json.loads(tahfiz.attendance_status_colors)
    except (TypeError, ValueError):
        values = {}
    if not isinstance(values, dict):
        values = {}
    return {
        status: (
            values.get(status)
            if values.get(status) in ATTENDANCE_STATUS_COLOR_KEYS
            else DEFAULT_ATTENDANCE_STATUS_COLORS.get(status, "violet")
        )
        for status in statuses
    }


class UserRole(str, enum.Enum):
    super_admin = "super_admin"
    admin = "admin"
    sheikh = "sheikh"
    auditor = "auditor"


class FeedbackStatus(str, enum.Enum):
    open = "open"
    in_review = "in_review"
    resolved = "resolved"
    not_an_issue = "not_an_issue"


class FeedbackCategory(str, enum.Enum):
    bug = "bug"
    suggestion = "suggestion"
    other = "other"


class TahfizStatus(str, enum.Enum):
    pending = "pending"
    active = "active"
    rejected = "rejected"
    suspended = "suspended"


class ProgressCategory(str, enum.Enum):
    new_memorization = "new_memorization"
    recent_revision = "recent_revision"
    old_revision = "old_revision"
    test = "test"


class QuranRangeType(str, enum.Enum):
    surah_ayah = "surah_ayah"
    page = "page"


class WardIncrementUnit(str, enum.Enum):
    ayahs = "ayahs"
    lines = "lines"
    pages = "pages"
    juz = "juz"
    hizb = "hizb"
    quarter = "quarter"
    half_page = "half_page"


class StudentGoalStatus(str, enum.Enum):
    active = "active"
    completed = "completed"
    cancelled = "cancelled"


class ParentType(str, enum.Enum):
    father = "أب"
    mother = "أم"
    brother = "أخ"
    sister = "أخت"
    grandfather = "جد"
    grandmother = "جدة"
    guardian = "أرضي"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(Enum(UserRole), default=UserRole.admin, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sheikh_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("sheikhs.id"), nullable=True)
    tahfiz_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=True, index=True)
    default_tahfiz_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=True)
    auth_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    tahfiz: Mapped["Tahfiz | None"] = relationship("Tahfiz", foreign_keys=[tahfiz_id], back_populates="users")
    memberships: Mapped[list["UserTahfizMembership"]] = relationship(
        "UserTahfizMembership",
        foreign_keys="UserTahfizMembership.user_id",
        back_populates="user",
        cascade="all, delete-orphan",
    )


class Tahfiz(Base):
    __tablename__ = "tahfiz"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contact_phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status: Mapped[TahfizStatus] = mapped_column(Enum(TahfizStatus), default=TahfizStatus.pending, nullable=False, index=True)
    max_warnings: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    week_start_day: Mapped[int] = mapped_column(Integer, default=6, nullable=False)
    month_start_day: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    attendance_statuses: Mapped[str] = mapped_column(
        Text,
        default=lambda: json.dumps(DEFAULT_ATTENDANCE_STATUSES, ensure_ascii=False),
        nullable=False,
    )
    excused_absence_streak_limit: Mapped[int] = mapped_column(
        Integer,
        default=DEFAULT_EXCUSED_ABSENCE_STREAK_LIMIT,
        nullable=False,
    )
    excused_absence_reset_statuses: Mapped[str] = mapped_column(
        Text,
        default=lambda: json.dumps(DEFAULT_EXCUSED_ABSENCE_RESET_STATUSES, ensure_ascii=False),
        nullable=False,
    )
    attendance_status_colors: Mapped[str] = mapped_column(
        Text,
        default=lambda: json.dumps(DEFAULT_ATTENDANCE_STATUS_COLORS, ensure_ascii=False),
        nullable=False,
    )
    excel_export_templates: Mapped[str] = mapped_column(
        Text,
        default=lambda: json.dumps(DEFAULT_EXCEL_EXPORT_TEMPLATES, ensure_ascii=False),
        nullable=False,
    )
    attendance_streak_alert_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    attendance_sheikh_selection_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    restrict_sheikh_student_access: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    attendance_streak_status: Mapped[str] = mapped_column(
        String(50),
        default=DEFAULT_ATTENDANCE_STREAK_STATUS,
        nullable=False,
    )
    present_status: Mapped[str] = mapped_column(
        String(50),
        default=DEFAULT_PRESENT_STATUS,
        nullable=False,
    )
    absent_status: Mapped[str] = mapped_column(
        String(50),
        default=DEFAULT_ABSENT_STATUS,
        nullable=False,
    )
    multiple_sessions_per_day_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    session_name_options: Mapped[str] = mapped_column(
        Text,
        default=lambda: json.dumps(["الصباحية", "المسائية"], ensure_ascii=False),
        nullable=False,
    )
    sheikh_custom_fields_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    owner_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    approved_by_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    whatsend_api_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    whatsend_groups_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    whatsend_api_key_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    whatsend_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    progress_tracking_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    progress_categories: Mapped[str] = mapped_column(
        Text,
        default=lambda: json.dumps(DEFAULT_PROGRESS_CATEGORIES),
        nullable=False,
    )
    progress_quality_options: Mapped[str] = mapped_column(
        Text,
        default=lambda: json.dumps(DEFAULT_PROGRESS_QUALITY_OPTIONS, ensure_ascii=False),
        nullable=False,
    )
    subscriptions_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    subscription_default_fee_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    subscription_currency: Mapped[str] = mapped_column(String(3), default="EGP", nullable=False)
    expense_categories: Mapped[str] = mapped_column(
        Text,
        default=lambda: json.dumps(DEFAULT_EXPENSE_CATEGORIES, ensure_ascii=False),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    sheikhs: Mapped[list["Sheikh"]] = relationship("Sheikh", back_populates="tahfiz", cascade="all, delete-orphan")
    users: Mapped[list["User"]] = relationship("User", foreign_keys=[User.tahfiz_id], back_populates="tahfiz")
    memberships: Mapped[list["UserTahfizMembership"]] = relationship(
        "UserTahfizMembership",
        back_populates="tahfiz",
        cascade="all, delete-orphan",
    )
    student_categories: Mapped[list["StudentCategory"]] = relationship(
        "StudentCategory",
        back_populates="tahfiz",
        cascade="all, delete-orphan",
    )


class Sheikh(Base):
    __tablename__ = "sheikhs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    whatsapp_group_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attendance_all_students_access: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)

    tahfiz: Mapped[Tahfiz] = relationship("Tahfiz", back_populates="sheikhs")
    students: Mapped[list["Student"]] = relationship(
        "Student",
        back_populates="sheikh",
        foreign_keys="[Student.sheikh_id]",
        order_by="Student.name",
    )
    user: Mapped[User | None] = relationship("User", uselist=False, backref="sheikh")


class UserTahfizMembership(Base):
    __tablename__ = "user_tahfiz_memberships"
    __table_args__ = (
        UniqueConstraint("user_id", "tahfiz_id", name="uq_user_tahfiz_membership"),
        Index("ix_user_tahfiz_memberships_tahfiz_role", "tahfiz_id", "role", "is_active"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    role: Mapped[UserRole] = mapped_column(Enum(UserRole), nullable=False)
    sheikh_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("sheikhs.id"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    user: Mapped[User] = relationship("User", foreign_keys=[user_id], back_populates="memberships")
    tahfiz: Mapped[Tahfiz] = relationship("Tahfiz", back_populates="memberships")
    sheikh: Mapped[Sheikh | None] = relationship("Sheikh")


class TahfizRole(Base):
    """A named, per-tahfiz bundle of permissions (see app.permissions)."""

    __tablename__ = "tahfiz_roles"
    __table_args__ = (
        UniqueConstraint("tahfiz_id", "name", name="uq_tahfiz_role_name"),
        UniqueConstraint("tahfiz_id", "system_key", name="uq_tahfiz_role_system_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    permissions: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    system_key: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_by_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    @property
    def permission_list(self) -> list[str]:
        try:
            value = json.loads(self.permissions or "[]")
        except (TypeError, ValueError):
            return []
        return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


class MembershipRole(Base):
    __tablename__ = "membership_roles"

    membership_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("user_tahfiz_memberships.id", ondelete="CASCADE"), primary_key=True
    )
    tahfiz_role_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tahfiz_roles.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class InvitationRole(Base):
    __tablename__ = "invitation_roles"

    invitation_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tahfiz_invitations.id", ondelete="CASCADE"), primary_key=True
    )
    tahfiz_role_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tahfiz_roles.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class TahfizInvitation(Base):
    __tablename__ = "tahfiz_invitations"
    __table_args__ = (
        Index("ix_tahfiz_invitations_tahfiz_status", "tahfiz_id", "used_at", "revoked_at", "expires_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    role: Mapped[UserRole] = mapped_column(Enum(UserRole), nullable=False)
    sheikh_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("sheikhs.id"), nullable=True)
    created_by_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    used_by_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    tahfiz: Mapped[Tahfiz] = relationship("Tahfiz")
    sheikh: Mapped[Sheikh | None] = relationship("Sheikh")


class ExcusedWeekday(Base):
    __tablename__ = "excused_weekdays"
    __table_args__ = (
        UniqueConstraint("student_id", "weekday", name="uq_excused_weekday_student_day"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[int] = mapped_column(Integer, ForeignKey("students.id"), nullable=False)
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    student: Mapped["Student"] = relationship("Student", back_populates="excused_weekdays")


class Student(Base):
    __tablename__ = "students"
    __table_args__ = (
        Index("ix_students_tahfiz_sheikh_status_order", "tahfiz_id", "sheikh_id", "status", "sort_order"),
        UniqueConstraint("tahfiz_id", "client_request_id", name="uq_students_tenant_client_request"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    birthday: Mapped[date | None] = mapped_column(Date, nullable=True)
    profile_pic: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[StudentStatus] = mapped_column(Enum(StudentStatus, values_callable=lambda x: [e.value for e in x]), default=StudentStatus.enrolled, nullable=False)
    registration_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    sheikh_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("sheikhs.id"), nullable=True)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    subscription_fee_override_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quran_progress_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Set by offline clients so a retried create returns the same student.
    client_request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    sheikh: Mapped[Sheikh | None] = relationship("Sheikh", back_populates="students")
    attendance_records: Mapped[list["Attendance"]] = relationship("Attendance", back_populates="student", cascade="all, delete-orphan")
    parent_phones: Mapped[list["ParentPhone"]] = relationship("ParentPhone", back_populates="student", cascade="all, delete-orphan")
    warnings: Mapped[list["StudentWarning"]] = relationship("StudentWarning", back_populates="student", cascade="all, delete-orphan", order_by="StudentWarning.created_at.desc()")
    excused_weekdays: Mapped[list["ExcusedWeekday"]] = relationship("ExcusedWeekday", back_populates="student", cascade="all, delete-orphan")
    excused_periods: Mapped[list["StudentExcusedPeriod"]] = relationship("StudentExcusedPeriod", back_populates="student", cascade="all, delete-orphan")
    quran_plans: Mapped[list["StudentQuranPlan"]] = relationship("StudentQuranPlan", back_populates="student", cascade="all, delete-orphan")
    category_memberships: Mapped[list["StudentCategoryMembership"]] = relationship(
        "StudentCategoryMembership",
        back_populates="student",
        cascade="all, delete-orphan",
    )


class StudentCustomField(Base):
    __tablename__ = "student_custom_fields"
    __table_args__ = (
        UniqueConstraint("tahfiz_id", "name", name="uq_student_custom_field_tenant_name"),
        Index("ix_student_custom_fields_tenant_order", "tahfiz_id", "is_active", "sort_order"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    field_type: Mapped[str] = mapped_column(String(20), nullable=False)
    options: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    is_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class StudentCustomFieldValue(Base):
    __tablename__ = "student_custom_field_values"
    __table_args__ = (
        UniqueConstraint("tahfiz_id", "student_id", "field_id", name="uq_student_custom_field_value"),
        Index("ix_student_custom_field_values_tenant_student", "tahfiz_id", "student_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    student_id: Mapped[int] = mapped_column(Integer, ForeignKey("students.id", ondelete="CASCADE"), nullable=False)
    field_id: Mapped[int] = mapped_column(Integer, ForeignKey("student_custom_fields.id", ondelete="CASCADE"), nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class StudentCategory(Base):
    __tablename__ = "student_categories"
    __table_args__ = (
        UniqueConstraint("tahfiz_id", "name", name="uq_student_category_tenant_name"),
        Index("ix_student_categories_tenant_name", "tahfiz_id", "name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    tahfiz: Mapped[Tahfiz] = relationship("Tahfiz", back_populates="student_categories")
    memberships: Mapped[list["StudentCategoryMembership"]] = relationship(
        "StudentCategoryMembership",
        back_populates="category",
        cascade="all, delete-orphan",
    )


class StudentCategoryMembership(Base):
    __tablename__ = "student_category_memberships"
    __table_args__ = (
        UniqueConstraint("tahfiz_id", "category_id", "student_id", name="uq_student_category_membership"),
        Index("ix_student_category_memberships_tenant_student", "tahfiz_id", "student_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    category_id: Mapped[int] = mapped_column(Integer, ForeignKey("student_categories.id", ondelete="CASCADE"), nullable=False)
    student_id: Mapped[int] = mapped_column(Integer, ForeignKey("students.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    category: Mapped[StudentCategory] = relationship("StudentCategory", back_populates="memberships")
    student: Mapped[Student] = relationship("Student", back_populates="category_memberships")


class StudentSubscription(Base):
    __tablename__ = "student_subscriptions"
    __table_args__ = (
        UniqueConstraint(
            "tahfiz_id",
            "student_snapshot_id",
            "period_start",
            name="uq_student_subscriptions_tenant_student_period",
        ),
        Index(
            "ix_student_subscriptions_tenant_period_paid",
            "tahfiz_id",
            "period_start",
            "is_paid",
        ),
        Index(
            "ix_student_subscriptions_tenant_student",
            "tahfiz_id",
            "student_id",
        ),
        CheckConstraint("amount_due_minor >= 0", name="ck_student_subscriptions_amount_nonnegative"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    student_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("students.id", ondelete="SET NULL"),
        nullable=True,
    )
    student_snapshot_id: Mapped[int] = mapped_column(Integer, nullable=False)
    student_name: Mapped[str] = mapped_column(String(100), nullable=False)
    # Legacy snapshot of the retired custom student number; kept only to preserve
    # historical rows. It is never written or exposed by the application anymore.
    student_custom_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    student_phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    sheikh_id_snapshot: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sheikh_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    amount_due_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    is_paid: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    payment_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    paid_by_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    payment_method: Mapped[str | None] = mapped_column(String(30), nullable=True)
    payment_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    receipt_number: Mapped[str | None] = mapped_column(String(80), nullable=True, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class Expense(Base):
    __tablename__ = "expenses"
    __table_args__ = (
        Index("ix_expenses_tenant_date_deleted", "tahfiz_id", "expense_date", "deleted_at"),
        Index("ix_expenses_tenant_method_date", "tahfiz_id", "payment_method", "expense_date"),
        CheckConstraint("amount_minor > 0", name="ck_expenses_amount_positive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    category_id: Mapped[str] = mapped_column(String(80), nullable=False)
    category_label_snapshot: Mapped[str] = mapped_column(String(100), nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    expense_date: Mapped[date] = mapped_column(Date, nullable=False)
    payment_method: Mapped[str] = mapped_column(String(30), nullable=False)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    updated_by_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    deleted_by_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class StudentExcusedPeriod(Base):
    __tablename__ = "student_excused_periods"
    __table_args__ = (
        Index("ix_student_excused_periods_tenant_student_dates", "tahfiz_id", "student_id", "start_date", "end_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[int] = mapped_column(Integer, ForeignKey("students.id"), nullable=False)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_by_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cancelled_by_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    student: Mapped["Student"] = relationship("Student", back_populates="excused_periods")


class StudentWarning(Base):
    __tablename__ = "student_warnings"
    __table_args__ = (
        Index("ix_student_warnings_student_created", "student_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[int] = mapped_column(Integer, ForeignKey("students.id"), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    warning_number: Mapped[int] = mapped_column(Integer, nullable=False)
    sent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    student: Mapped[Student] = relationship("Student", back_populates="warnings")


class ParentPhone(Base):
    __tablename__ = "parent_phones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[int] = mapped_column(Integer, ForeignKey("students.id"), nullable=False)
    phone_number: Mapped[str] = mapped_column(String(20), nullable=False)
    parent_type: Mapped[ParentType] = mapped_column(Enum(ParentType), nullable=False)
    name: Mapped[str | None] = mapped_column(String(100), nullable=True)

    student: Mapped[Student] = relationship("Student", back_populates="parent_phones")


class Session(Base):
    __tablename__ = "sessions"
    __table_args__ = (
        Index("ix_sessions_tahfiz_confirmed_date", "tahfiz_id", "is_confirmed", "date"),
        UniqueConstraint("tahfiz_id", "date", "daily_sequence", name="uq_sessions_tenant_date_sequence"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    daily_sequence: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    explicit_membership: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    is_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    quran_progress_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reopened_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reopened_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    reopened_by_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    tahfiz: Mapped[Tahfiz] = relationship("Tahfiz")
    attendance_records: Mapped[list["Attendance"]] = relationship("Attendance", back_populates="session", cascade="all, delete-orphan")


class Attendance(Base):
    __tablename__ = "attendance"
    __table_args__ = (
        UniqueConstraint("session_id", "student_id", name="uq_attendance_session_student"),
        Index("ix_attendance_tahfiz_session", "tahfiz_id", "session_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(Integer, ForeignKey("sessions.id"), nullable=False)
    student_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("students.id"), nullable=True)
    sheikh_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("sheikhs.id"), nullable=True)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    # This is intentionally a string: each Tahfiz can configure its own options.
    status: Mapped[str] = mapped_column(String(100), default=AttendanceStatus.absent.value, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    session: Mapped[Session] = relationship("Session", back_populates="attendance_records")
    student: Mapped[Student] = relationship("Student", back_populates="attendance_records")
    session_sheikh: Mapped[Sheikh | None] = relationship("Sheikh")


class SavedFilter(Base):
    __tablename__ = "saved_filters"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    data: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AttendanceBatchOperation(Base):
    __tablename__ = "attendance_batch_operations"
    __table_args__ = (
        UniqueConstraint("tahfiz_id", "idempotency_key", name="uq_attendance_batch_tenant_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    session_id: Mapped[int] = mapped_column(Integer, ForeignKey("sessions.id"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(100), nullable=False)
    resulting_version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class QuranProgressEntry(Base):
    __tablename__ = "quran_progress_entries"
    __table_args__ = (
        UniqueConstraint("session_id", "student_id", "category", name="uq_progress_session_student_category"),
        Index("ix_progress_tahfiz_student_created", "tahfiz_id", "student_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    session_id: Mapped[int] = mapped_column(Integer, ForeignKey("sessions.id"), nullable=False)
    student_id: Mapped[int] = mapped_column(Integer, ForeignKey("students.id"), nullable=False)
    sheikh_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("sheikhs.id"), nullable=True)
    recorded_by_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    range_type: Mapped[QuranRangeType] = mapped_column(Enum(QuranRangeType), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False, default="forward", server_default="forward")
    from_surah: Mapped[int | None] = mapped_column(Integer, nullable=True)
    from_ayah: Mapped[int | None] = mapped_column(Integer, nullable=True)
    to_surah: Mapped[int | None] = mapped_column(Integer, nullable=True)
    to_ayah: Mapped[int | None] = mapped_column(Integer, nullable=True)
    from_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    to_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quality_score: Mapped[int] = mapped_column(Integer, nullable=False)
    mistakes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_assignment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class StudentQuranPlan(Base):
    __tablename__ = "student_quran_plans"
    __table_args__ = (
        UniqueConstraint("tahfiz_id", "student_id", "category", name="uq_student_quran_plan_category"),
        Index("ix_student_quran_plans_tenant_student", "tahfiz_id", "student_id"),
        CheckConstraint("increment_amount > 0", name="ck_student_quran_plan_positive_increment"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    student_id: Mapped[int] = mapped_column(Integer, ForeignKey("students.id"), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    increment_unit: Mapped[WardIncrementUnit] = mapped_column(Enum(WardIncrementUnit), nullable=False)
    increment_amount: Mapped[int] = mapped_column(Integer, nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False, default="forward", server_default="forward")
    next_surah: Mapped[int | None] = mapped_column(Integer, nullable=True)
    next_ayah: Mapped[int | None] = mapped_column(Integer, nullable=True)
    next_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_advanced_session_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_advanced_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    student: Mapped[Student] = relationship("Student", back_populates="quran_plans")


class QuranProgressRevision(Base):
    __tablename__ = "quran_progress_revisions"
    __table_args__ = (
        Index("ix_progress_revision_tahfiz_student_created", "tahfiz_id", "student_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    progress_entry_id: Mapped[int] = mapped_column(Integer, ForeignKey("quran_progress_entries.id"), nullable=False)
    session_id: Mapped[int] = mapped_column(Integer, ForeignKey("sessions.id"), nullable=False)
    student_id: Mapped[int] = mapped_column(Integer, ForeignKey("students.id"), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    editor_user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    before_json: Mapped[str] = mapped_column(Text, nullable=False)
    after_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class StudentGoal(Base):
    __tablename__ = "student_goals"
    __table_args__ = (
        Index("ix_student_goals_tahfiz_student_status", "tahfiz_id", "student_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    student_id: Mapped[int] = mapped_column(Integer, ForeignKey("students.id"), nullable=False)
    range_type: Mapped[QuranRangeType] = mapped_column(Enum(QuranRangeType), nullable=False)
    from_surah: Mapped[int | None] = mapped_column(Integer, nullable=True)
    from_ayah: Mapped[int | None] = mapped_column(Integer, nullable=True)
    to_surah: Mapped[int | None] = mapped_column(Integer, nullable=True)
    to_ayah: Mapped[int | None] = mapped_column(Integer, nullable=True)
    from_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    to_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[StudentGoalStatus] = mapped_column(Enum(StudentGoalStatus), default=StudentGoalStatus.active, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_tahfiz_created", "tahfiz_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor_user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    tahfiz_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class FeedbackReport(Base):
    __tablename__ = "feedback_reports"
    __table_args__ = (
        Index("ix_feedback_reports_status_created", "status", "created_at"),
        Index("ix_feedback_reports_tahfiz_created", "tahfiz_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    reporter_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    reporter_username: Mapped[str] = mapped_column(String(50), nullable=False)
    tahfiz_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("tahfiz.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    category: Mapped[FeedbackCategory] = mapped_column(Enum(FeedbackCategory), nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    page_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[FeedbackStatus] = mapped_column(
        Enum(FeedbackStatus),
        default=FeedbackStatus.open,
        nullable=False,
        index=True,
    )
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )


class DeviceSession(Base):
    __tablename__ = "device_sessions"
    __table_args__ = (
        Index("ix_device_sessions_user_revoked", "user_id", "revoked_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    device_id: Mapped[str] = mapped_column(String(100), nullable=False)
    device_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    last_used_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class AuthRateLimit(Base):
    __tablename__ = "auth_rate_limits"

    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    window_started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)


class SyncChange(Base):
    __tablename__ = "sync_changes"
    __table_args__ = (
        Index("ix_sync_changes_tahfiz_cursor", "tahfiz_id", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_key: Mapped[str] = mapped_column(String(160), nullable=False)
    operation: Mapped[str] = mapped_column(String(10), nullable=False)
    payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class SyncMutationReceipt(Base):
    __tablename__ = "sync_mutation_receipts"
    __table_args__ = (
        UniqueConstraint("tahfiz_id", "mutation_id", name="uq_sync_mutation_tenant_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tahfiz_id: Mapped[int] = mapped_column(Integer, ForeignKey("tahfiz.id"), nullable=False, index=True)
    mutation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    device_id: Mapped[str] = mapped_column(String(100), nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class Trip(Base):
    __tablename__ = "trips"
    __table_args__ = (Index("ix_trips_tenant_date", "tahfiz_id", "date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tahfiz_id: Mapped[int] = mapped_column(ForeignKey("tahfiz.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(120))
    destination: Mapped[str] = mapped_column(String(200), default="")
    date: Mapped[date] = mapped_column(Date)
    meeting_point: Mapped[str] = mapped_column(String(200), default="")
    departure_time: Mapped[str] = mapped_column(String(5), default="")
    fee_minor: Mapped[int] = mapped_column(Integer, default=0)
    currency: Mapped[str] = mapped_column(String(3), default="EGP")
    notes: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="planned")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TripGroup(Base):
    __tablename__ = "trip_groups"
    __table_args__ = (UniqueConstraint("trip_id", "name", name="uq_trip_group_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tahfiz_id: Mapped[int] = mapped_column(ForeignKey("tahfiz.id"))
    trip_id: Mapped[int] = mapped_column(ForeignKey("trips.id"))
    name: Mapped[str] = mapped_column(String(100))


class TripParticipant(Base):
    __tablename__ = "trip_participants"
    __table_args__ = (
        UniqueConstraint("trip_id", "student_id", name="uq_trip_student"),
        CheckConstraint("fee_minor >= 0 AND paid_minor >= 0 AND paid_minor <= fee_minor", name="ck_trip_participant_money"),
        Index("ix_trip_participants_tenant_trip", "tahfiz_id", "trip_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tahfiz_id: Mapped[int] = mapped_column(ForeignKey("tahfiz.id"))
    trip_id: Mapped[int] = mapped_column(ForeignKey("trips.id"))
    student_id: Mapped[int | None] = mapped_column(ForeignKey("students.id", ondelete="SET NULL"), nullable=True)
    group_id: Mapped[int | None] = mapped_column(ForeignKey("trip_groups.id", ondelete="SET NULL"), nullable=True)
    guardian_id: Mapped[int | None] = mapped_column(ForeignKey("trip_participants.id", ondelete="SET NULL"), nullable=True)
    is_adult: Mapped[bool] = mapped_column(Boolean, default=False)
    kind: Mapped[str] = mapped_column(String(12), default="student")
    name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(30), default="")
    # Legacy snapshot of the retired custom student number; kept only to preserve
    # historical rows. It is never written or exposed by the application anymore.
    student_code: Mapped[str] = mapped_column(String(50), default="")
    sheikh_name: Mapped[str] = mapped_column(String(120), default="")
    fee_minor: Mapped[int] = mapped_column(Integer, default=0)
    paid_minor: Mapped[int] = mapped_column(Integer, default=0)
    payment_exempt: Mapped[bool] = mapped_column(Boolean, default=False)
    exemption_reason: Mapped[str] = mapped_column(String(200), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TripRound(Base):
    __tablename__ = "trip_rounds"
    __table_args__ = (Index("ix_trip_rounds_tenant_trip", "tahfiz_id", "trip_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tahfiz_id: Mapped[int] = mapped_column(ForeignKey("tahfiz.id"))
    trip_id: Mapped[int] = mapped_column(ForeignKey("trips.id"))
    title: Mapped[str] = mapped_column(String(120))
    created_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class TripCheck(Base):
    __tablename__ = "trip_checks"
    __table_args__ = (
        UniqueConstraint("round_id", "participant_id", name="uq_trip_round_participant"),
        Index("ix_trip_checks_tenant_round", "tahfiz_id", "round_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tahfiz_id: Mapped[int] = mapped_column(ForeignKey("tahfiz.id"))
    trip_id: Mapped[int] = mapped_column(ForeignKey("trips.id"))
    round_id: Mapped[int] = mapped_column(ForeignKey("trip_rounds.id"))
    participant_id: Mapped[int] = mapped_column(ForeignKey("trip_participants.id"))
    group_id: Mapped[int | None] = mapped_column(ForeignKey("trip_groups.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="pending")
    checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    checked_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)


class Competition(Base):
    """A time-boxed challenge (e.g. Fajr attendance) with an optional public leaderboard."""

    __tablename__ = "competitions"
    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="ck_competition_dates"),
        CheckConstraint("points_per_check >= 1", name="ck_competition_points"),
        Index("ix_competitions_tenant_start", "tahfiz_id", "start_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tahfiz_id: Mapped[int] = mapped_column(ForeignKey("tahfiz.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    # draft -> active -> ended; ended is frozen until an admin reopens it.
    status: Mapped[str] = mapped_column(String(12), default="draft", nullable=False)
    points_per_check: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    completion_threshold: Mapped[int | None] = mapped_column(Integer, nullable=True)
    public_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    public_token: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    # "short" = first name + family initial; "full" = stored student name.
    name_display: Mapped[str] = mapped_column(String(8), default="short", nullable=False)
    # Opt-in: show each student's profile photo on the public leaderboard.
    show_photos: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Number of ranked rows shown publicly; 0 shows every participant with points.
    public_limit: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    # Daily WhatsApp standings image: sent once per local day at whatsapp_send_time ("HH:MM").
    whatsapp_group_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    whatsapp_send_time: Mapped[str | None] = mapped_column(String(5), nullable=True)
    whatsapp_timezone: Mapped[str] = mapped_column(String(64), default="Africa/Cairo", nullable=False)
    whatsapp_last_sent_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    whatsapp_last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Caption template with {المسابقة} {التاريخ} {الرابط}; NULL uses the default caption.
    whatsapp_caption: Mapped[str | None] = mapped_column(Text, nullable=True)
    # daily | weekly | leaderboard — which export style the daily WhatsApp job sends.
    whatsapp_poster_view: Mapped[str] = mapped_column(String(16), default="weekly", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class CompetitionParticipant(Base):
    __tablename__ = "competition_participants"
    __table_args__ = (
        UniqueConstraint("competition_id", "student_id", name="uq_competition_student"),
        Index("ix_competition_participants_tenant_competition", "tahfiz_id", "competition_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tahfiz_id: Mapped[int] = mapped_column(ForeignKey("tahfiz.id"), nullable=False)
    competition_id: Mapped[int] = mapped_column(ForeignKey("competitions.id"), nullable=False)
    # Detached (NULL) when the student is deleted; the name snapshot keeps results readable.
    student_id: Mapped[int | None] = mapped_column(ForeignKey("students.id", ondelete="SET NULL"), nullable=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class CompetitionEntry(Base):
    """One completed requirement for one participant on one day."""

    __tablename__ = "competition_entries"
    __table_args__ = (
        UniqueConstraint("participant_id", "entry_date", name="uq_competition_entry_day"),
        CheckConstraint("points >= 1", name="ck_competition_entry_points"),
        Index("ix_competition_entries_tenant_competition_date", "tahfiz_id", "competition_id", "entry_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tahfiz_id: Mapped[int] = mapped_column(ForeignKey("tahfiz.id"), nullable=False)
    competition_id: Mapped[int] = mapped_column(ForeignKey("competitions.id"), nullable=False)
    participant_id: Mapped[int] = mapped_column(ForeignKey("competition_participants.id", ondelete="CASCADE"), nullable=False)
    entry_date: Mapped[date] = mapped_column(Date, nullable=False)
    points: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    recorded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class StudentRegistrationForm(Base):
    __tablename__ = "student_registration_forms"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tahfiz_id: Mapped[int] = mapped_column(ForeignKey("tahfiz.id"), nullable=False, index=True)
    token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    public_field_ids: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    student_fields: Mapped[str] = mapped_column(Text, default='["phone", "birthday"]', nullable=False)
    required_student_fields: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class StudentRegistrationRequest(Base):
    __tablename__ = "student_registration_requests"
    __table_args__ = (Index("ix_registration_requests_tenant_status", "tahfiz_id", "status"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tahfiz_id: Mapped[int] = mapped_column(ForeignKey("tahfiz.id"), nullable=False)
    form_id: Mapped[int] = mapped_column(ForeignKey("student_registration_forms.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    birthday: Mapped[date | None] = mapped_column(Date, nullable=True)
    answers: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    field_snapshot: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    student_data: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    student_id: Mapped[int | None] = mapped_column(ForeignKey("students.id", ondelete="SET NULL"), nullable=True)
    reviewed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class SessionSchedule(Base):
    __tablename__ = "session_schedules"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tahfiz_id: Mapped[int] = mapped_column(ForeignKey("tahfiz.id"), index=True)
    created_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    weekdays: Mapped[str] = mapped_column(Text)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), default="Africa/Cairo")
    membership_mode: Mapped[str] = mapped_column(String(16), default="all")
    member_ids: Mapped[str] = mapped_column(Text, default="[]")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)


class SessionOccurrence(Base):
    # Retain the occurrence after deleting a session so retries never recreate it.
    __tablename__ = "session_occurrences"
    __table_args__ = (UniqueConstraint("schedule_id", "date", name="uq_schedule_occurrence_date"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    schedule_id: Mapped[int] = mapped_column(ForeignKey("session_schedules.id"), index=True)
    tahfiz_id: Mapped[int] = mapped_column(ForeignKey("tahfiz.id"), index=True)
    date: Mapped[date] = mapped_column(Date)
    session_id: Mapped[int | None] = mapped_column(ForeignKey("sessions.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="created")
