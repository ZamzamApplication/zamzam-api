"""Daily WhatsApp delivery of competition standings posters.

Each competition can name a WhatsApp group and a local send time. Once per local day, while the
competition is active and within its dates, the scheduler renders the standings poster and posts it
through the tenant's WhatSend integration. The day is claimed before sending so a crash or a second
worker never double-posts; failures are recorded on the competition for admins to see.
"""
import asyncio
import logging
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select, update

from app.competition_poster import ar_date, render_standings_poster
from app.database import async_session
from app.integrations import send_whatsend_group_image
from app.models import Competition, Tahfiz, TahfizStatus

logger = logging.getLogger(__name__)

POSTER_TOP = 10
CAPTION_MAX_BYTES = 1024  # WhatSend/WhatsApp caption limit
DEFAULT_CAPTION = "🏆 {المسابقة}\n{التاريخ}\n{الرابط}"
CAPTION_PLACEHOLDERS = ("{المسابقة}", "{التاريخ}", "{الرابط}")


def render_caption(template: str | None, *, title: str, day_label: str, link: str) -> str:
    """Fill the admin's caption template; blank runs left by an empty placeholder are collapsed."""
    text = template or DEFAULT_CAPTION
    for placeholder, value in zip(CAPTION_PLACEHOLDERS, (title, day_label, link)):
        text = text.replace(placeholder, value)
    text = re.sub(r"\n[ \t]*(\n[ \t]*)+\n", "\n\n", text).strip()
    encoded = text.encode()
    if len(encoded) > CAPTION_MAX_BYTES:
        text = encoded[:CAPTION_MAX_BYTES - 3].decode(errors="ignore") + "…"
    return text


def poster_rows(standings: list[dict]) -> list[dict]:
    """Scorers in the top ten places. Ranks are dense (1, 2, 2, 3), so this is everyone in the ten
    highest score levels; the image may show more than ten rows (the poster caps its own list)."""
    return [row for row in standings if row["points"] > 0 and row["rank"] <= POSTER_TOP]


def competition_local_now(competition: Competition) -> datetime:
    return datetime.now(ZoneInfo(competition.whatsapp_timezone or "Africa/Cairo"))


async def generate_competition_poster(db, competition: Competition) -> bytes:
    """Shared image for manual export and WhatsApp delivery, without sending anything."""
    from app.routers.competitions import compute_standings, load_roster

    participants, entries = await load_roster(db, competition.tahfiz_id, competition.id)
    standings = compute_standings(competition, participants, entries)
    return await asyncio.to_thread(
        render_standings_poster, title=competition.title, status=competition.status,
        start_date=competition.start_date, end_date=competition.end_date,
        standings=poster_rows(standings), names=competition.name_display, participant_count=len(standings))


async def send_competition_poster(db, competition: Competition, tahfiz: Tahfiz, day: date,
                                  idempotency_key: str | None = None) -> None:
    from app.routers.competitions import public_url

    if not competition.whatsapp_group_id:
        raise ValueError("اختر مجموعة واتساب أولاً")
    image = await generate_competition_poster(db, competition)
    caption = render_caption(
        competition.whatsapp_caption, title=competition.title,
        day_label="النتائج النهائية" if competition.status == "ended" else f"الترتيب حتى {ar_date(day)}",
        link=public_url(competition) if competition.public_enabled and competition.public_token else "")
    await send_whatsend_group_image(tahfiz, competition.whatsapp_group_id, image, f"competition-{competition.id}-{day}.jpg",
                                    caption, idempotency_key)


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
