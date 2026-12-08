import unittest
from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database import Base
from app.models import Session as StudySession, Sheikh, Student, StudentStatus, Tahfiz, User, UserRole
from app.routers.auth import TenantContext
from app.routers.sessions import confirm_session, create_session, get_session_attendance, update_session_membership
from app.schemas import CreateSessionRequest, UpdateSessionMembershipRequest
from tests.test_finance_history_and_custom_progress import AsyncSessionAdapter


class SessionAdapter(AsyncSessionAdapter):
    async def refresh(self, row):
        self.session.refresh(row)


class SessionNotEnrolledRosterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine, expire_on_commit=False)
        self.session.add_all([
            Tahfiz(id=1, name="Center", progress_tracking_enabled=False),
            User(id=1, username="admin", password_hash="unused", role=UserRole.admin, tahfiz_id=1),
            Sheikh(id=5, name="Sheikh", tahfiz_id=1),
            Sheikh(id=6, name="Sheikh with only unenrolled students", tahfiz_id=1),
            Student(id=1, name="Enrolled", tahfiz_id=1, sheikh_id=5, status=StudentStatus.enrolled.value),
            Student(id=2, name="Unenrolled", tahfiz_id=1, sheikh_id=5, status=StudentStatus.not_enrolled.value),
            Student(id=3, name="Unenrolled only group", tahfiz_id=1, sheikh_id=6, status=StudentStatus.not_enrolled.value),
            StudySession(id=10, date=date(2026, 10, 1), tahfiz_id=1, is_confirmed=False),
        ])
        self.session.commit()
        self.db = SessionAdapter(self.session)
        self.context = TenantContext(user=self.session.get(User, 1), tahfiz=self.session.get(Tahfiz, 1))

    def tearDown(self):
        self.session.close()
        self.engine.dispose()

    async def test_open_session_includes_not_enrolled_students_for_attendance(self):
        roster = await get_session_attendance(10, db=self.db, context=self.context)
        students = [student for group in roster["sheikh_groups"] for student in group["students"]]
        self.assertEqual({student["id"] for student in students}, {1, 2, 3})
        unenrolled = next(student for student in students if student["id"] == 2)
        self.assertEqual(unenrolled["student_status"], StudentStatus.not_enrolled.value)
        await confirm_session(10, db=self.db, context=self.context)
        confirmed = await get_session_attendance(10, db=self.db, context=self.context)
        group = next(group for group in confirmed["sheikh_groups"] if group["sheikh"]["id"] == 6)
        self.assertEqual([student["id"] for student in group["students"]], [3])

    async def test_create_session_accepts_a_selection_with_both_enrollment_statuses(self):
        self.context.tahfiz.multiple_sessions_per_day_enabled = True
        self.session.commit()
        created = await create_session(
            CreateSessionRequest(session_date=date(2026, 10, 2), student_ids=[1, 3]),
            db=self.db,
            context=self.context,
        )
        roster = await get_session_attendance(created["id"], db=self.db, context=self.context)
        self.assertEqual({student["id"] for group in roster["sheikh_groups"] for student in group["students"]}, {1, 3})

    async def test_membership_accepts_not_enrolled_student_without_sheikh(self):
        self.session.add(StudySession(
            id=11, date=date(2026, 10, 2), tahfiz_id=1, explicit_membership=True, is_confirmed=False,
        ))
        self.session.add(Student(
            id=4, name="No Sheikh", tahfiz_id=1, sheikh_id=None, status=StudentStatus.not_enrolled.value,
        ))
        self.session.commit()
        updated = await update_session_membership(
            11,
            UpdateSessionMembershipRequest(student_ids=[4], expected_version=0),
            db=self.db,
            context=self.context,
        )
        self.assertEqual(updated["student_ids"], [4])
        roster = await get_session_attendance(11, db=self.db, context=self.context)
        group = next(group for group in roster["sheikh_groups"] if group["sheikh"]["name"] == "بدون شيخ")
        self.assertEqual([student["id"] for student in group["students"]], [4])
        self.assertIsNone(group["students"][0]["sheikh_id"])
        self.assertNotIn(group["sheikh"], roster["circle_sheikhs"])


if __name__ == "__main__":
    unittest.main()
