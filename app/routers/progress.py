import json
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.quran_data import ayahs_to_end, lines_to_end, next_ayah, next_reverse_ayah, pages_to_end, reverse_to_end
from app.time import utcnow
from app.models import (
    Attendance,
    AuditLog,
    QuranProgressEntry,
    QuranProgressRevision,
    QuranRangeType,
    Session,
    Sheikh,
    Student,
    StudentGoal,
    StudentGoalStatus,
    StudentQuranPlan,
    User,
    WardIncrementUnit,
    progress_category_options,
)
from app.routers.auth import TenantContext, attendance_student_scope_clause, require_permission, student_scope_clause
from app.schemas import (
    QuranProgressItem,
    CreateStudentGoalRequest,
    QuranProgressBatchRequest,
    StudentQuranPlansRequest,
    UpdateStudentGoalRequest,
)

router = APIRouter(tags=["quran-progress"])


def category_key(category: str) -> str:
    return category.value if hasattr(category, "value") else category


def ensure_enabled(context: TenantContext) -> None:
    if not context.tahfiz.progress_tracking_enabled:
        raise HTTPException(
            status_code=409,
            detail={"code": "progress_tracking_disabled", "reason": "Qur'an progress tracking is disabled"},
        )


def should_advance_plan(plan: StudentQuranPlan | None, session_date: date, existing: QuranProgressEntry | None) -> bool:
    return plan is not None and existing is None and plan.completed_at is None


def progress_starts_at_plan(plan: StudentQuranPlan, item) -> bool:
    if item.direction != (plan.direction or "forward"):
        return False
    if plan.increment_unit == WardIncrementUnit.pages:
        return item.range_type == QuranRangeType.page.value and item.from_page == plan.next_page
    return (
        item.range_type == QuranRangeType.surah_ayah.value
        and item.from_surah == plan.next_surah
        and item.from_ayah == plan.next_ayah
    )


def advance_plan_cursor(plan, session: Session, item: QuranProgressItem, existing):
    if should_advance_plan(plan, session.date, existing) and progress_starts_at_plan(plan, item):
        if plan.increment_unit == WardIncrementUnit.pages:
            if QuranRangeType(item.range_type) != QuranRangeType.page or item.to_page is None:
                raise HTTPException(status_code=409, detail="This student's plan must be recorded by page")
            if (item.to_page <= 1 if plan.direction == "backward" else item.to_page >= 604):
                plan.completed_at = utcnow()
            else:
                plan.next_page = item.to_page + (-1 if plan.direction == "backward" else 1)
        else:
            if QuranRangeType(item.range_type) != QuranRangeType.surah_ayah or item.to_surah is None or item.to_ayah is None:
                raise HTTPException(status_code=409, detail="This student's plan must be recorded by surah and ayah")
            next_point = next_reverse_ayah(item.to_surah, item.to_ayah) if plan.direction == "backward" else (
                None if item.to_surah == 114 and item.to_ayah == 6 else next_ayah(item.to_surah, item.to_ayah)
            )
            if next_point is None:
                plan.completed_at = utcnow()
            else:
                plan.next_surah, plan.next_ayah = next_point
        plan.last_advanced_session_id = session.id
        plan.last_advanced_on = session.date
        plan.updated_at = utcnow()


def serialize_entry(entry: QuranProgressEntry, session_date: date | None = None) -> dict:
    return {
        "id": entry.id,
        "session_id": entry.session_id,
        "student_id": entry.student_id,
        "sheikh_id": entry.sheikh_id,
        "recorded_by_id": entry.recorded_by_id,
        "category": category_key(entry.category),
        "range_type": entry.range_type.value,
        "direction": entry.direction or "forward",
        "from_surah": entry.from_surah,
        "from_ayah": entry.from_ayah,
        "to_surah": entry.to_surah,
        "to_ayah": entry.to_ayah,
        "from_page": entry.from_page,
        "to_page": entry.to_page,
        "quality_score": entry.quality_score,
        "mistakes": entry.mistakes,
        "notes": entry.notes,
        "next_assignment": entry.next_assignment,
        "created_at": entry.created_at.isoformat(),
        "updated_at": entry.updated_at.isoformat(),
        "session_date": session_date.isoformat() if session_date else None,
    }


def progress_snapshot(entry_or_item) -> dict:
    range_type = entry_or_item.range_type
    return {
        "range_type": range_type.value if hasattr(range_type, "value") else range_type,
        "direction": getattr(entry_or_item, "direction", None) or "forward",
        "from_surah": entry_or_item.from_surah,
        "from_ayah": entry_or_item.from_ayah,
        "to_surah": entry_or_item.to_surah,
        "to_ayah": entry_or_item.to_ayah,
        "from_page": entry_or_item.from_page,
        "to_page": entry_or_item.to_page,
        "quality_score": entry_or_item.quality_score,
        "mistakes": entry_or_item.mistakes,
        "notes": entry_or_item.notes,
        "next_assignment": entry_or_item.next_assignment,
    }


def serialize_goal(goal: StudentGoal) -> dict:
    return {
        "id": goal.id,
        "student_id": goal.student_id,
        "range_type": goal.range_type.value,
        "from_surah": goal.from_surah,
        "from_ayah": goal.from_ayah,
        "to_surah": goal.to_surah,
        "to_ayah": goal.to_ayah,
        "from_page": goal.from_page,
        "to_page": goal.to_page,
        "target_date": goal.target_date.isoformat() if goal.target_date else None,
        "notes": goal.notes,
        "status": goal.status.value,
        "completed_at": goal.completed_at.isoformat() if goal.completed_at else None,
        "created_at": goal.created_at.isoformat(),
        "updated_at": goal.updated_at.isoformat(),
    }


def serialize_plan(plan: StudentQuranPlan) -> dict:
    return {
        "id": plan.id,
        "student_id": plan.student_id,
        "category": category_key(plan.category),
        "increment_unit": plan.increment_unit.value,
        "increment_amount": plan.increment_amount,
        "direction": plan.direction or "forward",
        "next_surah": plan.next_surah,
        "next_ayah": plan.next_ayah,
        "next_page": plan.next_page,
        "completed_at": plan.completed_at.isoformat() if plan.completed_at else None,
        "updated_at": plan.updated_at.isoformat(),
    }


def plan_suggestion(plan: StudentQuranPlan) -> dict:
    backward = plan.direction == "backward"
    suggestion = {
        "direction": plan.direction or "forward",
        "student_id": plan.student_id,
        "category": category_key(plan.category),
        "quality_score": 0,
        "mistakes": 0,
        "notes": None,
        "next_assignment": None,
    }
    if plan.increment_unit == WardIncrementUnit.pages:
        start_page = plan.next_page or 1
        return {
            **suggestion,
            "range_type": QuranRangeType.page.value,
            "from_surah": None,
            "from_ayah": None,
            "to_surah": None,
            "to_ayah": None,
            "from_page": start_page,
            "to_page": max(1, start_page - plan.increment_amount + 1) if backward else pages_to_end(start_page, plan.increment_amount),
        }
    start_surah, start_ayah = plan.next_surah or 1, plan.next_ayah or 1
    lines_per_unit = {
        WardIncrementUnit.juz: 300,
        WardIncrementUnit.hizb: 150,
        WardIncrementUnit.quarter: 38,
        WardIncrementUnit.half_page: 8,
    }
    end_surah, end_ayah = reverse_to_end(start_surah, start_ayah, plan.increment_amount, plan.increment_unit.value) if backward else (
        lines_to_end(
            start_surah,
            start_ayah,
            plan.increment_amount * lines_per_unit.get(plan.increment_unit, 1),
        )
        if plan.increment_unit != WardIncrementUnit.ayahs
        else ayahs_to_end(start_surah, start_ayah, plan.increment_amount)
    )
    return {
        **suggestion,
        "range_type": QuranRangeType.surah_ayah.value,
        "from_surah": start_surah,
        "from_ayah": start_ayah,
        "to_surah": end_surah,
        "to_ayah": end_ayah,
        "from_page": None,
        "to_page": None,
    }


@router.get("/students/{student_id}/quran-plans")
async def student_quran_plans(
    student_id: int,
    db: AsyncSession = Depends(get_db),
    context: TenantContext = Depends(require_permission("halaqat.view", "students.view", any_of=True)),
):
    ensure_enabled(context)
    student = await db.scalar(select(Student).where(
        Student.id == student_id,
        student_scope_clause(context),
    ))
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")
    plans = (await db.execute(
        select(StudentQuranPlan)
        .where(
            StudentQuranPlan.student_id == student_id,
            StudentQuranPlan.tahfiz_id == context.tahfiz_id,
        )
        .order_by(StudentQuranPlan.category)
    )).scalars().all()
    return {
        "plans": [serialize_plan(plan) for plan in plans],
        "student_enabled": student.quran_progress_enabled,
        "categories": progress_category_options(context.tahfiz),
    }


@router.put("/students/{student_id}/quran-plans")
async def update_student_quran_plans(
    student_id: int,
    body: StudentQuranPlansRequest,
    db: AsyncSession = Depends(get_db),
    context: TenantContext = Depends(require_permission("students.manage")),
):
    ensure_enabled(context)
    student = await db.scalar(select(Student).where(
        Student.id == student_id,
        Student.tahfiz_id == context.tahfiz_id,
    ))
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")
    if not student.quran_progress_enabled:
        raise HTTPException(status_code=409, detail={"code": "student_progress_disabled"})
    enabled_categories = set(progress_category_options(context.tahfiz))
    if any(item.category not in enabled_categories for item in body.plans):
        raise HTTPException(status_code=422, detail={"code": "progress_category_disabled"})
    existing = (await db.execute(select(StudentQuranPlan).where(
        StudentQuranPlan.student_id == student_id,
        StudentQuranPlan.tahfiz_id == context.tahfiz_id,
    ))).scalars().all()
    existing_by_category = {category_key(plan.category): plan for plan in existing}
    requested_categories = {item.category for item in body.plans}

    for plan in existing:
        if category_key(plan.category) not in requested_categories:
            await db.delete(plan)
    saved: list[StudentQuranPlan] = []
    for item in body.plans:
        plan = existing_by_category.get(item.category)
        if plan is None:
            plan = StudentQuranPlan(
                tahfiz_id=context.tahfiz_id,
                student_id=student_id,
                category=item.category,
            )
            db.add(plan)
        plan.increment_unit = WardIncrementUnit(item.increment_unit)
        plan.increment_amount = item.increment_amount
        plan.direction = item.direction
        plan.next_surah = item.next_surah if item.increment_unit != "pages" else None
        plan.next_ayah = item.next_ayah if item.increment_unit != "pages" else None
        plan.next_page = item.next_page if item.increment_unit == "pages" else None
        plan.completed_at = None
        plan.updated_at = utcnow()
        try:
            plan_suggestion(plan)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        saved.append(plan)

    db.add(AuditLog(
        actor_user_id=context.user.id,
        tahfiz_id=context.tahfiz_id,
        action="student.quran_plans_updated",
        details=json.dumps({
            "student_id": student_id,
            "plans": [
                {
                    "category": item.category,
                    "increment_unit": item.increment_unit,
                    "increment_amount": item.increment_amount,
                    "direction": item.direction,
                }
                for item in body.plans
            ],
        }, ensure_ascii=False, sort_keys=True),
    ))
    await db.commit()
    for plan in saved:
        await db.refresh(plan)
    return {"plans": [serialize_plan(plan) for plan in saved]}


@router.get("/sessions/{session_id}/progress")
async def session_progress(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    context: TenantContext = Depends(require_permission("halaqat.view")),
):
    session = await db.scalar(select(Session).where(
        Session.id == session_id,
        Session.tahfiz_id == context.tahfiz_id,
    ))
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if not context.tahfiz.progress_tracking_enabled or not session.quran_progress_enabled:
        return {
            "enabled": False,
            "entries": [],
            "previous_entries": [],
            "suggested_entries": [],
            "categories": progress_category_options(context.tahfiz),
        }
    entries = (await db.execute(
        select(QuranProgressEntry)
        .join(Student, Student.id == QuranProgressEntry.student_id)
        .where(
            QuranProgressEntry.session_id == session_id,
            QuranProgressEntry.tahfiz_id == context.tahfiz_id,
            attendance_student_scope_clause(context),
        )
        .order_by(QuranProgressEntry.student_id, QuranProgressEntry.category)
    )).scalars().all()
    ranked_previous = (
        select(
            QuranProgressEntry.id.label("entry_id"),
            func.row_number().over(
                partition_by=(QuranProgressEntry.student_id, QuranProgressEntry.category),
                order_by=(Session.date.desc(), Session.id.desc(), QuranProgressEntry.updated_at.desc()),
            ).label("row_number"),
        )
        .join(Session, Session.id == QuranProgressEntry.session_id)
        .join(Student, Student.id == QuranProgressEntry.student_id)
        .where(
            QuranProgressEntry.tahfiz_id == context.tahfiz_id,
            attendance_student_scope_clause(context),
            or_(
                Session.date < session.date,
                and_(Session.date == session.date, Session.id < session.id),
            ),
        )
        .subquery()
    )
    previous_rows = (await db.execute(
        select(QuranProgressEntry).where(
            QuranProgressEntry.id.in_(
                select(ranked_previous.c.entry_id).where(ranked_previous.c.row_number == 1)
            )
        )
    )).scalars().all()
    enabled_categories = progress_category_options(context.tahfiz)
    plans = (await db.execute(
        select(StudentQuranPlan)
        .join(Student, Student.id == StudentQuranPlan.student_id)
        .where(
            StudentQuranPlan.tahfiz_id == context.tahfiz_id,
            StudentQuranPlan.category.in_(enabled_categories),
            StudentQuranPlan.completed_at.is_(None),
            Student.quran_progress_enabled.is_(True),
            attendance_student_scope_clause(context),
        )
        .order_by(StudentQuranPlan.student_id, StudentQuranPlan.category)
    )).scalars().all()
    return {
        "enabled": True,
        "entries": [serialize_entry(entry) for entry in entries],
        "previous_entries": [serialize_entry(entry) for entry in previous_rows],
        "suggested_entries": [plan_suggestion(plan) for plan in plans],
        "categories": enabled_categories,
    }


@router.post("/sessions/{session_id}/progress/batch")
async def save_session_progress(
    session_id: int,
    body: QuranProgressBatchRequest,
    db: AsyncSession = Depends(get_db),
    context: TenantContext = Depends(require_permission("halaqat.record")),
):
    ensure_enabled(context)
    session = await db.scalar(select(Session).where(
        Session.id == session_id,
        Session.tahfiz_id == context.tahfiz_id,
    ))
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if not session.quran_progress_enabled:
        raise HTTPException(
            status_code=409,
            detail={"code": "session_progress_disabled", "reason": "Qur'an progress is disabled for this session"},
        )
    if session.archived_at:
        raise HTTPException(status_code=409, detail={"code":"session_archived"})
    if session.is_confirmed:
        raise HTTPException(status_code=409, detail="Confirmed sessions are locked")

    student_ids = {item.student_id for item in [*body.updates, *body.deletions]}
    valid_students = set((await db.execute(select(Student.id).where(
        Student.id.in_(student_ids),
        Student.quran_progress_enabled.is_(True),
        attendance_student_scope_clause(context),
    ))).scalars().all())
    if valid_students != student_ids:
        raise HTTPException(status_code=404, detail="One or more students were not found")
    if session.explicit_membership:
        member_ids = set((await db.execute(select(Attendance.student_id).where(
            Attendance.session_id == session_id,
            Attendance.tahfiz_id == context.tahfiz_id,
            Attendance.student_id.in_(student_ids),
        ))).scalars().all())
        if member_ids != student_ids:
            raise HTTPException(status_code=404, detail="One or more students are not members of this session")

    sheikh_ids = {item.sheikh_id for item in body.updates if item.sheikh_id is not None}
    if sheikh_ids:
        if context.restricts_attendance_students and sheikh_ids != {context.sheikh_id}:
            raise HTTPException(status_code=404, detail="One or more sheikhs were not found")
        valid_sheikhs = set((await db.execute(select(Sheikh.id).where(
            Sheikh.id.in_(sheikh_ids),
            Sheikh.tahfiz_id == context.tahfiz_id,
        ))).scalars().all())
        if valid_sheikhs != sheikh_ids:
            raise HTTPException(status_code=404, detail="One or more sheikhs were not found")

    existing_entries = (await db.execute(select(QuranProgressEntry).where(
        QuranProgressEntry.session_id == session_id,
        QuranProgressEntry.student_id.in_(student_ids),
        QuranProgressEntry.tahfiz_id == context.tahfiz_id,
    ))).scalars().all()
    existing_by_key = {
        (entry.student_id, category_key(entry.category)): entry
        for entry in existing_entries
    }
    plans = (await db.execute(select(StudentQuranPlan).where(
        StudentQuranPlan.student_id.in_(student_ids),
        StudentQuranPlan.tahfiz_id == context.tahfiz_id,
    ))).scalars().all()
    plans_by_key = {(plan.student_id, category_key(plan.category)): plan for plan in plans}
    enabled_categories = set(progress_category_options(context.tahfiz))
    changed_records: list[dict] = []
    for item in body.updates:
        try:
            category = item.category
            range_type = QuranRangeType(item.range_type)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid progress category or range type")
        if category != "test" and category not in enabled_categories:
            raise HTTPException(status_code=422, detail={"code": "progress_category_disabled"})
        values = {
            "tahfiz_id": context.tahfiz_id,
            "session_id": session_id,
            "student_id": item.student_id,
            "sheikh_id": item.sheikh_id,
            "recorded_by_id": context.user.id,
            "category": category,
            "range_type": range_type,
            "direction": item.direction,
            "from_surah": item.from_surah,
            "from_ayah": item.from_ayah,
            "to_surah": item.to_surah,
            "to_ayah": item.to_ayah,
            "from_page": item.from_page,
            "to_page": item.to_page,
            "quality_score": item.quality_score,
            "mistakes": item.mistakes,
            "notes": item.notes,
            "next_assignment": item.next_assignment,
            "updated_at": utcnow(),
        }
        existing = existing_by_key.get((item.student_id, category))
        before = progress_snapshot(existing) if existing else None
        after = progress_snapshot(item)
        if existing and before != after:
            db.add(QuranProgressRevision(
                tahfiz_id=context.tahfiz_id,
                progress_entry_id=existing.id,
                session_id=session_id,
                student_id=item.student_id,
                category=category,
                editor_user_id=context.user.id,
                before_json=json.dumps(before, ensure_ascii=False, sort_keys=True),
                after_json=json.dumps(after, ensure_ascii=False, sort_keys=True),
            ))
            changed_records.append({
                "entry_id": existing.id,
                "student_id": item.student_id,
                "category": category,
                "before": before,
                "after": after,
            })
        statement = sqlite_insert(QuranProgressEntry).values(**values)
        statement = statement.on_conflict_do_update(
            index_elements=["session_id", "student_id", "category"],
            set_={
                **{key: value for key, value in values.items() if key not in {"session_id", "student_id", "category"}},
                "revision": QuranProgressEntry.revision + 1,
            },
        )
        await db.execute(statement)
        plan = plans_by_key.get((item.student_id, category))
        advance_plan_cursor(plan, session, item, existing)

    deleted_records = []
    for item in body.deletions:
        existing = existing_by_key.get((item.student_id, item.category))
        if existing is None:
            continue
        revisions = (await db.execute(select(QuranProgressRevision).where(
            QuranProgressRevision.progress_entry_id == existing.id,
            QuranProgressRevision.tahfiz_id == context.tahfiz_id,
        ))).scalars().all()
        # Preserve the entry and its revision history in the deletion audit.
        deleted_records.append({
            "entry_id": existing.id,
            "student_id": item.student_id,
            "category": item.category,
            "before": progress_snapshot(existing),
            "revisions": [{
                "editor_user_id": revision.editor_user_id,
                "before": json.loads(revision.before_json),
                "after": json.loads(revision.after_json),
                "created_at": revision.created_at.isoformat(),
            } for revision in revisions],
        })
        await db.execute(delete(QuranProgressRevision).where(
            QuranProgressRevision.progress_entry_id == existing.id,
            QuranProgressRevision.tahfiz_id == context.tahfiz_id,
        ))
        await db.execute(delete(QuranProgressEntry).where(
            QuranProgressEntry.id == existing.id,
            QuranProgressEntry.tahfiz_id == context.tahfiz_id,
        ))

    db.add(AuditLog(
        actor_user_id=context.user.id,
        tahfiz_id=context.tahfiz_id,
        action="quran_progress.batch_updated",
        details=json.dumps({
            "session_id": session_id,
            "records": len(body.updates),
            "changed": changed_records,
            "deleted": deleted_records,
        }, ensure_ascii=False, sort_keys=True),
    ))
    await db.commit()
    return {"session_id": session_id, "saved": len(body.updates)}


@router.get("/students/{student_id}/progress")
async def student_progress(
    student_id: int,
    db: AsyncSession = Depends(get_db),
    context: TenantContext = Depends(require_permission("halaqat.view", "students.view", any_of=True)),
):
    if not context.tahfiz.progress_tracking_enabled:
        return {"enabled": False, "entries": [], "goals": [], "average_quality": 0, "trend": [], "revisions": []}
    student = await db.scalar(select(Student.id).where(
        Student.id == student_id,
        student_scope_clause(context),
    ))
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")
    entries = (await db.execute(
        select(QuranProgressEntry)
        .join(Session, Session.id == QuranProgressEntry.session_id)
        .where(
            QuranProgressEntry.student_id == student_id,
            QuranProgressEntry.tahfiz_id == context.tahfiz_id,
        )
        .order_by(Session.date.desc(), QuranProgressEntry.category)
    )).scalars().all()
    session_ids = {entry.session_id for entry in entries}
    session_dates = dict((await db.execute(
        select(Session.id, Session.date).where(
            Session.id.in_(session_ids),
            Session.tahfiz_id == context.tahfiz_id,
        )
    )).all()) if session_ids else {}
    goals = (await db.execute(
        select(StudentGoal)
        .where(StudentGoal.student_id == student_id, StudentGoal.tahfiz_id == context.tahfiz_id)
        .order_by(StudentGoal.created_at.desc())
    )).scalars().all()
    revisions = (await db.execute(
        select(QuranProgressRevision, User.username)
        .join(User, User.id == QuranProgressRevision.editor_user_id)
        .where(
            QuranProgressRevision.student_id == student_id,
            QuranProgressRevision.tahfiz_id == context.tahfiz_id,
        )
        .order_by(QuranProgressRevision.created_at.desc())
        .limit(50)
    )).all()
    average = round(sum(entry.quality_score for entry in entries) / len(entries), 1) if entries else 0
    return {
        "enabled": True,
        "entries": [serialize_entry(entry, session_dates.get(entry.session_id)) for entry in entries],
        "goals": [serialize_goal(goal) for goal in goals],
        "average_quality": average,
        "trend": [
            {
                "entry_id": entry.id,
                "session_date": session_dates[entry.session_id].isoformat(),
                "category": category_key(entry.category),
                "quality_score": entry.quality_score,
                "mistakes": entry.mistakes,
            }
            for entry in reversed(entries[:12])
            if entry.session_id in session_dates
        ],
        "revisions": [
            {
                "id": revision.id,
                "progress_entry_id": revision.progress_entry_id,
                "session_id": revision.session_id,
                "category": category_key(revision.category),
                "editor_user_id": revision.editor_user_id,
                "editor_username": username,
                "before": json.loads(revision.before_json),
                "after": json.loads(revision.after_json),
                "created_at": revision.created_at.isoformat(),
            }
            for revision, username in revisions
        ],
    }


@router.post("/students/{student_id}/goals")
async def create_student_goal(
    student_id: int,
    body: CreateStudentGoalRequest,
    db: AsyncSession = Depends(get_db),
    context: TenantContext = Depends(require_permission("halaqat.record")),
):
    ensure_enabled(context)
    student = await db.scalar(select(Student.id).where(
        Student.id == student_id,
        student_scope_clause(context),
    ))
    if not student:
        raise HTTPException(status_code=404, detail="Student not found")
    goal = StudentGoal(
        tahfiz_id=context.tahfiz_id,
        student_id=student_id,
        range_type=QuranRangeType(body.range_type),
        from_surah=body.from_surah,
        from_ayah=body.from_ayah,
        to_surah=body.to_surah,
        to_ayah=body.to_ayah,
        from_page=body.from_page,
        to_page=body.to_page,
        target_date=body.target_date,
        notes=body.notes,
        created_by_id=context.user.id,
    )
    db.add(goal)
    await db.commit()
    await db.refresh(goal)
    return serialize_goal(goal)


@router.put("/students/{student_id}/goals/{goal_id}")
async def update_student_goal(
    student_id: int,
    goal_id: int,
    body: UpdateStudentGoalRequest,
    db: AsyncSession = Depends(get_db),
    context: TenantContext = Depends(require_permission("halaqat.record")),
):
    ensure_enabled(context)
    if not await db.scalar(select(Student.id).where(
        Student.id == student_id,
        student_scope_clause(context),
    )):
        raise HTTPException(status_code=404, detail="Goal not found")
    goal = await db.scalar(select(StudentGoal).where(
        StudentGoal.id == goal_id,
        StudentGoal.student_id == student_id,
        StudentGoal.tahfiz_id == context.tahfiz_id,
    ))
    if not goal:
        raise HTTPException(status_code=404, detail="Goal not found")
    if "target_date" in body.model_fields_set:
        goal.target_date = body.target_date
    if "notes" in body.model_fields_set:
        goal.notes = body.notes
    if body.status is not None:
        try:
            goal.status = StudentGoalStatus(body.status)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid goal status")
        goal.completed_at = utcnow() if goal.status == StudentGoalStatus.completed else None
    await db.commit()
    return serialize_goal(goal)


@router.get("/reports/quran-progress")
async def progress_report(
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    sheikh_id: int | None = None,
    db: AsyncSession = Depends(get_db),
    context: TenantContext = Depends(require_permission("reports.view")),
):
    if not context.tahfiz.progress_tracking_enabled:
        return {"enabled": False, "students": [], "category_totals": {}}
    student_query = (
        select(
            QuranProgressEntry.student_id,
            Student.name,
            func.count(QuranProgressEntry.id),
            func.avg(QuranProgressEntry.quality_score),
            func.sum(QuranProgressEntry.mistakes),
        )
        .join(Student, Student.id == QuranProgressEntry.student_id)
        .join(Session, Session.id == QuranProgressEntry.session_id)
        .where(QuranProgressEntry.tahfiz_id == context.tahfiz_id)
        .where(student_scope_clause(context))
        .group_by(QuranProgressEntry.student_id, Student.name)
        .order_by(Student.name)
    )
    category_query = (
        select(QuranProgressEntry.category, func.count(QuranProgressEntry.id))
        .join(Session, Session.id == QuranProgressEntry.session_id)
        .where(QuranProgressEntry.tahfiz_id == context.tahfiz_id)
        .join(Student, Student.id == QuranProgressEntry.student_id)
        .where(student_scope_clause(context))
        .group_by(QuranProgressEntry.category)
    )
    if date_from:
        student_query = student_query.where(Session.date >= date_from)
        category_query = category_query.where(Session.date >= date_from)
    if date_to:
        student_query = student_query.where(Session.date <= date_to)
        category_query = category_query.where(Session.date <= date_to)
    latest_query = (
        select(QuranProgressEntry, Session.date)
        .join(Session, Session.id == QuranProgressEntry.session_id)
        .where(QuranProgressEntry.tahfiz_id == context.tahfiz_id)
        .join(Student, Student.id == QuranProgressEntry.student_id)
        .where(student_scope_clause(context))
        .order_by(Session.date.desc(), QuranProgressEntry.updated_at.desc())
    )
    if date_from:
        latest_query = latest_query.where(Session.date >= date_from)
    if date_to:
        latest_query = latest_query.where(Session.date <= date_to)
    if sheikh_id is not None:
        student_query = student_query.where(Student.sheikh_id == sheikh_id)
        category_query = category_query.where(Student.sheikh_id == sheikh_id)
        latest_query = latest_query.where(Student.sheikh_id == sheikh_id)
    rows = (await db.execute(student_query)).all()
    category_rows = (await db.execute(category_query)).all()
    latest_by_student: dict[int, dict] = {}
    for entry, session_date in (await db.execute(latest_query)).all():
        latest_by_student.setdefault(entry.student_id, serialize_entry(entry, session_date))
    return {
        "enabled": True,
        "students": [
            {
                "student_id": student_id,
                "student_name": name,
                "entries": count,
                "average_quality": round(float(average or 0), 1),
                "mistakes": mistakes or 0,
                "latest_entry": latest_by_student.get(student_id),
            }
            for student_id, name, count, average, mistakes in rows
        ],
        "category_totals": {category_key(category): count for category, count in category_rows},
    }
