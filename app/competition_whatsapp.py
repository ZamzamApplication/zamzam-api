"""Daily WhatsApp delivery of competition standings posters.

Each competition can name a WhatsApp group and a local send time. Once per local day, while the
competition is active and within its dates, the scheduler renders the standings poster and posts it
through the tenant's WhatSend integration. The day is claimed before sending so a crash or a second
worker never double-posts; failures are recorded on the competition for admins to see.
"""
import asyncio
import logging
from datetime import date, datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select, update
from sqlalchemy.sql.elements import ColumnElement

from app.competition_poster import ar_date, render_standings_poster
from app.database import async_session
from app.integrations import send_whatsend_group_image
from app.models import Competition, CompetitionEntry, CompetitionParticipant, Student, Tahfiz, TahfizStatus

logger = logging.getLogger(__name__)

POSTER_TOP = 3
CAPTION_MAX_BYTES = 1024  # WhatSend/WhatsApp caption limit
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


def split_attendance_message(message: str) -> list[str]:
    """Keep the numbering and every name when a WhatsApp caption reaches its byte limit."""
    chunks = [""]
    for line in message.splitlines():
        # A legacy name can be longer than one message. Split at Unicode character boundaries.
        while len(line.encode()) > CAPTION_MAX_BYTES:
            part = line.encode()[:CAPTION_MAX_BYTES].decode(errors="ignore")
            if not chunks[-1]:
                chunks.pop()
            chunks.extend((part, ""))
            line = line[len(part):]
        joined = f"{chunks[-1]}\n{line}" if chunks[-1] else line
        if len(joined.encode()) <= CAPTION_MAX_BYTES:
            chunks[-1] = joined
        else:
            chunks.append(line)
    return chunks


def poster_rows(standings: list[dict]) -> list[dict]:
    """Include everyone tied in the first three places."""
    return [row for row in standings if row["points"] > 0 and row["rank"] <= POSTER_TOP]


def competition_local_now(competition: Competition) -> datetime:
    return datetime.now(ZoneInfo(competition.whatsapp_timezone or "Africa/Cairo"))


def clamp_competition_day(competition: Competition, day: date) -> date:
    return max(competition.start_date, min(day, competition.end_date))


async def generate_competition_poster(db, competition: Competition, day: date, week_start_day: int,
                                      *, photo_scope: ColumnElement[bool] | None = None) -> tuple[bytes, str]:
    """Render the poster and format the caption from the same snapshot of the entries."""
    from app.routers.competitions import compute_standings, load_roster, week_range

    start, _ = week_range(competition, day, week_start_day)
    participants, entries = await load_roster(db, competition.tahfiz_id, competition.id, dates=(start, day))
    standings = poster_rows(compute_standings(competition, participants, entries, weekly=True))
    attended = {entry.participant_id for entry in entries if entry.entry_date == day}
    message = attendance_message(day, [participant.name for participant in participants if participant.id in attended])
    student_ids = {row["student_id"] for row in standings if row["student_id"] is not None}
    if student_ids:
        photo_query = select(Student.id, Student.profile_pic).where(
            Student.tahfiz_id == competition.tahfiz_id, Student.id.in_(student_ids))
        if photo_scope is not None:
            photo_query = photo_query.where(photo_scope)
        photos = dict((await db.execute(photo_query)).all())
        for row in standings:
            row["photo"] = photos.get(row["student_id"])
    image = await asyncio.to_thread(
        render_standings_poster, day=day, standings=standings, names=competition.name_display,
        tahfiz_id=competition.tahfiz_id)
    return image, message


async def send_competition_poster(db, competition: Competition, tahfiz: Tahfiz, day: date,
                                  idempotency_key: str | None = None) -> None:
    from app.routers.management import send_whatsend_group_message

    if not competition.whatsapp_group_id:
        raise ValueError("اختر مجموعة واتساب أولاً")
    day = clamp_competition_day(competition, day)
    image, message = await generate_competition_poster(db, competition, day, tahfiz.week_start_day)
    caption, *extra = split_attendance_message(message)
    key = idempotency_key or f"zamzam-competition-{competition.id}-{uuid4().hex}"
    await send_whatsend_group_image(tahfiz, competition.whatsapp_group_id, image, f"competition-{competition.id}-{day}.jpg",
                                    caption, key)
    for index, message in enumerate(extra, 1):
        await send_whatsend_group_message(tahfiz, competition.whatsapp_group_id, message,
                                          idempotency_key=f"{key}-attendance-{index}")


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
                    await send_competition_poster(db, competition, tahfiz, today,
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
