from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.attendance_streaks import attendance_status_streak, threshold_alert_after_change
from app.database import get_db
from app.time import utcnow
from app.models import Attendance, AttendanceBatchOperation, AuditLog, Session, Sheikh, Student, StudentStatus, attendance_status_options
from app.routers.auth import TenantContext, attendance_student_scope_clause, require_permission
from app.schemas import AttendanceBatchRequest, UpdateAttendanceRequest, UpsertAttendanceRequest

router = APIRouter(prefix="/attendance", tags=["attendance"])


@router.patch("/{attendance_id}")
async def update_attendance(
    attendance_id: int,
    body: UpdateAttendanceRequest,
    db: AsyncSession = Depends(get_db),
    context: TenantContext = Depends(require_permission("halaqat.record")),
):
    if context.restricts_attendance_students and body.sheikh_id is not None and body.sheikh_id != context.sheikh_id:
        raise HTTPException(status_code=404, detail="Sheikh not found")
    if body.sheikh_id is not None:
        sheikh = await db.scalar(select(Sheikh).where(
            Sheikh.id == body.sheikh_id,
            Sheikh.tahfiz_id == context.tahfiz_id,
        ))
        if not sheikh:
            raise HTTPException(status_code=404, detail="Sheikh not found")

    result = await db.execute(select(Attendance).where(
        Attendance.id == attendance_id,
        Attendance.tahfiz_id == context.tahfiz_id,
    ))
    attendance = result.scalar_one_or_none()
    if not attendance:
        raise HTTPException(status_code=404, detail="Attendance record not found")
    if not await db.scalar(select(Student.id).where(
        Student.id == attendance.student_id,
        attendance_student_scope_clause(context),
    )):
        raise HTTPException(status_code=404, detail="Attendance record not found")
    allowed_statuses = attendance_status_options(context.tahfiz)
    if body.status not in allowed_statuses and body.status != attendance.status:
        raise HTTPException(status_code=400, detail=f"Invalid status. Must be one of: {allowed_statuses}")
    session = await db.scalar(select(Session).where(
        Session.id == attendance.session_id,
        Session.tahfiz_id == context.tahfiz_id,
    ))
    if not session or session.archived_at or session.is_confirmed:
        raise HTTPException(status_code=409, detail="Confirmed sessions are locked")

    previous_streak = await attendance_status_streak(db, context.tahfiz, attendance.student_id)
    attendance.status = body.status
    if body.notes is not None:
        attendance.notes = body.notes
    if body.sheikh_id is not None:
        attendance.sheikh_id = body.sheikh_id
    attendance.revision += 1
    attendance.updated_at = utcnow()
    session.version += 1
    await db.flush()
    alert = await threshold_alert_after_change(
        db,
        context.tahfiz,
        attendance.student_id,
        previous_streak,
    )
    await db.commit()
    return {
        "id": attendance.id,
        "status": attendance.status,
        "notes": attendance.notes,
        "sheikh_id": attendance.sheikh_id,
        "version": session.version,
        "threshold_alerts": [alert.as_dict()] if alert else [],
    }


@router.post("/upsert")
async def upsert_attendance(
    body: UpsertAttendanceRequest,
    db: AsyncSession = Depends(get_db),
    context: TenantContext = Depends(require_permission("halaqat.record")),
):
    if context.restricts_attendance_students and body.sheikh_id is not None and body.sheikh_id != context.sheikh_id:
        raise HTTPException(status_code=404, detail="Sheikh not found")
    if body.sheikh_id is not None:
        sheikh = await db.scalar(select(Sheikh).where(
            Sheikh.id == body.sheikh_id,
            Sheikh.tahfiz_id == context.tahfiz_id,
        ))
        if not sheikh:
            raise HTTPException(status_code=404, detail="Sheikh not found")

    session = await db.scalar(select(Session).where(
        Session.id == body.session_id,
        Session.tahfiz_id == context.tahfiz_id,
    ))
    student = await db.scalar(select(Student).where(
        Student.id == body.student_id,
        attendance_student_scope_clause(context),
    ))
    if not session or not student:
        raise HTTPException(status_code=404, detail="Session or student not found")
    if session.archived_at:
        raise HTTPException(status_code=409, detail={"code":"session_archived"})
    if session.is_confirmed:
        raise HTTPException(status_code=409, detail="Confirmed sessions are locked")

    result = await db.execute(
        select(Attendance).where(
            Attendance.session_id == body.session_id,
            Attendance.student_id == body.student_id,
            Attendance.tahfiz_id == context.tahfiz_id,
        )
    )
    attendance = result.scalar_one_or_none()

    allowed_statuses = attendance_status_options(context.tahfiz)
    if body.status not in allowed_statuses and (not attendance or body.status != attendance.status):
        raise HTTPException(status_code=400, detail=f"Invalid status. Must be one of: {allowed_statuses}")

    previous_streak = await attendance_status_streak(db, context.tahfiz, student.id)
    if attendance:
        attendance.status = body.status
        if body.notes is not None:
            attendance.notes = body.notes
        if body.sheikh_id is not None:
            attendance.sheikh_id = body.sheikh_id
        attendance.revision += 1
        attendance.updated_at = utcnow()
    else:
        attendance = Attendance(
            session_id=body.session_id,
            student_id=body.student_id,
            tahfiz_id=context.tahfiz_id,
            status=body.status,
            notes=body.notes,
            sheikh_id=body.sheikh_id,
        )
        db.add(attendance)

    session.version += 1
    await db.flush()
    alert = await threshold_alert_after_change(
        db,
        context.tahfiz,
        student.id,
        previous_streak,
        student.name,
    )
    await db.commit()
    await db.refresh(attendance)
    return {
        "id": attendance.id,
        "status": attendance.status,
        "notes": attendance.notes,
        "session_id": attendance.session_id,
        "student_id": attendance.student_id,
        "sheikh_id": attendance.sheikh_id,
        "version": session.version,
        "threshold_alerts": [alert.as_dict()] if alert else [],
    }


@router.post("/batch")
async def batch_attendance(
    body: AttendanceBatchRequest,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=100),
    db: AsyncSession = Depends(get_db),
    context: TenantContext = Depends(require_permission("halaqat.record")),
):
    existing_operation = await db.scalar(select(AttendanceBatchOperation).where(
        AttendanceBatchOperation.tahfiz_id == context.tahfiz_id,
        AttendanceBatchOperation.idempotency_key == idempotency_key,
    ))
    if existing_operation:
        if existing_operation.session_id != body.session_id:
            raise HTTPException(status_code=409, detail="Idempotency key was used for another session")
        return {
            "session_id": existing_operation.session_id,
            "version": existing_operation.resulting_version,
            "saved": len(body.updates),
            "replayed": True,
            "threshold_alerts": [],
        }

    session = await db.scalar(select(Session).where(
        Session.id == body.session_id,
        Session.tahfiz_id == context.tahfiz_id,
    ))
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if session.archived_at:
        raise HTTPException(status_code=409, detail={"code":"session_archived"})
    if session.is_confirmed:
        raise HTTPException(status_code=409, detail="Confirmed sessions are locked")
    if body.expected_version is not None and body.expected_version != session.version:
        raise HTTPException(
            status_code=409,
            detail={"code": "session_version_conflict", "current_version": session.version},
        )

    student_ids = {item.student_id for item in body.updates}
    valid_student_ids = set((await db.execute(
        select(Student.id).where(
            Student.id.in_(student_ids),
            attendance_student_scope_clause(context),
        )
    )).scalars().all())
    if valid_student_ids != student_ids:
        raise HTTPException(status_code=404, detail="One or more students were not found")
    if session.explicit_membership:
        member_ids = set((await db.execute(select(Attendance.student_id).where(
            Attendance.session_id == body.session_id,
            Attendance.tahfiz_id == context.tahfiz_id,
            Attendance.student_id.in_(student_ids),
        ))).scalars().all())
        extra_ids = student_ids - member_ids
        if extra_ids:
            allowed_extra = set((await db.execute(
                select(Student.id).where(
                    Student.id.in_(extra_ids),
                    Student.tahfiz_id == context.tahfiz_id,
                    Student.status == StudentStatus.not_enrolled,
                    attendance_student_scope_clause(context),
                )
            )).scalars().all())
            if extra_ids != allowed_extra:
                raise HTTPException(status_code=404, detail="One or more students are not members of this session")

    sheikh_ids = {item.sheikh_id for item in body.updates if item.sheikh_id is not None}
    if sheikh_ids:
        if context.restricts_attendance_students and sheikh_ids != {context.sheikh_id}:
            raise HTTPException(status_code=404, detail="One or more sheikhs were not found")
        valid_sheikh_ids = set((await db.execute(
            select(Sheikh.id).where(
                Sheikh.id.in_(sheikh_ids),
                Sheikh.tahfiz_id == context.tahfiz_id,
            )
        )).scalars().all())
        if valid_sheikh_ids != sheikh_ids:
            raise HTTPException(status_code=404, detail="One or more sheikhs were not found")

    version_update = (
        update(Session)
        .where(
            Session.id == session.id,
            Session.tahfiz_id == context.tahfiz_id,
            Session.is_confirmed == False,
            Session.archived_at.is_(None),
        )
        .values(version=Session.version + 1)
        .returning(Session.version)
    )
    if body.expected_version is not None:
        version_update = version_update.where(Session.version == body.expected_version)
    resulting_version = await db.scalar(version_update)
    if resulting_version is None:
        current_version = await db.scalar(select(Session.version).where(
            Session.id == body.session_id,
            Session.tahfiz_id == context.tahfiz_id,
        ))
        raise HTTPException(
            status_code=409,
            detail={"code": "session_version_conflict", "current_version": current_version},
        )

    existing_statuses = dict((await db.execute(
        select(Attendance.student_id, Attendance.status).where(
            Attendance.session_id == body.session_id,
            Attendance.student_id.in_(student_ids),
            Attendance.tahfiz_id == context.tahfiz_id,
        )
    )).all())
    previous_streaks = {
        student_id: await attendance_status_streak(db, context.tahfiz, student_id)
        for student_id in student_ids
    }
    student_names = dict((await db.execute(
        select(Student.id, Student.name).where(
            Student.id.in_(student_ids),
            attendance_student_scope_clause(context),
        )
    )).all())
    allowed_statuses = attendance_status_options(context.tahfiz)
    for item in body.updates:
        if item.status not in allowed_statuses and existing_statuses.get(item.student_id) != item.status:
            raise HTTPException(status_code=400, detail=f"Invalid attendance status: {item.status}")
        values = {
            "session_id": body.session_id,
            "student_id": item.student_id,
            "tahfiz_id": context.tahfiz_id,
            "status": item.status,
            "notes": item.notes,
            "sheikh_id": item.sheikh_id,
            "updated_at": utcnow(),
        }
        statement = sqlite_insert(Attendance).values(**values)
        statement = statement.on_conflict_do_update(
            index_elements=["session_id", "student_id"],
            set_={
                "status": statement.excluded.status,
                "notes": statement.excluded.notes,
                "sheikh_id": statement.excluded.sheikh_id,
                "tahfiz_id": context.tahfiz_id,
                "revision": Attendance.revision + 1,
                "updated_at": statement.excluded.updated_at,
            },
        )
        await db.execute(statement)

    await db.flush()
    threshold_alerts = []
    for student_id in student_ids:
        alert = await threshold_alert_after_change(
            db,
            context.tahfiz,
            student_id,
            previous_streaks[student_id],
            student_names.get(student_id),
        )
        if alert:
            threshold_alerts.append(alert.as_dict())

    db.add(AttendanceBatchOperation(
        tahfiz_id=context.tahfiz_id,
        session_id=session.id,
        idempotency_key=idempotency_key,
        resulting_version=resulting_version,
    ))
    db.add(AuditLog(
        actor_user_id=context.user.id,
        tahfiz_id=context.tahfiz_id,
        action="attendance.batch_updated",
        details=f"session={session.id}; records={len(body.updates)}; version={resulting_version}",
    ))
    await db.commit()
    return {
        "session_id": session.id,
        "version": resulting_version,
        "saved": len(body.updates),
        "replayed": False,
        "threshold_alerts": threshold_alerts,
    }
