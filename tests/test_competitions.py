import importlib
from contextlib import asynccontextmanager
from datetime import datetime
from zoneinfo import ZoneInfo
import inspect as python_inspect
import unittest
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from fastapi import HTTPException, UploadFile
from PIL import Image
from pydantic import ValidationError
from sqlalchemy import create_engine, event, inspect, select, text
from sqlalchemy.orm import Session

from app.database import Base
from app.media import validate_media_token
from app.models import (AuditLog, Competition, CompetitionEntry, CompetitionParticipant, Sheikh, Student,
                        StudentCategory, StudentCategoryMembership, StudentStatus, Tahfiz, TahfizStatus, User, UserRole)
from app import competition_whatsapp as cw
from app import competition_poster as poster
from app.routers import competitions as comp
from app.routers import management
from app.routers.auth import TenantContext, require_permission
from tests.test_finance_history_and_custom_progress import AsyncSessionAdapter

START = date(2026, 11, 1)
END = date(2026, 11, 30)
TODAY = date(2026, 11, 20)


class Adapter(AsyncSessionAdapter):
    async def delete(self, row):
        self.session.delete(row)

    async def rollback(self):
        self.session.rollback()


class CompetitionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")

        @event.listens_for(self.engine, "connect")
        def foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine, expire_on_commit=False)
        self.session.add_all([Tahfiz(id=1, name="One", status=TahfizStatus.active),
                              Tahfiz(id=2, name="Two", status=TahfizStatus.active)])
        self.session.flush()
        self.session.add_all([Sheikh(id=1, name="Sheikh A", tahfiz_id=1), Sheikh(id=2, name="Sheikh B", tahfiz_id=1),
                              Sheikh(id=3, name="Other", tahfiz_id=2)])
        self.session.flush()
        self.session.add_all([
            User(id=1, username="admin", password_hash="x", role=UserRole.admin, tahfiz_id=1),
            User(id=2, username="other", password_hash="x", role=UserRole.admin, tahfiz_id=2),
            User(id=3, username="sheikh", password_hash="x", role=UserRole.sheikh, tahfiz_id=1, sheikh_id=1),
            Student(id=1, name="أحمد محمد علي", tahfiz_id=1, sheikh_id=1),
            Student(id=2, name="علي حسن", tahfiz_id=1, sheikh_id=1),
            Student(id=3, name="عمر", tahfiz_id=1, sheikh_id=2),
            Student(id=4, name="خالد سعيد", tahfiz_id=1, sheikh_id=2),
            Student(id=5, name="منقطع", tahfiz_id=1, sheikh_id=2, status=StudentStatus.discontinued),
            Student(id=6, name="Other tenant", tahfiz_id=2, sheikh_id=3),
            StudentCategory(id=1, name="Juniors", tahfiz_id=1),
        ])
        self.session.flush()
        self.session.add(StudentCategoryMembership(tahfiz_id=1, category_id=1, student_id=4))
        self.session.commit()
        tahfiz = self.session.get(Tahfiz, 1)
        self.admin = TenantContext(user=self.session.get(User, 1), tahfiz=tahfiz)
        self.other = TenantContext(user=self.session.get(User, 2), tahfiz=self.session.get(Tahfiz, 2))
        self.sheikh = TenantContext(user=self.session.get(User, 3), tahfiz=tahfiz, role=UserRole.sheikh, sheikh_id=1)
        self.db = Adapter(self.session)
        patcher = mock.patch.object(comp, "utcnow", wraps=comp.utcnow)
        self.clock = patcher.start()
        self.clock.return_value = comp.utcnow().replace(year=TODAY.year, month=TODAY.month, day=TODAY.day)
        self.addCleanup(patcher.stop)
        local_clock = mock.patch.object(comp, "competition_local_now", return_value=datetime(2026, 11, 20, 8, 0))
        local_clock.start()
        self.addCleanup(local_clock.stop)

    def tearDown(self):
        self.session.close()
        self.engine.dispose()

    async def assert_http(self, code, call):
        with self.assertRaises(HTTPException) as error:
            await call
        self.assertEqual(error.exception.status_code, code)
        self.session.rollback()

    async def create(self, context=None, **values):
        body = comp.CompetitionInput(**{"title": "تحدي الفجر", "start_date": START, "end_date": END, **values})
        return (await comp.create_competition(body, self.db, context or self.admin))["id"]

    async def detail(self, competition_id, context=None):
        self.session.expire_all()
        return await comp.competition_detail(competition_id, self.db, context or self.admin)

    async def version(self, competition_id):
        return (await self.detail(competition_id))["competition"]["version"]

    async def set_status(self, competition_id, status):
        await comp.change_status(competition_id, comp.StatusInput(status=status, expected_version=await self.version(competition_id)),
                                 self.db, self.admin)

    async def active_with_roster(self, **values):
        competition_id = await self.create(**values)
        await comp.add_participants(competition_id, comp.ParticipantsInput(student_ids=[1, 2, 3, 4]), self.db, self.admin)
        await self.set_status(competition_id, "active")
        ids = {p["student_id"]: p["id"] for p in (await self.detail(competition_id))["participants"]}
        return competition_id, ids

    async def mark(self, competition_id, participant_ids, day, done=True, context=None):
        return await comp.record_entries(competition_id, comp.EntriesInput(date=day, participant_ids=participant_ids, done=done),
                                         self.db, context or self.admin)

    async def enable_public(self, competition_id, regenerate=False):
        return await comp.set_public_link(competition_id, comp.PublicLinkInput(
            enabled=True, regenerate=regenerate, expected_version=await self.version(competition_id)), self.db, self.admin)

    async def test_bulk_roster_by_student_sheikh_and_category_includes_every_status_and_skips_duplicates(self):
        competition_id = await self.create()
        result = await comp.add_participants(competition_id, comp.ParticipantsInput(sheikh_ids=[1], category_ids=[1]), self.db, self.admin)
        self.assertEqual(result, {"added": 3, "already_participating": 0})
        result = await comp.add_participants(competition_id, comp.ParticipantsInput(sheikh_ids=[2]), self.db, self.admin)
        self.assertEqual(result, {"added": 2, "already_participating": 1})  # discontinued student 5 is included
        self.assertEqual({p["student_id"] for p in (await self.detail(competition_id))["participants"]}, {1, 2, 3, 4, 5})
        result = await comp.add_participants(competition_id, comp.ParticipantsInput(student_ids=[5]), self.db, self.admin)
        self.assertEqual(result, {"added": 0, "already_participating": 1})
        await self.assert_http(404, comp.add_participants(competition_id, comp.ParticipantsInput(student_ids=[6]), self.db, self.admin))
        await self.assert_http(404, comp.add_participants(competition_id, comp.ParticipantsInput(sheikh_ids=[3]), self.db, self.admin))

    async def test_everything_is_tenant_scoped(self):
        competition_id = await self.create(self.other)
        await self.assert_http(404, comp.competition_detail(competition_id, self.db, self.admin))
        await self.assert_http(404, comp.add_participants(competition_id, comp.ParticipantsInput(student_ids=[1]), self.db, self.admin))
        await self.assert_http(404, self.mark(competition_id, [1], TODAY))
        self.assertEqual(await comp.list_competitions(self.db, self.admin), [])
        self.assertEqual({s["id"] for s in await comp.competition_students(self.db, self.admin)}, {1, 2, 3, 4, 5})

    async def test_entries_are_idempotent_and_respect_status_and_dates(self):
        competition_id = await self.create()
        await comp.add_participants(competition_id, comp.ParticipantsInput(student_ids=[1, 2]), self.db, self.admin)
        pids = [p["id"] for p in (await self.detail(competition_id))["participants"]]
        await self.assert_http(409, self.mark(competition_id, pids, TODAY))  # still a draft
        await self.set_status(competition_id, "active")
        self.assertEqual(await self.mark(competition_id, pids, TODAY), {"changed": 2, "unchanged": 0})
        self.assertEqual(await self.mark(competition_id, pids, TODAY), {"changed": 0, "unchanged": 2})
        self.assertEqual(await self.mark(competition_id, pids[:1], TODAY, done=False), {"changed": 1, "unchanged": 0})
        self.assertEqual(len((await self.detail(competition_id))["entries"]), 1)
        await self.assert_http(422, self.mark(competition_id, pids, START - timedelta(days=1)))
        await self.assert_http(422, self.mark(competition_id, pids, TODAY + timedelta(days=2)))
        self.assertEqual((await self.mark(competition_id, pids, TODAY + timedelta(days=1)))["changed"], 2)  # timezone slack
        await self.set_status(competition_id, "ended")
        await self.assert_http(409, self.mark(competition_id, pids, TODAY))
        await self.assert_http(409, comp.add_participants(competition_id, comp.ParticipantsInput(student_ids=[3]), self.db, self.admin))
        await self.assert_http(409, comp.change_status(competition_id, comp.StatusInput(status="draft", expected_version=await self.version(competition_id)), self.db, self.admin))
        await self.set_status(competition_id, "active")  # reopen
        await self.assert_http(409, comp.change_status(competition_id, comp.StatusInput(status="draft", expected_version=await self.version(competition_id)), self.db, self.admin))
        actions = [row.action for row in self.session.scalars(select(AuditLog).order_by(AuditLog.id))]
        self.assertIn("competition.entries_recorded", actions)
        self.assertIn("competition.entries_removed", actions)

    async def test_standings_share_ranks_and_trophies_and_track_streaks_and_completion(self):
        competition_id, ids = await self.active_with_roster(completion_threshold=3)
        for offset in range(3):
            await self.mark(competition_id, [ids[1], ids[2]], START + timedelta(days=offset))
        await self.mark(competition_id, [ids[3]], START)
        await self.mark(competition_id, [ids[3]], START + timedelta(days=5))
        standings = {row["student_id"]: row for row in (await self.detail(competition_id))["standings"]}
        self.assertEqual([standings[s]["rank"] for s in (1, 2, 3, 4)], [1, 1, 2, 3])
        self.assertEqual([standings[s]["trophy"] for s in (1, 2, 3, 4)], ["gold", "gold", "silver", None])
        self.assertEqual(standings[1]["best_streak"], 3)
        self.assertEqual(standings[3]["best_streak"], 1)
        self.assertEqual([standings[s]["completed"] for s in (1, 3, 4)], [True, False, False])

    async def test_manual_poster_matches_whatsapp_without_integration(self):
        competition_id, ids = await self.active_with_roster()
        day = date(2026, 11, 17)
        await self.mark(competition_id, [ids[2]], date(2026, 11, 14))  # previous week
        self.admin.tahfiz.week_start_day = 0
        await self.mark(competition_id, [ids[3]], date(2026, 11, 15))  # this week, earlier day
        await self.mark(competition_id, [ids[1], ids[4]], day)
        await self.mark(competition_id, [ids[1]], date(2026, 11, 18))  # after the export day
        self.session.get(Student, 1).profile_pic = "1/portrait.jpg"
        self.session.get(Student, 4).profile_pic = "1/other-sheikh-portrait.jpg"
        self.admin.tahfiz.restrict_sheikh_student_access = True
        self.session.commit()
        competition = self.session.get(Competition, competition_id)
        with mock.patch.object(cw, "render_standings_poster", return_value=b"jpeg-image") as render, \
                mock.patch.object(cw, "send_whatsend_group_image", new_callable=mock.AsyncMock) as send:
            response = await comp.competition_poster(competition_id, self.db, self.admin, on=day)
            self.assertEqual(response.body, b"jpeg-image")
            self.assertEqual(response.media_type, "image/jpeg")
            self.assertEqual(response.headers["cache-control"], "no-store")
            send.assert_not_awaited()
            manual_args = render.call_args
            self.assertEqual(manual_args.kwargs["day"], day)
            self.assertNotIn("attendance", manual_args.kwargs)
            self.assertCountEqual(
                [(row["student_id"], row["rank"], row["points"]) for row in manual_args.kwargs["standings"]],
                [(1, 1, 1), (3, 1, 1), (4, 1, 1)])
            self.assertEqual(manual_args.kwargs["names"], competition.name_display)
            self.assertEqual({row["student_id"]: row["photo"] for row in manual_args.kwargs["standings"]}[1],
                             "1/portrait.jpg")
            caption = await comp.competition_poster_message(competition_id, self.db, self.admin, on=day)
            self.assertEqual(caption.body.decode(), "رجال الفجر - 17 نوفمبر:\n1- أحمد محمد علي\n2- خالد سعيد")
            competition.whatsapp_group_id = "group-1"
            await cw.send_competition_poster(self.db, competition, self.admin.tahfiz, day)
            self.assertEqual(render.call_args, manual_args)
            self.assertEqual(send.call_args.args[2], response.body)
            self.assertEqual(send.call_args.args[4], "")
            await comp.competition_poster(competition_id, self.db, self.sheikh, on=day)
            photos = {row["student_id"]: row["photo"] for row in render.call_args.kwargs["standings"]}
            self.assertEqual(photos[1], "1/portrait.jpg")
            self.assertIsNone(photos[4])
        await self.assert_http(404, comp.competition_poster(competition_id, self.db, self.other))
        await self.assert_http(404, comp.competition_poster_message(competition_id, self.db, self.other))
        draft_id = await self.create()
        await self.assert_http(404, comp.competition_poster(draft_id, self.db, self.sheikh))
        await self.assert_http(422, comp.competition_poster(competition_id, self.db, self.admin, on=START - timedelta(days=1)))

    async def test_weekly_text_export_uses_selected_week_through_export_day(self):
        competition_id, ids = await self.active_with_roster(name_display="full")
        self.admin.tahfiz.week_start_day = 2  # Tuesday
        day = date(2026, 11, 19)
        await self.mark(competition_id, [ids[3]], date(2026, 11, 16))  # previous week
        for offset in range(3):
            await self.mark(competition_id, [ids[1], ids[4]], day - timedelta(days=offset))
        await self.mark(competition_id, [ids[2]], day - timedelta(days=1))
        await self.mark(competition_id, [ids[2], ids[3]], day + timedelta(days=1))  # after export

        expected = (
            "الترتيب الأسبوعي حتى اليوم:\n"
            "\n"
            "1- أحمد محمد علي (3 نقاط)\n"
            "2- خالد سعيد (3 نقاط)\n"
            "\n"
            "3- علي حسن (1 نقطة)\n"
            "\n"
            "-تم ارسال هذه الرسالة عبر منظومة زمزم الالية-"
        )
        response = await comp.competition_poster_message(
            competition_id, self.db, self.admin, on=day, kind="weekly",
        )
        self.assertEqual(response.body.decode(), expected)
        empty = await comp.competition_poster_message(
            competition_id, self.db, self.admin, on=day - timedelta(days=7), kind="weekly",
        )
        self.assertEqual(empty.body.decode(), "الترتيب الأسبوعي حتى اليوم:\n\n"
                         "لا توجد نقاط مسجلة لهذا الأسبوع حتى هذا اليوم.\n\n"
                         "-تم ارسال هذه الرسالة عبر منظومة زمزم الالية-")

    async def test_weekly_whatsapp_sends_one_image_without_caption(self):
        competition_id, _ = await self.active_with_roster()
        competition = self.session.get(Competition, competition_id)
        competition.whatsapp_group_id = "group-1"
        with mock.patch.object(cw, "generate_competition_poster", new=mock.AsyncMock(return_value=b"jpeg")), \
             mock.patch.object(cw, "send_whatsend_group_image", new_callable=mock.AsyncMock) as image:
            await cw.send_competition_poster(self.db, competition, self.admin.tahfiz, TODAY, idempotency_key="daily")
        image.assert_awaited_once()
        self.assertEqual(image.await_args.args[-2:], ("", "daily"))

    def test_weekly_message_groups_same_points_and_signs_itself(self):
        message = cw.weekly_message([
            {"name": "محمود", "points": 4},
            {"name": "اسماعيل", "points": 4},
            {"name": "حسن", "points": 3},
            {"name": "عيسى", "points": 3},
        ], "full")
        self.assertEqual(message, "الترتيب الأسبوعي حتى اليوم:\n"
                                  "\n"
                                  "1- محمود (4 نقاط)\n"
                                  "2- اسماعيل (4 نقاط)\n"
                                  "\n"
                                  "3- حسن (3 نقاط)\n"
                                  "4- عيسى (3 نقاط)\n"
                                  "\n"
                                  "-تم ارسال هذه الرسالة عبر منظومة زمزم الالية-")

    def test_weekly_message_has_a_short_header_for_the_image_caption(self):
        message = cw.weekly_message([{"name": "أحمد", "points": 1}], "full")
        self.assertEqual(message.split("\n", 1)[0], "الترتيب الأسبوعي حتى اليوم:")
        self.assertLess(len("الترتيب الأسبوعي حتى اليوم:".encode()), 1024)

    async def test_daily_poster_uses_the_selected_recording_day(self):
        competition_id, ids = await self.active_with_roster()
        day = TODAY - timedelta(days=1)
        await self.mark(competition_id, [ids[1]], TODAY)
        await self.mark(competition_id, [ids[1], ids[4]], day)
        self.session.get(Student, 1).profile_pic = "1/portrait.jpg"
        self.session.get(Student, 4).profile_pic = "1/other-sheikh-portrait.jpg"
        self.admin.tahfiz.restrict_sheikh_student_access = True
        self.session.commit()
        with mock.patch.object(cw, "render_roster_poster", return_value=b"jpeg") as render:
            response = await comp.competition_poster(competition_id, self.db, self.sheikh, on=day, view="daily")
            self.assertEqual(response.body, b"jpeg")
            self.assertEqual(render.call_args.kwargs["day"], day)
            self.assertEqual([(row["student_id"], row["photo"]) for row in render.call_args.kwargs["rows"]],
                             [(1, "1/portrait.jpg"), (4, None)])
            await comp.competition_poster(competition_id, self.db, self.admin, on=START, view="daily")
            self.assertEqual(render.call_args.kwargs["rows"], [])
            tomorrow = TODAY + timedelta(days=1)
            await self.mark(competition_id, [ids[2]], tomorrow)
            await comp.competition_poster(competition_id, self.db, self.admin, on=tomorrow, view="daily")
            self.assertEqual([row["student_id"] for row in render.call_args.kwargs["rows"]], [2])
            await self.assert_http(422, comp.competition_poster(competition_id, self.db, self.admin,
                                                              on=tomorrow + timedelta(days=1), view="daily"))

    async def test_weekly_standings_and_public_overall_use_the_same_existing_entries(self):
        competition_id, ids = await self.active_with_roster(start_date=date(2026, 11, 10), completion_threshold=2)
        self.admin.tahfiz.week_start_day = 0  # Sunday as in the attendance setting
        await self.mark(competition_id, [ids[1]], date(2026, 11, 13))
        await self.mark(competition_id, [ids[1]], date(2026, 11, 14))
        await self.mark(competition_id, [ids[2]], date(2026, 11, 15))
        detail = await self.detail(competition_id)
        self.assertEqual(detail["standings"][0]["points"], 2)
        self.assertTrue(detail["standings"][0]["completed"])
        prior = await comp.competition_standings(competition_id, self.db, self.admin, week=date(2026, 11, 14))
        self.assertEqual((prior["week"]["start"], prior["week"]["end"]), (date(2026, 11, 10), date(2026, 11, 14)))
        self.assertEqual(prior["standings"][0]["best_streak"], 2)
        self.assertFalse(prior["standings"][0]["completed"])
        this_week = await comp.competition_standings(competition_id, self.db, self.admin, week=date(2026, 11, 15))
        self.assertEqual((this_week["standings"][0]["student_id"], this_week["standings"][0]["points"]), (2, 1))
        await self.assert_http(404, comp.competition_standings(competition_id, self.db, self.other))

        await self.enable_public(competition_id)
        token = self.session.get(Competition, competition_id).public_token
        public_week = await comp.public_leaderboard(token, self.db, week=date(2026, 11, 15))
        overall = await comp.public_leaderboard(token, self.db)
        self.assertEqual(public_week["week"], this_week["week"])
        self.assertEqual([row["points"] for row in public_week["leaderboard"]], [1])
        self.assertEqual([row["points"] for row in overall["leaderboard"]], [2, 1])

    async def test_sheikh_records_only_own_students_and_cannot_manage(self):
        competition_id, ids = await self.active_with_roster()
        detail = await self.detail(competition_id, self.sheikh)
        self.assertEqual({p["student_id"] for p in detail["participants"] if p["can_record"]}, {1, 2})
        self.assertNotIn("public_url", detail["competition"])
        await self.mark(competition_id, [ids[1], ids[2]], TODAY, context=self.sheikh)
        await self.assert_http(404, self.mark(competition_id, [ids[3]], TODAY, context=self.sheikh))
        draft_id = await self.create()
        await self.assert_http(404, comp.competition_detail(draft_id, self.db, self.sheikh))
        self.assertNotIn(draft_id, [item["id"] for item in await comp.list_competitions(self.db, self.sheikh)])
        admin_only = {"create_competition", "update_competition", "change_status", "set_public_link",
                      "add_participants", "remove_participant", "competition_students", "set_whatsapp",
                      "send_whatsapp_now"}
        for route in comp.router.routes:
            params = python_inspect.signature(route.endpoint).parameters
            if route.endpoint.__name__ in admin_only:
                self.assertIs(params["context"].default.dependency, require_permission("competitions.manage"))
            elif route.endpoint.__name__ == "public_leaderboard":
                self.assertNotIn("context", params)
            elif route.endpoint.__name__ == "record_entries":
                self.assertIs(params["context"].default.dependency, require_permission("competitions.score"))
            else:
                self.assertIs(params["context"].default.dependency, require_permission("competitions.view"))
        for permission in ("competitions.view", "competitions.score"):
            await require_permission(permission)(self.sheikh)
            with self.assertRaises(HTTPException):
                await require_permission(permission)(TenantContext(user=self.admin.user, tahfiz=self.admin.tahfiz, role=UserRole.auditor))

    async def test_weekly_standings_photos_are_signed_and_respect_student_scope(self):
        competition_id, ids = await self.active_with_roster()
        for student_id in (1, 3):
            self.session.get(Student, student_id).profile_pic = f"1/student-{student_id}.jpg"
        self.session.commit()
        await self.mark(competition_id, [ids[1], ids[3]], TODAY)

        admin_board = await comp.competition_standings(competition_id, self.db, self.admin)
        admin_rows = {row["student_id"]: row for row in admin_board["standings"]}
        self.assertIsNotNone(admin_rows[3]["photo"])
        sheikh_board = await comp.competition_standings(competition_id, self.db, self.sheikh)
        sheikh_rows = {row["student_id"]: row for row in sheikh_board["standings"]}
        path, token = sheikh_rows[1]["photo"].split("?token=")
        self.assertEqual(path, "/uploads/1/student-1.jpg")
        self.assertEqual(validate_media_token(token, "1/student-1.jpg"), 1)
        self.assertIsNone(sheikh_rows[3]["photo"])

    async def test_public_leaderboard_privacy_limits_and_link_lifecycle(self):
        competition_id, ids = await self.active_with_roster(public_limit=1)
        await self.assert_http(404, comp.public_leaderboard("missing", self.db))
        token = (await self.enable_public(competition_id))["public_url"].rsplit("/", 1)[1]
        await self.mark(competition_id, [ids[1], ids[2]], TODAY)
        await self.mark(competition_id, [ids[1], ids[2]], TODAY - timedelta(days=1))
        await self.mark(competition_id, [ids[3]], TODAY - timedelta(days=2))
        board = await comp.public_leaderboard(token, self.db)
        # Limit 1 still shows everyone tied for first; zero-score participants are never listed.
        self.assertEqual([row["name"] for row in board["leaderboard"]], ["أحمد م.", "علي ح."])
        self.assertEqual(board["participant_count"], 4)
        self.assertEqual(board["hidden_count"], 2)
        self.assertEqual(set(board["leaderboard"][0]), {"rank", "trophy", "points", "days", "best_streak", "completed", "name", "photo"})
        self.assertNotIn("participant_id", str(board))
        # Photos stay hidden until the admin opts in, even when the student has one.
        self.session.get(Student, 1).profile_pic = "1/avatar.jpg"
        self.session.commit()
        self.assertIsNone(board["leaderboard"][0]["photo"])
        self.assertIsNone((await comp.public_leaderboard(token, self.db))["leaderboard"][0]["photo"])
        new_token = (await self.enable_public(competition_id, regenerate=True))["public_url"].rsplit("/", 1)[1]
        await self.assert_http(404, comp.public_leaderboard(token, self.db))
        await comp.public_leaderboard(new_token, self.db)
        await comp.set_public_link(competition_id, comp.PublicLinkInput(enabled=False, expected_version=await self.version(competition_id)), self.db, self.admin)
        await self.assert_http(404, comp.public_leaderboard(new_token, self.db))

    async def test_draft_or_suspended_tenant_is_never_public(self):
        competition_id = await self.create()
        token = (await self.enable_public(competition_id))["public_url"].rsplit("/", 1)[1]
        await self.assert_http(404, comp.public_leaderboard(token, self.db))
        await self.set_status(competition_id, "active")
        await comp.public_leaderboard(token, self.db)
        self.session.get(Tahfiz, 1).status = TahfizStatus.suspended
        self.session.commit()
        await self.assert_http(404, comp.public_leaderboard(token, self.db))

    async def test_opt_in_photos_and_full_names_use_signed_tenant_media(self):
        competition_id, ids = await self.active_with_roster()
        self.session.get(Student, 1).profile_pic = "1/avatar.jpg"
        self.session.commit()
        values = dict(title="Fajr", start_date=START, end_date=END, name_display="full", show_photos=True)
        updated = await comp.update_competition(competition_id, comp.CompetitionUpdateInput(**values, expected_version=await self.version(competition_id)), self.db, self.admin)
        self.assertTrue(updated["show_photos"])
        token = (await self.enable_public(competition_id))["public_url"].rsplit("/", 1)[1]
        await self.mark(competition_id, [ids[1], ids[2]], TODAY)
        rows = {row["name"]: row for row in (await comp.public_leaderboard(token, self.db))["leaderboard"]}
        self.assertEqual(set(rows), {"أحمد محمد علي", "علي حسن"})
        url = rows["أحمد محمد علي"]["photo"]
        self.assertTrue(url.startswith("/uploads/1/avatar.jpg?token="))
        self.assertEqual(validate_media_token(url.split("token=", 1)[1], "1/avatar.jpg"), 1)
        self.assertIsNone(rows["علي حسن"]["photo"])  # no photo on file
        self.assertFalse(comp.CompetitionInput(title="x", start_date=START, end_date=END).show_photos)

    async def test_settings_reprice_points_and_protect_recorded_dates(self):
        competition_id, ids = await self.active_with_roster()
        await self.mark(competition_id, [ids[1]], START + timedelta(days=2))
        values = dict(title="Fajr", start_date=START, end_date=END, points_per_check=5)
        await comp.update_competition(competition_id, comp.CompetitionUpdateInput(**values, expected_version=await self.version(competition_id)), self.db, self.admin)
        self.assertEqual((await self.detail(competition_id))["standings"][0]["points"], 5)
        await self.assert_http(409, comp.update_competition(competition_id, comp.CompetitionUpdateInput(
            **{**values, "start_date": START + timedelta(days=5)}, expected_version=await self.version(competition_id)), self.db, self.admin))
        await self.assert_http(409, comp.update_competition(competition_id, comp.CompetitionUpdateInput(**values, expected_version=1), self.db, self.admin))

    async def test_removing_participant_or_deleting_student_keeps_data_consistent(self):
        competition_id, ids = await self.active_with_roster()
        await self.mark(competition_id, [ids[1], ids[2]], TODAY)
        await comp.remove_participant(competition_id, ids[2], self.db, self.admin)
        self.assertEqual(self.session.scalar(select(CompetitionEntry.participant_id)), ids[1])
        student = self.session.get(Student, 1)
        await management.delete_student_entity(self.db, student, 1, 1, delete_attendance=True)
        self.session.commit()
        participant = self.session.get(CompetitionParticipant, ids[1])
        self.assertIsNone(participant.student_id)
        self.assertEqual(participant.name, "أحمد محمد علي")
        self.assertEqual((await self.detail(competition_id))["standings"][0]["points"], 1)

    async def test_student_card_shows_todays_status(self):
        competition_id, ids = await self.active_with_roster()
        await self.mark(competition_id, [ids[1]], TODAY)
        [card] = await comp.student_competitions(1, None, self.db, self.sheikh)
        self.assertEqual((card["id"], card["done"], card["rank"], card["trophy"]), (competition_id, True, 1, "gold"))
        await self.assert_http(404, comp.student_competitions(3, None, self.db, self.sheikh))

    def test_validation(self):
        with self.assertRaises(ValidationError):
            comp.CompetitionInput(title="x", start_date=END, end_date=START)
        with self.assertRaises(ValidationError):
            comp.CompetitionInput(title="x", start_date=START, end_date=START + timedelta(days=400))
        with self.assertRaises(ValidationError):
            comp.ParticipantsInput()
        with self.assertRaises(ValidationError):
            comp.EntriesInput(date=TODAY, participant_ids=[1, 1], done=True)
        self.assertEqual(comp.display_name("عمر", "short"), "عمر")
        self.assertEqual(comp.display_name("أحمد محمد علي", "full"), "أحمد محمد علي")


class CompetitionMigrationTests(unittest.TestCase):
    def test_upgrade_is_idempotent_matches_orm_and_downgrades(self):
        engine = create_engine("sqlite:///:memory:")
        models = (Competition, CompetitionParticipant, CompetitionEntry)
        names = {model.__tablename__ for model in models}
        Base.metadata.create_all(engine, tables=[t for t in Base.metadata.sorted_tables if t.name not in names])
        with engine.begin() as connection:
            connection.execute(Tahfiz.__table__.insert().values(id=1, name="Existing"))
            module = importlib.import_module("migrations.versions.20261125_37_competitions")
            photos = importlib.import_module("migrations.versions.20261126_38_competition_photos")
            whatsapp = importlib.import_module("migrations.versions.20261129_40_competition_whatsapp")
            caption = importlib.import_module("migrations.versions.20261129_41_competition_whatsapp_caption")
            with Operations.context(MigrationContext.configure(connection)):
                module.upgrade(); module.upgrade()
                # A competition created before photos existed.
                connection.execute(text(
                    "INSERT INTO competitions (id, tahfiz_id, title, description, start_date, end_date, status, points_per_check,"
                    " public_enabled, name_display, public_limit, version, created_at, updated_at) VALUES (1, 1, 'Existing', '',"
                    " '2026-11-01', '2026-11-30', 'active', 1, 0, 'short', 10, 1, '2026-11-01', '2026-11-01')"))
                photos.upgrade(); photos.upgrade()
                whatsapp.upgrade(); whatsapp.upgrade()
                caption.upgrade(); caption.upgrade()
                schema = inspect(connection)
                for model in models:
                    self.assertEqual({c["name"] for c in schema.get_columns(model.__tablename__)},
                                     set(model.__table__.columns.keys()))
                self.assertEqual(connection.scalar(select(Tahfiz.name)), "Existing")
                # Existing competitions keep photos hidden after the upgrade.
                self.assertEqual(connection.scalar(select(Competition.__table__.c.show_photos)), False)
                # Existing competitions get no daily send and the default timezone.
                self.assertEqual(connection.execute(select(Competition.__table__.c.whatsapp_group_id,
                                                           Competition.__table__.c.whatsapp_timezone)).one(),
                                 (None, "Africa/Cairo"))
                caption.downgrade()
                self.assertNotIn("whatsapp_caption", {c["name"] for c in inspect(connection).get_columns("competitions")})
                whatsapp.downgrade()
                self.assertNotIn("whatsapp_group_id", {c["name"] for c in inspect(connection).get_columns("competitions")})
                photos.downgrade()
                self.assertNotIn("show_photos", {c["name"] for c in inspect(connection).get_columns("competitions")})
                module.downgrade()
                self.assertFalse(names & set(inspect(connection).get_table_names()))
        engine.dispose()


class CompetitionWhatsAppTests(unittest.IsolatedAsyncioTestCase):
    """Daily standings image: settings, manual send, and the once-per-day scheduler."""

    # Reuse the competition fixtures without re-running CompetitionTests' own tests.
    create, detail, version, set_status = CompetitionTests.create, CompetitionTests.detail, CompetitionTests.version, CompetitionTests.set_status
    active_with_roster, mark, assert_http = CompetitionTests.active_with_roster, CompetitionTests.mark, CompetitionTests.assert_http

    def setUp(self):
        CompetitionTests.setUp(self)
        self.session.get(Tahfiz, 1).whatsend_enabled = True
        self.session.commit()
        self.now = datetime(2026, 11, 20, 8, 0, tzinfo=ZoneInfo("Africa/Cairo"))
        for target in (comp, cw):
            patcher = mock.patch.object(target, "competition_local_now", side_effect=lambda _c: self.now)
            patcher.start()
            self.addCleanup(patcher.stop)
        sender = mock.patch.object(cw, "send_whatsend_group_image", new_callable=mock.AsyncMock)
        self.sent = sender.start()
        self.addCleanup(sender.stop)

    async def configure(self, competition_id, group_id="group-1", send_time="09:00"):
        return await comp.set_whatsapp(competition_id, comp.WhatsAppInput(group_id=group_id, send_time=send_time),
                                       self.db, self.admin)

    async def tick(self):
        db = self.db

        class TickAdapter(Adapter):
            async def get(self, model, key, **_):
                return self.session.get(model, key, populate_existing=True)

        @asynccontextmanager
        async def factory():
            yield TickAdapter(self.session)

        with mock.patch.object(cw, "async_session", factory):
            await cw.whatsapp_tick()
        self.session.expire_all()
        return db

    def test_settings_validate_time_and_timezone(self):
        with self.assertRaises(ValidationError):
            comp.WhatsAppInput(group_id="g", send_time="25:00")
        with self.assertRaises(ValidationError):
            comp.WhatsAppInput(group_id="g", send_time="09:00", timezone="Mars/Base")
        self.assertIsNone(comp.WhatsAppInput(group_id="", send_time=None).group_id)

    async def test_saving_after_todays_time_starts_tomorrow(self):
        competition_id, _ = await self.active_with_roster()
        data = await self.configure(competition_id, send_time="07:30")
        self.assertEqual(data["whatsapp_group_id"], "group-1")
        self.assertEqual(data["whatsapp_last_sent_on"], self.now.date())
        data = await self.configure(competition_id, send_time="09:00")
        self.assertIsNone(data["whatsapp_last_sent_on"])
        self.assertNotIn("whatsapp_group_id", (await self.detail(competition_id, self.sheikh))["competition"])
        data = await comp.set_whatsapp(competition_id, comp.WhatsAppInput(
            group_id="group-1", send_time="09:00", caption="  ما شاء الله {المسابقة}  "), self.db, self.admin)
        self.assertEqual(data["whatsapp_caption"], "ما شاء الله {المسابقة}")
        data = await comp.set_whatsapp(competition_id, comp.WhatsAppInput(group_id="group-1", send_time="09:00", caption=" "),
                                       self.db, self.admin)
        self.assertIsNone(data["whatsapp_caption"])

    async def test_scheduler_sends_once_per_day_after_the_send_time(self):
        competition_id, ids = await self.active_with_roster()
        await self.mark(competition_id, [ids[1]], TODAY)
        await self.configure(competition_id, send_time="09:00")
        await self.tick()
        self.sent.assert_not_called()  # 08:00 is before the send time
        self.now = self.now.replace(hour=9, minute=1)
        await self.tick()
        await self.tick()
        self.sent.assert_awaited_once()
        tahfiz, group_id, image, filename, caption, key = self.sent.await_args.args
        self.assertEqual((tahfiz.id, group_id), (1, "group-1"))
        self.assertTrue(image.startswith(b"\xff\xd8"))  # JPEG
        self.assertEqual(caption, "")
        self.assertEqual(key, f"zamzam-competition-{competition_id}-{TODAY}")
        self.assertEqual(self.session.get(Competition, competition_id).whatsapp_last_sent_on, TODAY)
        self.now = self.now + timedelta(days=1)
        await self.tick()
        self.assertEqual(self.sent.await_count, 2)

    async def test_scheduler_records_failures_and_skips_inactive_competitions(self):
        competition_id, _ = await self.active_with_roster()
        await self.configure(competition_id, send_time="09:00")
        self.now = self.now.replace(hour=10)
        self.sent.side_effect = RuntimeError("down")
        await self.tick()
        competition = self.session.get(Competition, competition_id)
        self.assertIn("down", competition.whatsapp_last_error)
        self.assertEqual(competition.whatsapp_last_sent_on, TODAY)  # no retry storm into the group
        self.sent.reset_mock(side_effect=True)
        self.now = self.now + timedelta(days=1)
        await self.set_status(competition_id, "ended")
        await self.tick()
        self.sent.assert_not_called()
        outside = await self.create(start_date=START + timedelta(days=25))
        await comp.add_participants(outside, comp.ParticipantsInput(student_ids=[1]), self.db, self.admin)
        await self.set_status(outside, "active")
        await self.configure(outside)
        await self.tick()
        self.sent.assert_not_called()  # before the competition starts

    @mock.patch.object(cw, "render_roster_poster", return_value=b"daily")
    @mock.patch.object(cw, "render_standings_poster", return_value=b"weekly")
    @mock.patch.object(cw, "render_leaderboard_poster", return_value=b"leaderboard")
    async def test_send_now_matches_each_tab_export_without_changing_the_schedule(self, leaderboard, weekly, daily):
        competition_id, ids = await self.active_with_roster()
        await self.mark(competition_id, [ids[1]], START)
        await self.mark(competition_id, [ids[2]], TODAY)
        await self.configure(competition_id)
        for view in ("daily", "weekly", "leaderboard"):
            with self.subTest(view=view):
                export = await comp.competition_poster(competition_id, self.db, self.admin, on=START, view=view)
                await comp.send_whatsapp_now(competition_id, self.db, self.admin, on=START, view=view,
                                              group_id="manual-group")
                _, group, image, filename, *_ = self.sent.await_args.args
                self.assertEqual(group, "manual-group")
                self.assertEqual(image, export.body)
                self.assertEqual(image, view.encode())
                self.assertEqual(filename, f"competition-{competition_id}-{view}-{START}.jpg")
        for call in leaderboard.call_args_list:
            self.assertEqual([row["participant_id"] for row in call.kwargs["rows"]], [ids[1]])
        self.assertEqual(leaderboard.call_count, 2)
        competition = self.session.get(Competition, competition_id)
        self.assertEqual((competition.whatsapp_group_id, competition.whatsapp_poster_view), ("group-1", "weekly"))

    @mock.patch.object(cw, "render_roster_poster", return_value=b"daily")
    @mock.patch.object(cw, "render_standings_poster", return_value=b"weekly")
    @mock.patch.object(cw, "render_leaderboard_poster", return_value=b"leaderboard")
    @mock.patch.object(cw, "send_whatsend_group_message", new_callable=mock.AsyncMock)
    async def test_scheduled_delivery_matches_the_saved_tab_export(self, send_message, _leaderboard, _weekly, _daily):
        for view in ("daily", "weekly", "leaderboard"):
            with self.subTest(view=view):
                self.now = self.now.replace(hour=8)
                competition_id, ids = await self.active_with_roster()
                await self.mark(competition_id, [ids[1]], TODAY)
                competition = await comp.set_public_link(competition_id, comp.PublicLinkInput(
                    enabled=True, expected_version=await self.version(competition_id),
                ), self.db, self.admin)
                await comp.set_whatsapp(competition_id, comp.WhatsAppInput(group_id="group-1", send_time="09:00",
                                                                           poster_view=view), self.db, self.admin)
                export = await comp.competition_poster(competition_id, self.db, self.admin, on=TODAY, view=view)
                self.now = self.now.replace(hour=9)
                await self.tick()
                tahfiz, group, image, filename, caption, key = self.sent.await_args.args
                self.assertEqual(image, export.body)
                self.assertEqual(image, view.encode())
                self.assertEqual(filename, f"competition-{competition_id}-{view}-{TODAY}.jpg")
                self.assertEqual(caption, "")
                if view == "leaderboard":
                    send_message.assert_awaited_once_with(
                        tahfiz, group, competition["public_share_caption"], idempotency_key=f"{key}-link",
                    )
                else:
                    send_message.assert_not_awaited()

    async def test_send_now_requires_a_group_and_reports_errors(self):
        competition_id, ids = await self.active_with_roster()
        await self.assert_http(409, comp.send_whatsapp_now(competition_id, self.db, self.admin))
        await self.configure(competition_id)
        day = TODAY - timedelta(days=1)
        await self.mark(competition_id, [ids[2]], day)
        self.assertEqual(await comp.send_whatsapp_now(competition_id, self.db, self.admin, on=day), {"ok": True})
        self.sent.assert_awaited_once()
        self.assertEqual(self.sent.await_args.args[4], "")
        self.sent.side_effect = RuntimeError("boom")
        await self.assert_http(502, comp.send_whatsapp_now(competition_id, self.db, self.admin))
        await self.assert_http(404, comp.send_whatsapp_now(competition_id, self.db, self.other))

    async def test_send_now_upload_sends_only_the_exported_image(self):
        competition_id, _ = await self.active_with_roster()
        await self.configure(competition_id)
        png = BytesIO()
        Image.new("RGB", (20, 12), "teal").save(png, "PNG")
        png.seek(0)
        with mock.patch.object(cw, "send_whatsend_group_image", new_callable=mock.AsyncMock) as send:
            self.assertEqual(await comp.send_whatsapp_now(
                competition_id, self.db, self.admin, on=TODAY, view="daily",
                image=UploadFile(png, filename="preview.png"),
            ), {"ok": True})
            send.assert_awaited_once()
            tahfiz, group_id, image, filename, caption, _ = send.await_args.args
            self.assertEqual((tahfiz.id, group_id, filename), (1, "group-1", f"competition-{competition_id}-{TODAY}.jpg"))
            self.assertEqual(caption, "")
            with Image.open(BytesIO(image)) as sent_image:
                self.assertEqual((sent_image.format, sent_image.size), ("JPEG", (20, 12)))
            self.sent.assert_not_awaited()
            await self.assert_http(422, comp.send_whatsapp_now(
                competition_id, self.db, self.admin, on=TODAY,
                image=UploadFile(BytesIO(b"not an image")),
            ))
            with mock.patch.object(comp, "MAX_EXPORT_BYTES", 3):
                await self.assert_http(413, comp.send_whatsapp_now(
                    competition_id, self.db, self.admin, on=TODAY,
                    image=UploadFile(BytesIO(b"long")),
                ))
            send.assert_awaited_once()

    async def test_leaderboard_export_sends_the_enabled_public_link_after_the_image(self):
        competition_id, _ = await self.active_with_roster()
        await self.configure(competition_id)
        competition = await comp.set_public_link(competition_id, comp.PublicLinkInput(
            enabled=True, expected_version=await self.version(competition_id),
        ), self.db, self.admin)
        caption = (
            "يمكنك متابعة نتائج الاسبوع الحالي مباشرة من خلال الرابط التالي:\n"
            f"{competition['public_url']}\n\n"
            "-تم ارسال هذه الرسالة عبر منظومة زمزم الالية-"
        )
        self.assertEqual(competition["public_share_caption"], caption)
        png = BytesIO()
        Image.new("RGB", (20, 12)).save(png, "PNG")
        with mock.patch.object(cw, "send_whatsend_group_message", new_callable=mock.AsyncMock) as send_message:
            delivery = mock.Mock()
            delivery.attach_mock(self.sent, "image")
            delivery.attach_mock(send_message, "message")
            await comp.send_whatsapp_now(competition_id, self.db, self.admin, on=TODAY, with_public_link=True,
                                         image=UploadFile(BytesIO(png.getvalue())))
            tahfiz, group, _, _, image_caption, key = self.sent.await_args.args
            self.assertEqual(image_caption, "")
            send_message.assert_awaited_once_with(tahfiz, group, caption, idempotency_key=f"{key}-link")
            self.assertEqual([call[0] for call in delivery.mock_calls], ["image", "message"])
            self.sent.side_effect = RuntimeError("image failed")
            await self.assert_http(502, comp.send_whatsapp_now(
                competition_id, self.db, self.admin, on=TODAY, with_public_link=True,
                image=UploadFile(BytesIO(png.getvalue())),
            ))
            send_message.assert_awaited_once()
            self.sent.side_effect = None
            send_message.side_effect = RuntimeError("link failed")
            with self.assertRaises(HTTPException) as failed:
                await comp.send_whatsapp_now(competition_id, self.db, self.admin, on=TODAY, with_public_link=True,
                                             image=UploadFile(BytesIO(png.getvalue())))
            self.assertEqual(failed.exception.status_code, 502)
            self.assertIn("تم إرسال الصورة، وتعذر إرسال رسالة الرابط", failed.exception.detail)
            send_message.reset_mock(side_effect=True)
            await comp.set_public_link(competition_id, comp.PublicLinkInput(
                enabled=False, expected_version=await self.version(competition_id),
            ), self.db, self.admin)
            await comp.send_whatsapp_now(competition_id, self.db, self.admin, on=TODAY, with_public_link=True,
                                         image=UploadFile(BytesIO(png.getvalue())))
            self.assertEqual(self.sent.await_args.args[4], "")
            send_message.assert_not_awaited()


class WhatSendMediaUrlTests(unittest.TestCase):
    def test_media_url_is_derived_from_whichever_saved_url_has_the_api_prefix(self):
        from app.integrations import whatsend_media_url
        host = "https://whatsend.example"
        self.assertEqual(whatsend_media_url(f"{host}/api/send"), f"{host}/api/send/media")
        self.assertEqual(whatsend_media_url(f"{host}/api/send/"), f"{host}/api/send/media")
        # Bare host saved as the send URL, full groups URL saved separately (production shape).
        self.assertEqual(whatsend_media_url(host, f"{host}/api/groups"), f"{host}/api/send/media")
        self.assertEqual(whatsend_media_url(f"{host}/", ""), f"{host}/api/send/media")


class WhatSendImageSendTests(unittest.IsolatedAsyncioTestCase):
    async def test_every_image_send_carries_an_idempotency_key(self):
        from app import integrations
        tahfiz = Tahfiz(id=1, name="One", whatsend_enabled=True)
        sent = []

        class Client:
            def __init__(self, **_): pass
            async def __aenter__(self): return self
            async def __aexit__(self, *_): pass
            async def post(self, url, headers, data, files):
                sent.append((url, headers))
                return mock.Mock(raise_for_status=lambda: None)

        with mock.patch.object(integrations, "tenant_whatsend_config", return_value=("https://w.example/api/send", "", "k")), \
             mock.patch.object(integrations, "validate_whatsend_url", new=mock.AsyncMock()), \
             mock.patch.object(integrations.httpx, "AsyncClient", Client):
            await integrations.send_whatsend_group_image(tahfiz, "g", b"x", "a.jpg")
            await integrations.send_whatsend_group_image(tahfiz, "g", b"x", "a.jpg")
            await integrations.send_whatsend_group_image(tahfiz, "g", b"x", "a.jpg", idempotency_key="daily-1")
        keys = [headers["Idempotency-Key"] for _, headers in sent]
        self.assertEqual(sent[0][0], "https://w.example/api/send/media")
        self.assertTrue(all(key.isascii() and key.isprintable() and 0 < len(key) <= 128 for key in keys))
        self.assertNotEqual(keys[0], keys[1])
        self.assertEqual(keys[2], "daily-1")


class WhatsAppCaptionAndRowsTests(unittest.TestCase):
    def test_legacy_attendance_text_normalizes_whitespace_and_preserves_all_names(self):
        message = cw.attendance_message(date(2026, 12, 3), ["محمد  أحمد", "عيسى\nأحمد"] * 100)
        self.assertTrue(message.startswith("رجال الفجر - 3 ديسمبر:\n1- محمد أحمد\n2- عيسى أحمد"))
        self.assertTrue(message.endswith("\n200- عيسى أحمد"))

    def test_poster_loads_a_student_profile_from_only_the_appropriate_uploads(self):
        with TemporaryDirectory() as folder, mock.patch.object(poster.settings, "UPLOAD_DIR", folder):
            directory = Path(folder) / "1"
            directory.mkdir()
            Image.new("RGB", (25, 45), "green").save(directory / "portrait.png")
            image = poster.profile_image("/uploads/1/portrait.png?token=discarded", 1, (20, 20))
            self.assertEqual(image.size, (20, 20))
            self.assertEqual(image.getpixel((10, 10)), (0, 128, 0))
            self.assertIsNone(poster.profile_image("1/portrait.png", 2, (20, 20)))
            self.assertIsNone(poster.profile_image("../portrait.png", 1, (20, 20)))
            self.assertIsNone(poster.profile_image("https://example.com/photo.jpg", 1, (20, 20)))

    def test_large_camera_photo_is_decoded_at_card_size(self):
        with TemporaryDirectory() as folder, mock.patch.object(poster.settings, "UPLOAD_DIR", folder):
            directory = Path(folder) / "1"
            directory.mkdir()
            Image.new("RGB", (3000, 2000), "red").save(directory / "camera.jpg", quality=90)
            portrait = poster.profile_image("/uploads/1/camera.jpg", 1, (120, 120), contain=True)
            self.assertEqual(portrait.size, (120, 80))
            square = poster.profile_image("/uploads/1/camera.jpg", 1, (120, 120))
            self.assertEqual(square.size, (120, 120))

    def test_daily_portrait_preserves_proportions_and_centers_the_whole_image(self):
        with TemporaryDirectory() as folder, mock.patch.object(poster.settings, "UPLOAD_DIR", folder), \
                mock.patch.object(poster, "label"):
            path = Path(folder) / "portrait.png"
            card_background = (255, 241, 214)
            cases = [
                ((30, 240), (63, 13, 76, 126), (62, 70), (77, 70)),
                ((240, 30), (13, 63, 126, 76), (70, 62), (70, 77)),
                ((8, 8), (13, 13, 126, 126), None, None),
                ((1, 1000), (69, 13, 69, 126), (68, 70), (70, 70)),
            ]
            for (width, height), (left, top, right, bottom), padding_before, padding_after in cases:
                with self.subTest(width=width, height=height):
                    photo = Image.new("RGB", (width, height), "red")
                    photo.save(path)
                    card = Image.new("RGB", (140, 140), "black")
                    poster.draw_roster_card(card, {"photo": path.name}, (10, 10), 120, "full", 1)
                    for point in ((left, top), (right, top), (left, bottom), (right, bottom)):
                        self.assertEqual(card.getpixel(point), (255, 0, 0), point)
                    if padding_before is not None:
                        self.assertEqual(card.getpixel(padding_before), card_background)
                        self.assertEqual(card.getpixel(padding_after), card_background)
                    self.assertEqual(card.getpixel((10, 10)), (232, 189, 104))

    def test_daily_poster_header_shows_title_count_and_weekday_in_order(self):
        day = date(2026, 12, 8)
        for count, expected in (
            (0, "0 رجل"), (1, "رجل واحد"), (2, "رجلان"),
            (3, "3 رجال"), (5, "5 رجال"), (10, "10 رجال"),
            (11, "11 رجل"), (16, "16 رجل"), (103, "103 رجال"),
        ):
            with self.subTest(count=count), mock.patch.object(poster.features, "check", return_value=True), \
                    mock.patch.object(poster, "draw_roster_headline") as headline, \
                    mock.patch.object(poster, "label") as label, mock.patch.object(poster, "draw_roster_card") as card:
                rows = [{"name": f"طالب {index}"} for index in range(count)]
                poster.render_roster_poster(day=day, rows=rows, names="full", tahfiz_id=1)
                title, attendance = [call.args for call in headline.call_args_list]
                date_label = label.call_args_list[0].args
                self.assertEqual(title[2], "رجال الفجر اليوم")
                self.assertEqual(attendance[2], expected)
                self.assertEqual(date_label[3], "الثلاثاء 8 ديسمبر")
                self.assertLess(title[1], attendance[1])
                self.assertLess(attendance[1], date_label[2])
                self.assertEqual([call.args[1] for call in card.call_args_list], rows)

    def test_poster_keeps_large_ties_inside_their_podium_rank(self):
        for counts in ((6, 2, 2), (7,), (10, 10, 10), (0, 60, 0)):
            with self.subTest(counts=counts), \
                 mock.patch.object(poster.features, "check", return_value=True), \
                 mock.patch.object(poster, "label") as label, \
                 mock.patch.object(poster, "draw_portrait") as draw:
                rows = [{"rank": rank, "points": 7 - rank, "name": str(index)}
                        for rank, count in enumerate(counts, 1) for index in range(count)]
                result = poster.render_standings_poster(day=TODAY, standings=rows, names="full", tahfiz_id=1)
                with Image.open(BytesIO(result)) as image:
                    extension = image.height - poster.HEIGHT
                    self.assertEqual(extension > 0, counts == (0, 60, 0))
                self.assertEqual([call.args[2] for call in draw.call_args_list], rows)
                for call in draw.call_args_list:
                    left, top, right, bottom = poster.PORTRAIT_AREAS[call.args[2]["rank"]]
                    x, y, w, h = call.args[1]
                    self.assertTrue(left <= x < x + w <= right)
                    self.assertTrue(top <= y < y + h <= bottom + extension)
                    self.assertEqual(w, h)
                    self.assertGreaterEqual(w, poster.MIN_PORTRAIT_SIZE)
                    if counts == (6, 2, 2):
                        self.assertGreaterEqual(w, 180 if call.args[2]["rank"] == 1 else 270)
                labels = [call.args[3] for call in label.call_args_list]
                title, hadith = [call.args for call in label.call_args_list if call.args[3] in ("رجال الفجر", poster.HADITH)]
                self.assertEqual(title[2], hadith[2])
                self.assertLess(title[2], poster.HEADER_HEIGHT)
                self.assertIn("حديث شريف", labels)
                self.assertNotIn("المركز الأول", labels)

    @staticmethod
    def ranked(points):
        levels = sorted(set(points), reverse=True)
        return [{"points": p, "rank": levels.index(p) + 1} for p in points]

    def test_poster_shows_three_distinct_score_levels_including_ties(self):
        shown = lambda points: [r["points"] for r in cw.poster_rows(self.ranked(points))]
        self.assertEqual(shown([9, 8, 8, 7, 6, 0]), [9, 8, 8, 7])
        self.assertEqual(shown([9, 8, 7, 7, 7, 6, 0]), [9, 8, 7, 7, 7])
        self.assertEqual(shown([3, 0, 0]), [3])
