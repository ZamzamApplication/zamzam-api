"""Daily WhatsApp delivery of competition standings posters.

Each competition can name a WhatsApp group and a local send time. Once per local day, while the
competition is active and within its dates, the scheduler renders the standings poster and posts it
through the tenant's WhatSend integration. The day is claimed before sending so a crash or a second
worker never double-posts; failures are recorded on the competition for admins to see.
"""
import asyncio
import logging
from datetime import date, datetime
from typing import Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select, update
from sqlalchemy.sql.elements import ColumnElement

from app.competition_poster import ar_date, poster_name, render_leaderboard_poster, render_roster_poster, render_standings_poster
from app.database import async_session
from app.integrations import send_whatsend_group_image, send_whatsend_group_message
from app.models import Competition, CompetitionEntry, CompetitionParticipant, Student, Tahfiz, TahfizStatus

logger = logging.getLogger(__name__)

POSTER_TOP = 3
PosterView = Literal["daily", "weekly", "leaderboard"]
MESSAGE_SIGNATURE = "-تم ارسال هذه الرسالة عبر منظومة زمزم الالية-"


class CompetitionLinkDeliveryError(RuntimeError):
    """The image was accepted by WhatSend, but sending the follow-up message failed."""


def attendance_message(day: date, names: list[str]) -> str:
    lines = [f"{index}- {' '.join(name.split())}" for index, name in enumerate(names, 1)]
    return "\n".join([f"رجال الفجر - {ar_date(day, western_digits=True)}:", *(lines or ["لا توجد تسجيلات للفجر في هذا اليوم."])])


async def competition_attendance_message(db, competition: Competition, day: date) -> str:
    names = (await db.execute(select(CompetitionParticipant.name).join(
        CompetitionEntry, CompetitionEntry.participant_id == CompetitionParticipant.id,
    ).where(
        CompetitionParticipant.tahfiz_id == competition.tahfiz_id,
        CompetitionParticipant.competition_id == competition.id,
        CompetitionEntry.tahfiz_id == competition.tahfiz_id,
        CompetitionEntry.competition_id == competition.id,
        CompetitionEntry.entry_date == day,
    ).order_by(CompetitionParticipant.name, CompetitionParticipant.id))).scalars().all()
    return attendance_message(day, list(names))


def weekly_message(standings: list[dict], name_display: str) -> str:
    """Number everyone with points, with a blank line between one point level and the next."""
    scored = [row for row in standings if row["points"] > 0]
    lines = ["الترتيب الأسبوعي حتى اليوم:", ""]
    previous_points = None
    for index, row in enumerate(scored, 1):
        points = row["points"]
        if previous_points is not None and points != previous_points:
            lines.append("")
        unit = "نقاط" if 3 <= points % 100 <= 10 else "نقطة"
        score = "نقطتان" if points == 2 else f"{points} {unit}"
        name = poster_name(" ".join(row["name"].split()), name_display)
        lines.append(f"{index}- {name} ({score})")
        previous_points = points
    if not scored:
        lines.append("لا توجد نقاط مسجلة لهذا الأسبوع حتى هذا اليوم.")
    lines.extend(["", MESSAGE_SIGNATURE])
    return "\n".join(lines)


async def competition_weekly_message(db, competition: Competition, day: date, week_start_day: int) -> str:
    from app.routers.competitions import compute_standings, load_roster, week_range

    start, _ = week_range(competition, day, week_start_day)
    participants, entries = await load_roster(db, competition.tahfiz_id, competition.id, dates=(start, day))
    standings = compute_standings(competition, participants, entries, weekly=True)
    return weekly_message(standings, competition.name_display)


def poster_rows(standings: list[dict]) -> list[dict]:
    """Include everyone tied in the first three places."""
    return [row for row in standings if row["points"] > 0 and row["rank"] <= POSTER_TOP]


def competition_local_now(competition: Competition) -> datetime:
    return datetime.now(ZoneInfo(competition.whatsapp_timezone or "Africa/Cairo"))


def clamp_competition_day(competition: Competition, day: date) -> date:
    return max(competition.start_date, min(day, competition.end_date))


async def generate_competition_poster(db, competition: Competition, day: date, week_start_day: int,
                                      *, view: PosterView = "weekly",
                                      photo_scope: ColumnElement[bool] | None = None) -> bytes:
    from app.routers.competitions import compute_standings, load_roster, week_range

    if view == "leaderboard":
        return await generate_leaderboard_poster(db, competition, day, week_start_day, photo_scope=photo_scope)
    if view == "weekly":
        start, _ = week_range(competition, day, week_start_day)
    else:
        start = day
    participants, entries = await load_roster(db, competition.tahfiz_id, competition.id, dates=(start, day))
    if view == "daily":
        attended = {entry.participant_id for entry in entries}
        rows = [{"student_id": participant.student_id, "name": participant.name}
                for participant in participants if participant.id in attended]
    else:
        rows = poster_rows(compute_standings(competition, participants, entries, weekly=True))

    student_ids = {row["student_id"] for row in rows if row["student_id"] is not None}
    if student_ids:
        photo_query = select(Student.id, Student.profile_pic).where(
            Student.tahfiz_id == competition.tahfiz_id, Student.id.in_(student_ids))
        if photo_scope is not None:
            photo_query = photo_query.where(photo_scope)
        photos = dict((await db.execute(photo_query)).all())
        for row in rows:
            row["photo"] = photos.get(row["student_id"])
    if view == "weekly":
        return await asyncio.to_thread(render_standings_poster, day=day, standings=rows,
                                       names=competition.name_display, tahfiz_id=competition.tahfiz_id)
    return await asyncio.to_thread(render_roster_poster, day=day, rows=rows, names=competition.name_display,
                                   tahfiz_id=competition.tahfiz_id)


async def generate_leaderboard_poster(db, competition: Competition, day: date, week_start_day: int,
                                      *, photo_scope: ColumnElement[bool] | None = None) -> bytes:
    from app.routers.competitions import competition_week, compute_standings, load_roster

    period = competition_week(competition, day, week_start_day)
    dates = (period["start"], min(period["end"], period["latest_day"]))
    participants, entries = await load_roster(db, competition.tahfiz_id, competition.id, dates=dates)
    standings = [row for row in compute_standings(competition, participants, entries, weekly=True) if row["points"] > 0]
    if competition.show_photos:
        student_ids = {row["student_id"] for row in standings if row["student_id"] is not None}
        if student_ids:
            photo_query = select(Student.id, Student.profile_pic).where(
                Student.tahfiz_id == competition.tahfiz_id, Student.id.in_(student_ids),
            )
            if photo_scope is not None:
                photo_query = photo_query.where(photo_scope)
            photos = dict((await db.execute(photo_query)).all())
            for row in standings:
                row["photo"] = photos.get(row["student_id"])
    return await asyncio.to_thread(render_leaderboard_poster, title=competition.title, week_end=period["end"],
                                   latest_day=period["latest_day"], rows=standings, names=competition.name_display,
                                   tahfiz_id=competition.tahfiz_id)


async def deliver_competition_image(tahfiz: Tahfiz, group_id: str, image: bytes, filename: str,
                                    *, link_message: str | None = None, idempotency_key: str | None = None) -> None:
    key = idempotency_key or f"zamzam-competition-{uuid4().hex}"
    await send_whatsend_group_image(tahfiz, group_id, image, filename, "", key)
    if link_message:
        try:
            await send_whatsend_group_message(tahfiz, group_id, link_message, idempotency_key=f"{key}-link")
        except Exception as exc:
            from app.routers.management import whatsend_error
            raise CompetitionLinkDeliveryError(
                f"تم إرسال الصورة، وتعذر إرسال رسالة الرابط: {whatsend_error(exc)}"
            ) from exc


async def send_competition_poster(db, competition: Competition, tahfiz: Tahfiz, day: date,
                                  idempotency_key: str | None = None, *, view: PosterView = "weekly",
                                  group_id: str | None = None, photo_scope: ColumnElement[bool] | None = None) -> None:
    from app.routers.competitions import public_share_caption

    group_id = group_id or competition.whatsapp_group_id
    if not group_id:
        raise ValueError("اختر مجموعة واتساب أولاً")
    day = clamp_competition_day(competition, day)
    image = await generate_competition_poster(db, competition, day, tahfiz.week_start_day,
                                              view=view, photo_scope=photo_scope)
    link_message = public_share_caption(competition) if view == "leaderboard" else None
    await deliver_competition_image(tahfiz, group_id, image, f"competition-{competition.id}-{view}-{day}.jpg",
                                    link_message=link_message, idempotency_key=idempotency_key)


def is_due(competition: Competition, now: datetime) -> bool:
    today = now.date()
    return bool(competition.whatsapp_group_id and competition.whatsapp_send_time
                and competition.start_date <= today <= competition.end_date
                and now.strftime("%H:%M") >= competition.whatsapp_send_time
                and (competition.whatsapp_last_sent_on is None or competition.whatsapp_last_sent_on < today))


async def whatsapp_tick() -> None:
    async with async_session() as db:
        candidates = (await db.execute(select(Competition.id).join(Tahfiz, Tahfiz.id == Competition.tahfiz_id).where(
            Competition.status == "active", Competition.whatsapp_group_id.is_not(None),
            Competition.whatsapp_send_time.is_not(None), Tahfiz.status == TahfizStatus.active,
            Tahfiz.whatsend_enabled.is_(True)))).scalars().all()
    for competition_id in candidates:
        try:
            async with async_session() as db:
                competition = await db.get(Competition, competition_id)
                now = competition_local_now(competition)
                if not is_due(competition, now):
                    continue
                today = now.date()
                claimed = await db.execute(update(Competition).where(
                    Competition.id == competition_id,
                    or_(Competition.whatsapp_last_sent_on.is_(None), Competition.whatsapp_last_sent_on < today))
                    .values(whatsapp_last_sent_on=today).execution_options(synchronize_session=False))
                await db.commit()
                if claimed.rowcount != 1:
                    continue
                competition = await db.get(Competition, competition_id, populate_existing=True)
                tahfiz = await db.get(Tahfiz, competition.tahfiz_id)
                error = None
                try:
                    view: PosterView = competition.whatsapp_poster_view or "weekly"
                    await send_competition_poster(db, competition, tahfiz, today, view=view,
                                                  idempotency_key=f"zamzam-competition-{competition_id}-{today}")
                except Exception as exc:
                    from app.routers.management import whatsend_error
                    error = f"{today}: {whatsend_error(exc)}"
                    logger.warning("Competition %s WhatsApp send failed: %s", competition_id, error)
                competition.whatsapp_last_error = error
                await db.commit()
        except Exception:
            logger.exception("Competition WhatsApp scheduler failed for %s", competition_id)


async def competition_whatsapp_loop() -> None:
    while True:
        try:
            await whatsapp_tick()
        except Exception:
            logger.exception("Competition WhatsApp scheduler failed; retrying next minute")
        await asyncio.sleep(60)
