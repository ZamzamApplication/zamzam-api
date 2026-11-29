from datetime import date, datetime, time
import json
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator
from app.quran_data import global_offset


class ParentPhoneOut(BaseModel):
    id: int
    phone_number: str
    parent_type: str
    name: str | None = None

    class Config:
        from_attributes = True


class CreateParentPhone(BaseModel):
    phone_number: str = Field(min_length=3, max_length=20)
    parent_type: Literal["أب", "أم", "أخ", "أخت", "جد", "جدة", "أرضي"]
    name: str | None = Field(default=None, max_length=100)


class UpdateParentPhone(BaseModel):
    phone_number: str | None = Field(default=None, min_length=3, max_length=20)
    parent_type: Literal["أب", "أم", "أخ", "أخت", "جد", "جدة", "أرضي"] | None = None
    name: str | None = Field(default=None, max_length=100)


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    refresh_token: str | None = None
    expires_in: int | None = None


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=200)
    device_id: str | None = Field(default=None, min_length=8, max_length=100)
    device_name: str | None = Field(default=None, max_length=100)


class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(min_length=32, max_length=500)
    device_id: str = Field(min_length=8, max_length=100)


class RevokeDeviceRequest(BaseModel):
    refresh_token: str = Field(min_length=32, max_length=500)


class InitialTahfizSettingsRequest(BaseModel):
    attendance_statuses: list[str] = Field(default_factory=lambda: ["حاضر", "غياب", "غياب بعذر", "لا ينطبق"], min_length=2, max_length=20)
    present_status: str = Field(default="حاضر", min_length=1, max_length=50)
    absent_status: str = Field(default="غياب", min_length=1, max_length=50)
    session_name_options: list[str] = Field(default_factory=lambda: ["الصباحية", "المسائية"], min_length=1, max_length=20)
    subscriptions_enabled: bool = False
    subscription_default_fee_minor: int = Field(default=0, ge=0)
    subscription_currency: str = Field(default="EGP", min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")
    month_start_day: int = Field(default=1, ge=1, le=28)
    progress_tracking_enabled: bool = False
    progress_categories: list[str] = Field(
        default_factory=lambda: ["new_memorization", "recent_revision"], min_length=1, max_length=20
    )

    @field_validator("attendance_statuses", "session_name_options")
    @classmethod
    def normalize_initial_options(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values if value.strip()]
        if len(normalized) != len(set(normalized)):
            raise ValueError("Options must be unique")
        if any(len(value) > 50 for value in normalized):
            raise ValueError("Options are too long")
        return normalized

    @model_validator(mode="after")
    def validate_status_mappings(self):
        self.present_status = self.present_status.strip()
        self.absent_status = self.absent_status.strip()
        if self.present_status not in self.attendance_statuses or self.absent_status not in self.attendance_statuses:
            raise ValueError("Present and absent statuses must be included in attendance statuses")
        if self.present_status == self.absent_status:
            raise ValueError("Present and absent statuses must be different")
        self.subscription_currency = self.subscription_currency.upper()
        if self.subscriptions_enabled and self.subscription_default_fee_minor <= 0:
            raise ValueError("A positive default monthly fee is required when subscriptions are enabled")
        return self

    @field_validator("progress_categories")
    @classmethod
    def unique_progress_categories(cls, values: list[str]) -> list[str]:
        if any(not value or value.strip() != value or not value.isprintable() or len(value) > 50 or value in {"test", "الحفظ", "المراجعة", "المراجعة البعيدة"} for value in values):
            raise ValueError("Invalid progress category")
        if len(values) != len(set(values)):
            raise ValueError("Progress categories must be unique")
        if "new_memorization" not in values:
            raise ValueError("New memorization must remain enabled")
        return values


class SignupRequest(InitialTahfizSettingsRequest):
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=8, max_length=200)
    tahfiz_name: str = Field(min_length=2, max_length=100)
    contact_phone: str | None = Field(default=None, max_length=20)


class CreateTahfizRequest(InitialTahfizSettingsRequest):
    name: str = Field(min_length=2, max_length=100)
    contact_phone: str | None = Field(default=None, max_length=20)


class TahfizOut(BaseModel):
    id: int
    name: str
    description: str | None = None
    contact_phone: str | None = None
    status: str = "pending"
    max_warnings: int = 3
    week_start_day: int = 6
    month_start_day: int = 1
    attendance_statuses: list[str] = Field(default_factory=lambda: ["حاضر", "غياب", "غياب بعذر", "لا ينطبق"])
    excused_absence_streak_limit: int = 3
    excused_absence_reset_statuses: list[str] = Field(default_factory=lambda: ["حاضر"])
    attendance_streak_alert_enabled: bool = True
    attendance_sheikh_selection_enabled: bool = False
    restrict_sheikh_student_access: bool = True
    attendance_streak_status: str = "غياب بعذر"
    attendance_streak_limit: int = 3
    attendance_streak_reset_statuses: list[str] = Field(default_factory=lambda: ["حاضر"])
    present_status: str = "حاضر"
    absent_status: str = "غياب"
    multiple_sessions_per_day_enabled: bool = False
    session_name_options: list[str] = Field(default_factory=lambda: ["الصباحية", "المسائية"])
    sheikh_custom_fields_enabled: bool = True
    attendance_status_colors: dict[str, str] = Field(default_factory=lambda: {
        "حاضر": "green",
        "غياب": "slate",
        "غياب بعذر": "amber",
        "لا ينطبق": "sky",
    })
    excel_export_templates: dict = Field(default_factory=dict)
    whatsend_enabled: bool = True
    subscriptions_enabled: bool = False
    subscription_default_fee_minor: int = 0
    subscription_currency: str = "EGP"

    class Config:
        from_attributes = True


class SheikhOut(BaseModel):
    id: int
    name: str
    phone: str | None = None
    whatsapp_group_id: str | None = None
    attendance_all_students_access: bool = False

    class Config:
        from_attributes = True


class WarningOut(BaseModel):
    id: int
    reason: str
    warning_number: int
    sent: bool = False
    sent_at: datetime | None = None
    created_at: datetime

    class Config:
        from_attributes = True


class ExcusedWeekdayOut(BaseModel):
    id: int | None = None
    weekday: int
    note: str | None = None

    class Config:
        from_attributes = True


class ExcusedPeriodOut(BaseModel):
    id: int
    student_id: int
    start_date: date
    end_date: date
    reason: str
    status: Literal["upcoming", "active", "completed", "cancelled"]
    cancelled_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class CreateExcusedPeriodRequest(BaseModel):
    start_date: date
    end_date: date
    reason: str = Field(min_length=2, max_length=1000)

    @field_validator("reason", mode="before")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def validate_dates(self):
        if self.end_date < self.start_date:
            raise ValueError("End date must be on or after start date")
        return self


class UpdateExcusedPeriodRequest(CreateExcusedPeriodRequest):
    pass


class EarlyReturnRequest(BaseModel):
    end_date: date


class StudentOut(BaseModel):
    id: int
    name: str
    phone: str | None = None
    student_id: str | None = None
    birthday: date | None = None
    profile_pic: str | None = None
    status: str = "مقيد"
    registration_date: date | None = None
    warnings: list[WarningOut] = Field(default_factory=list)
    parent_phones: list[ParentPhoneOut] = Field(default_factory=list)
    excused_weekdays: list[ExcusedWeekdayOut] = Field(default_factory=list)
    excused_periods: list[ExcusedPeriodOut] = Field(default_factory=list)
    custom_field_values: dict[str, str] = Field(default_factory=dict)

    class Config:
        from_attributes = True


class AttendanceOut(BaseModel):
    id: int
    session_id: int
    student_id: int
    student_name: str
    status: str
    notes: str | None = None
    sheikh_id: int | None = None

    class Config:
        from_attributes = True


class SheikhWithStudents(BaseModel):
    sheikh: SheikhOut
    students: list[StudentOut]


class SessionAttendanceOut(BaseModel):
    session_id: int
    session_date: date
    is_confirmed: bool
    quran_progress_enabled: bool = True
    sheikh_groups: list[SheikhWithStudents]


class SessionOut(BaseModel):
    id: int
    tahfiz_id: int
    session_date: date
    is_confirmed: bool
    quran_progress_enabled: bool = True
    created_at: str

    class Config:
        from_attributes = True


class UpdateAttendanceRequest(BaseModel):
    status: str = Field(min_length=1, max_length=100)
    notes: str | None = Field(default=None, max_length=2000)
    sheikh_id: int | None = None


class UpsertAttendanceRequest(BaseModel):
    session_id: int
    student_id: int
    status: str = Field(min_length=1, max_length=100)
    notes: str | None = Field(default=None, max_length=2000)
    sheikh_id: int | None = None


class AttendanceBatchItem(BaseModel):
    student_id: int
    status: str = Field(min_length=1, max_length=100)
    notes: str | None = Field(default=None, max_length=2000)
    sheikh_id: int | None = None


class AttendanceBatchRequest(BaseModel):
    session_id: int
    expected_version: int | None = Field(default=None, ge=0)
    updates: list[AttendanceBatchItem] = Field(min_length=1, max_length=500)


class CreateSessionRequest(BaseModel):
    circle_id: int | None = None  # Legacy cached-client compatibility
    session_date: date
    session_time: time | None = None
    name: str | None = Field(default=None, max_length=100)
    student_ids: list[int] | None = Field(default=None, min_length=1, max_length=1000)
    default_status: str | None = Field(default=None, min_length=1, max_length=100)  # Legacy clients; ignored

    @field_validator("name")
    @classmethod
    def normalize_session_name(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None

    @field_validator("student_ids")
    @classmethod
    def unique_session_students(cls, values: list[int] | None) -> list[int] | None:
        if values is not None and len(values) != len(set(values)):
            raise ValueError("Each student may only appear once in a session")
        return values


class UpdateSessionRequest(BaseModel):
    expected_version: int | None = Field(default=None, ge=0)
    session_date: date
    name: str | None = Field(default=None, max_length=100)

    @field_validator("name")
    @classmethod
    def normalize_updated_session_name(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None


class UpdateSessionMembershipRequest(BaseModel):
    student_ids: list[int] = Field(min_length=1, max_length=1000)
    expected_version: int | None = Field(default=None, ge=0)

    @field_validator("student_ids")
    @classmethod
    def unique_members(cls, values: list[int]) -> list[int]:
        if len(values) != len(set(values)):
            raise ValueError("Each student may only appear once in a session")
        return values


class SessionQuranProgressRequest(BaseModel):
    enabled: bool
    expected_version: int | None = Field(default=None, ge=0)


class ReopenSessionRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)
    expected_version: int | None = Field(default=None, ge=0)


class ConfirmSessionRequest(BaseModel):
    confirm: bool = True
    expected_version: int | None = Field(default=None, ge=0)


class CreateSheikhRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    phone: str | None = Field(default=None, max_length=20)
    whatsapp_group_id: str | None = Field(default=None, max_length=255)
    attendance_all_students_access: bool = False
    circle_id: int | None = None  # Legacy cached-client compatibility


class CreateStudentRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    phone: str | None = Field(default=None, max_length=20)
    student_id: str | None = Field(default=None, max_length=50)
    birthday: date | None = None
    status: Literal["مقيد", "مستبعد", "منقطع", "ضيف", "غير مقيد"] = "مقيد"
    registration_date: date | None = None
    sheikh_id: int | None = None
    parent_phones: list[CreateParentPhone] = Field(default_factory=list, max_length=20)
    category_ids: list[int] = Field(default_factory=list, max_length=100)
    custom_field_values: dict[int, str | bool | int | float | None] = Field(default_factory=dict, max_length=100)
    quran_progress_enabled: bool = False
    # Offline clients send a stable id so a retry never creates a duplicate.
    client_request_id: str | None = Field(default=None, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")

    @field_validator("category_ids")
    @classmethod
    def unique_create_categories(cls, values: list[int]) -> list[int]:
        if len(values) != len(set(values)):
            raise ValueError("Each category may only appear once")
        return values


class CreateWarningRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


class MoveStudentRequest(BaseModel):
    sheikh_id: int
    expected_current_sheikh_id: int


class SubscriptionSettingsRequest(BaseModel):
    enabled: bool | None = None
    default_monthly_fee_minor: int | None = Field(default=None, ge=0, le=1_000_000_000)
    currency: str | None = Field(default=None, min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")


class StudentSubscriptionOverrideRequest(BaseModel):
    monthly_fee_minor: int | None = Field(default=None, ge=0, le=1_000_000_000)


class SubscriptionAmountRequest(BaseModel):
    fee_minor: int = Field(ge=0, le=1_000_000_000)
    update_future: bool = False
    future_monthly_fee_minor: int | None = Field(default=None, ge=0, le=1_000_000_000)

    @model_validator(mode="after")
    def validate_future_amount(self):
        if not self.update_future and self.future_monthly_fee_minor is not None:
            raise ValueError("update_future is required when setting a future monthly fee")
        return self


class SubscriptionPaymentRequest(BaseModel):
    payment_method: Literal["cash", "bank_transfer", "mobile_wallet", "other"]
    payment_date: date
    payment_note: str | None = Field(default=None, max_length=500)

    @field_validator("payment_note")
    @classmethod
    def normalize_note(cls, value):
        return value.strip() or None if value is not None else None


class BulkSubscriptionPaymentRequest(SubscriptionPaymentRequest):
    record_ids: list[int] = Field(min_length=1, max_length=500)

    @field_validator("record_ids")
    @classmethod
    def unique_subscription_ids(cls, values):
        if len(values) != len(set(values)):
            raise ValueError("Each subscription may only be paid once per request")
        return values


class BulkSubscriptionAmountRequest(BaseModel):
    period: date
    from_fee_minor: int = Field(gt=0, le=1_000_000_000)
    to_fee_minor: int = Field(ge=0, le=1_000_000_000)

    @model_validator(mode="after")
    def amounts_must_differ(self):
        if self.from_fee_minor == self.to_fee_minor:
            raise ValueError("The old and new fee must differ")
        return self


class ExpenseRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    category_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    amount_minor: int = Field(gt=0, le=1_000_000_000)
    expense_date: date
    payment_method: Literal["cash", "bank_transfer", "mobile_wallet", "other"]
    note: str | None = Field(default=None, max_length=500)

    @field_validator("name")
    @classmethod
    def normalize_expense_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Expense name is required")
        return normalized

    @field_validator("note")
    @classmethod
    def normalize_expense_note(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None


class MoveStudentDestinationOut(BaseModel):
    id: int
    name: str


class MoveStudentResponse(BaseModel):
    message: str
    student_id: int
    from_sheikh_id: int | None
    destination_sheikh: MoveStudentDestinationOut


class DeleteSheikhStudentResolution(BaseModel):
    student_id: int
    action: Literal["reassign", "delete"]
    sheikh_id: int | None = None

    @model_validator(mode="after")
    def validate_target(self):
        if self.action == "reassign" and self.sheikh_id is None:
            raise ValueError("A destination Sheikh is required for reassignment")
        if self.action == "delete" and self.sheikh_id is not None:
            raise ValueError("Deleted students cannot have a destination Sheikh")
        return self


class DeleteSheikhRequest(BaseModel):
    student_resolutions: list[DeleteSheikhStudentResolution] = Field(default_factory=list, max_length=1000)

    @field_validator("student_resolutions")
    @classmethod
    def validate_unique_students(cls, values):
        ids = [item.student_id for item in values]
        if len(ids) != len(set(ids)):
            raise ValueError("Each student must have exactly one resolution")
        return values


class ReorderStudentsRequest(BaseModel):
    student_ids: list[int] = Field(max_length=1000)


class UpdateTahfizRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=255)
    contact_phone: str | None = Field(default=None, max_length=20)
    max_warnings: int = Field(default=3, ge=1, le=1000)
    week_start_day: int = Field(default=6, ge=0, le=6)
    month_start_day: int = Field(default=1, ge=1, le=28)
    attendance_statuses: list[str] | None = Field(default=None, max_length=20)
    whatsend_api_url: str | None = Field(default=None, max_length=500)
    whatsend_groups_url: str | None = Field(default=None, max_length=500)
    whatsend_api_key: str | None = Field(default=None, max_length=1000)


class UpdateSheikhRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    phone: str | None = Field(default=None, max_length=20)
    whatsapp_group_id: str | None = Field(default=None, max_length=255)
    attendance_all_students_access: bool | None = None
    circle_id: int | None = None  # Legacy cached-client compatibility


class UpdateStudentRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    phone: str | None = Field(default=None, max_length=20)
    student_id: str | None = Field(default=None, max_length=50)
    birthday: date | None = None
    profile_pic: str | None = Field(default=None, max_length=1000)
    status: Literal["مقيد", "مستبعد", "منقطع", "ضيف", "غير مقيد"] | None = None
    registration_date: date | None = None
    sheikh_id: int | None = None
    parent_phones: list[UpdateParentPhone] | None = Field(default=None, max_length=20)
    category_ids: list[int] | None = Field(default=None, max_length=100)
    custom_field_values: dict[int, str | bool | int | float | None] | None = Field(default=None, max_length=100)
    quran_progress_enabled: bool | None = None

    @field_validator("category_ids")
    @classmethod
    def unique_update_categories(cls, values: list[int] | None) -> list[int] | None:
        if values is not None and len(values) != len(set(values)):
            raise ValueError("Each category may only appear once")
        return values


class StudentCustomFieldRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    field_type: Literal["text", "number", "date", "checkbox", "select"]
    options: list[str] = Field(default_factory=list, max_length=50)
    is_required: bool = False

    @field_validator("name")
    @classmethod
    def normalize_custom_field_name(cls, value: str) -> str:
        return value.strip()

    @field_validator("options")
    @classmethod
    def normalize_custom_field_options(cls, values: list[str]) -> list[str]:
        normalized = list(dict.fromkeys(value.strip() for value in values if value.strip()))
        if any(len(value) > 100 for value in normalized):
            raise ValueError("Custom field options are too long")
        return normalized

    @model_validator(mode="after")
    def validate_select_options(self):
        if self.field_type == "select" and not self.options:
            raise ValueError("Select fields require at least one option")
        if self.field_type != "select" and self.options:
            raise ValueError("Only select fields may define options")
        return self


class UpdateStudentCustomFieldRequest(StudentCustomFieldRequest):
    is_active: bool = True


class StudentCustomFieldValueInput(BaseModel):
    field_id: int
    value: str | bool | int | float | None = None


class UpdateStudentCustomFieldValuesRequest(BaseModel):
    values: list[StudentCustomFieldValueInput] = Field(default_factory=list, max_length=100)

    @field_validator("values")
    @classmethod
    def unique_custom_field_values(cls, values: list[StudentCustomFieldValueInput]):
        ids = [value.field_id for value in values]
        if len(ids) != len(set(ids)):
            raise ValueError("Each custom field may only appear once")
        return values


class StudentCategoryRequest(BaseModel):
    name: str = Field(min_length=1, max_length=50)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Category name is required")
        return normalized


class PlatformTahfizActionRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


class CreateFeedbackRequest(BaseModel):
    category: Literal["bug", "suggestion", "other"] = "bug"
    title: str = Field(min_length=5, max_length=120)
    description: str = Field(min_length=10, max_length=4000)
    page_url: str | None = Field(default=None, max_length=500)

    @field_validator("title", "description", mode="before")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("page_url")
    @classmethod
    def normalize_page_url(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None


class UpdateFeedbackStatusRequest(BaseModel):
    status: Literal["open", "in_review", "resolved", "not_an_issue"]
    resolution_note: str | None = Field(default=None, max_length=2000)

    @field_validator("resolution_note")
    @classmethod
    def normalize_resolution_note(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None


class ExcelExportSubcolumnSettings(BaseModel):
    id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    label: str = Field(min_length=1, max_length=80)
    width: int = Field(default=18, ge=1, le=60)


class ExcelExportColumnSettings(BaseModel):
    id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    label: str = Field(min_length=1, max_length=80)
    enabled: bool = True
    custom: bool = False
    width: int = Field(default=18, ge=1, le=60)
    header_font_size: int = Field(default=12, ge=6, le=72)
    show_header: bool = True
    subcolumns: list[ExcelExportSubcolumnSettings] = Field(default_factory=list, max_length=10)


class ExcelExportTemplateSettings(BaseModel):
    columns: list[ExcelExportColumnSettings] = Field(min_length=1, max_length=30)
    header_font_family: str = Field(default="Arial", min_length=1, max_length=80)
    header_font_size: int = Field(default=12, ge=6, le=72)
    header_bold: bool = True
    header_background_color: str = Field(default="#FFFFFF", pattern=r"^#[0-9A-Fa-f]{6}$")
    header_font_color: str = Field(default="#000000", pattern=r"^#[0-9A-Fa-f]{6}$")
    cell_font_family: str = Field(default="Arial", min_length=1, max_length=80)
    cell_font_size: int = Field(default=11, ge=6, le=72)
    cell_bold: bool = False
    cell_font_color: str = Field(default="#000000", pattern=r"^#[0-9A-Fa-f]{6}$")
    date_font_family: str = Field(default="Arial", min_length=1, max_length=80)
    date_font_size: int = Field(default=12, ge=6, le=72)
    date_bold: bool = True
    date_font_color: str = Field(default="#000000", pattern=r"^#[0-9A-Fa-f]{6}$")
    attendance_date_format: Literal[
        "day",
        "day_month",
        "day_month_year",
        "weekday",
        "weekday_day",
        "weekday_day_month",
        "weekday_day_month_year",
    ] = "weekday_day_month_year"


class ExpenseCategorySetting(BaseModel):
    id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    label: str = Field(min_length=1, max_length=100)
    enabled: bool = True

    @field_validator("id", "label")
    @classmethod
    def normalize_category_text(cls, value: str) -> str:
        return value.strip()


class ProgressQualityOptionSetting(BaseModel):
    value: int = Field(ge=1, le=5)
    label: str = Field(min_length=1, max_length=40)

    @field_validator("label")
    @classmethod
    def normalize_label(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Evaluation labels cannot be blank")
        return normalized


class UpdateTahfizSettingsRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=255)
    contact_phone: str | None = Field(default=None, max_length=20)
    max_warnings: int | None = Field(default=None, ge=1, le=1000)
    week_start_day: int | None = Field(default=None, ge=0, le=6)
    month_start_day: int | None = Field(default=None, ge=1, le=28)
    attendance_statuses: list[str] | None = Field(default=None, max_length=20)
    attendance_status_renames: dict[str, str] | None = Field(default=None, max_length=20)
    excused_absence_streak_limit: int | None = Field(default=None, ge=1, le=1000)
    excused_absence_reset_statuses: list[str] | None = None
    attendance_streak_alert_enabled: bool | None = None
    attendance_sheikh_selection_enabled: bool | None = None
    restrict_sheikh_student_access: bool | None = None
    attendance_streak_status: str | None = Field(default=None, min_length=1, max_length=50)
    attendance_streak_limit: int | None = Field(default=None, ge=1, le=1000)
    attendance_streak_reset_statuses: list[str] | None = None
    present_status: str | None = Field(default=None, min_length=1, max_length=50)
    absent_status: str | None = Field(default=None, min_length=1, max_length=50)
    multiple_sessions_per_day_enabled: bool | None = None
    session_name_options: list[str] | None = Field(default=None, max_length=20)
    sheikh_custom_fields_enabled: bool | None = None
    attendance_status_colors: dict[str, str] | None = None
    excel_export_templates: dict[str, ExcelExportTemplateSettings] | None = None
    whatsend_api_url: str | None = Field(default=None, max_length=500)
    whatsend_groups_url: str | None = Field(default=None, max_length=500)
    whatsend_api_key: str | None = Field(default=None, max_length=1000)
    whatsend_enabled: bool | None = None
    progress_tracking_enabled: bool | None = None
    progress_categories: list[str] | None = Field(default=None, min_length=1, max_length=20)
    progress_quality_options: list[ProgressQualityOptionSetting] | None = Field(default=None, min_length=5, max_length=5)
    subscriptions_enabled: bool | None = None
    subscription_default_fee_minor: int | None = Field(default=None, ge=0)
    subscription_currency: str | None = Field(default=None, min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")
    expense_categories: list[ExpenseCategorySetting] | None = Field(default=None, min_length=1, max_length=30)

    @field_validator("progress_categories")
    @classmethod
    def validate_progress_categories(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return values
        if any(not value or value.strip() != value or not value.isprintable() or len(value) > 50 or value in {"test", "الحفظ", "المراجعة", "المراجعة البعيدة"} for value in values):
            raise ValueError("Invalid progress category")
        if len(values) != len(set(values)):
            raise ValueError("Progress categories must be unique")
        if "new_memorization" not in values:
            raise ValueError("New memorization must remain enabled")
        return values

    @field_validator("progress_quality_options")
    @classmethod
    def validate_progress_quality_options(cls, values: list[ProgressQualityOptionSetting] | None) -> list[ProgressQualityOptionSetting] | None:
        if values is not None and {item.value for item in values} != {1, 2, 3, 4, 5}:
            raise ValueError("Quality options must contain each score from 1 through 5 exactly once")
        if values is not None and len({item.label.casefold() for item in values}) != 5:
            raise ValueError("Quality labels must be unique")
        return values


class AuditLogActorOut(BaseModel):
    id: int
    username: str


class AuditLogItemOut(BaseModel):
    id: int
    actor_user_id: int
    actor_username: str
    action: str
    details: str | None
    created_at: datetime


class AuditLogPageOut(BaseModel):
    items: list[AuditLogItemOut]
    total: int
    page: int
    page_size: int
    pages: int
    actions: list[str]
    actors: list[AuditLogActorOut]


# Temporary request aliases for one cached-client compatibility release.
CreateCircleRequest = UpdateTahfizRequest
UpdateCircleRequest = UpdateTahfizSettingsRequest


class SavedFilterOut(BaseModel):
    id: int
    name: str
    data: str

    class Config:
        from_attributes = True


class CreateSavedFilterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    data: str = Field(min_length=2, max_length=100_000)

    @field_validator("data")
    @classmethod
    def validate_filter_json(cls, value: str) -> str:
        parsed = json.loads(value)
        if not isinstance(parsed, (dict, list)):
            raise ValueError("Saved filter data must be a JSON object or list")
        return value


class UpdateSavedFilterRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    data: str | None = Field(default=None, min_length=2, max_length=100_000)

    @field_validator("data")
    @classmethod
    def validate_filter_json(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parsed = json.loads(value)
        if not isinstance(parsed, (dict, list)):
            raise ValueError("Saved filter data must be a JSON object or list")
        return value


class UpdateExcusedWeekday(BaseModel):
    weekday: int = Field(ge=0, le=6)
    note: str | None = Field(default=None, max_length=1000)


class UpdateExcusedWeekdaysRequest(BaseModel):
    weekdays: list[UpdateExcusedWeekday | int] = Field(max_length=7)

    @field_validator("weekdays")
    @classmethod
    def validate_weekday_values(cls, values):
        normalized = [value if isinstance(value, int) else value.weekday for value in values]
        if any(value < 0 or value > 6 for value in normalized) or len(set(normalized)) != len(normalized):
            raise ValueError("Weekdays must be unique values between 0 and 6")
        return values


class SendWarningsRequest(BaseModel):
    warning_ids: list[int] = Field(min_length=1, max_length=500)


class SendStudentWarningRequest(BaseModel):
    absent_dates: list[str] = Field(min_length=1, max_length=500)


class CreateUserRequest(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=8, max_length=200)
    # Deprecated single legacy role; ``role_ids`` wins when both are sent.
    role: Literal["admin", "sheikh", "auditor"] = "sheikh"
    role_ids: list[int] | None = Field(default=None, min_length=1, max_length=20)
    sheikh_id: int | None = None


class UpdateUserRequest(BaseModel):
    username: str | None = Field(default=None, min_length=3, max_length=50)
    password: str | None = Field(default=None, min_length=8, max_length=200)
    role: Literal["admin", "sheikh", "auditor"] | None = None
    role_ids: list[int] | None = Field(default=None, min_length=1, max_length=20)
    sheikh_id: int | None = None


class UpsertUserTahfizMembershipRequest(BaseModel):
    tahfiz_id: int
    role: Literal["admin", "sheikh"] = "admin"
    role_ids: list[int] | None = Field(default=None, min_length=1, max_length=20)
    sheikh_id: int | None = None


class SetDefaultTahfizRequest(BaseModel):
    tahfiz_id: int


class CreateTahfizInvitationRequest(BaseModel):
    role: Literal["admin", "sheikh"] = "sheikh"
    role_ids: list[int] | None = Field(default=None, min_length=1, max_length=20)
    sheikh_id: int | None = None
    expires_hours: int = Field(default=48, ge=1, le=168)


class InvitationRegistrationRequest(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=8, max_length=200)


class QuranRangeInput(BaseModel):
    range_type: Literal["surah_ayah", "page"]
    from_surah: int | None = Field(default=None, ge=1, le=114)
    from_ayah: int | None = Field(default=None, ge=1)
    to_surah: int | None = Field(default=None, ge=1, le=114)
    to_ayah: int | None = Field(default=None, ge=1)
    from_page: int | None = Field(default=None, ge=1, le=604)
    to_page: int | None = Field(default=None, ge=1, le=604)

    @model_validator(mode="after")
    def validate_range(self):
        if self.range_type == "surah_ayah":
            if None in (self.from_surah, self.from_ayah, self.to_surah, self.to_ayah):
                raise ValueError("Surah and ayah range is required")
            global_offset(self.from_surah, self.from_ayah)
            global_offset(self.to_surah, self.to_ayah)
            backward = getattr(self, "direction", "forward") == "backward"
            if (self.from_surah == self.to_surah and self.to_ayah < self.from_ayah) or (
                self.from_surah != self.to_surah and (
                    self.to_surah > self.from_surah if backward else self.to_surah < self.from_surah
                )
            ):
                raise ValueError("Range end must not precede range start")
        elif self.range_type == "page":
            if self.from_page is None or self.to_page is None:
                raise ValueError("Page range is required")
            backward = getattr(self, "direction", "forward") == "backward"
            if (self.to_page > self.from_page if backward else self.to_page < self.from_page):
                raise ValueError("Range end must not precede range start")
        else:
            raise ValueError("Invalid range type")
        return self


class QuranProgressItem(QuranRangeInput):
    direction: Literal["forward", "backward"] = "forward"
    student_id: int
    category: str = Field(min_length=1, max_length=50)
    sheikh_id: int | None = None
    quality_score: int = Field(ge=1, le=5)
    mistakes: int = Field(default=0, ge=0, le=1000)
    notes: str | None = Field(default=None, max_length=4000)
    next_assignment: str | None = Field(default=None, max_length=4000)


class QuranProgressDeleteItem(BaseModel):
    student_id: int
    category: str = Field(min_length=1, max_length=50)


class QuranProgressBatchRequest(BaseModel):
    updates: list[QuranProgressItem] = Field(default_factory=list, max_length=500)
    deletions: list[QuranProgressDeleteItem] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def validate_changes(self):
        keys = [(item.student_id, item.category) for item in [*self.updates, *self.deletions]]
        if not keys or len(keys) != len(set(keys)):
            raise ValueError("Provide at least one change and only one change per student/category")
        return self


class StudentQuranPlanInput(BaseModel):
    direction: Literal["forward", "backward"] = "forward"
    category: str = Field(min_length=1, max_length=50)
    increment_unit: Literal["ayahs", "lines", "pages", "juz", "hizb", "quarter", "half_page"]
    increment_amount: int = Field(ge=1, le=604)
    next_surah: int | None = Field(default=None, ge=1, le=114)
    next_ayah: int | None = Field(default=None, ge=1)
    next_page: int | None = Field(default=None, ge=1, le=604)

    @model_validator(mode="after")
    def validate_start(self):
        if self.increment_unit == "pages":
            if self.next_page is None:
                raise ValueError("Page plans require a starting page")
        elif self.next_surah is None or self.next_ayah is None:
            raise ValueError("Surah-based plans require a starting surah and ayah")
        else:
            global_offset(self.next_surah, self.next_ayah)
        return self


class StudentQuranPlansRequest(BaseModel):
    plans: list[StudentQuranPlanInput] = Field(max_length=3)

    @model_validator(mode="after")
    def validate_categories(self):
        categories = [plan.category for plan in self.plans]
        if len(categories) != len(set(categories)):
            raise ValueError("Each Qur'an plan category may only appear once")
        return self


class CreateStudentGoalRequest(QuranRangeInput):
    target_date: date | None = None
    notes: str | None = Field(default=None, max_length=4000)


class UpdateStudentGoalRequest(BaseModel):
    target_date: date | None = None
    notes: str | None = Field(default=None, max_length=4000)
    status: Literal["active", "completed", "cancelled"] | None = None


class UserOut(BaseModel):
    id: int
    username: str
    role: str
    sheikh_id: int | None = None

    class Config:
        from_attributes = True


class ArchiveSessionRequest(BaseModel):
    expected_version: int = Field(ge=0)
    reason: str = Field(min_length=3, max_length=500)

    @field_validator("reason")
    @classmethod
    def clean_archive_reason(cls, value: str) -> str:
        if len(value.strip()) < 3:
            raise ValueError("A reason is required")
        return value.strip()


class SessionScheduleRequest(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    weekdays: list[int] = Field(min_length=1, max_length=7)
    start_date: date
    end_date: date | None = None
    timezone: str = Field(default="Africa/Cairo", max_length=64)
    membership_mode: Literal["all", "categories", "students"] = "all"
    member_ids: list[int] = Field(default_factory=list, max_length=1000)
    is_active: bool = True
    expected_version: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def validate_schedule(self):
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        if any(day < 0 or day > 6 for day in self.weekdays) or len(set(self.weekdays)) != len(self.weekdays):
            raise ValueError("Select unique weekdays from 0 (Sunday) to 6 (Saturday)")
        if self.end_date and self.end_date < self.start_date:
            raise ValueError("End date must follow start date")
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Invalid timezone")
        if self.membership_mode != "all" and not self.member_ids:
            raise ValueError("Select at least one category or student")
        if self.membership_mode == "all" and self.member_ids:
            raise ValueError("All-student schedules must not specify member IDs")
        self.member_ids = sorted(set(self.member_ids))
        self.name = (self.name or "").strip() or None
        return self


class SkipOccurrenceRequest(BaseModel):
    date: date
    expected_version: int = Field(ge=1)
