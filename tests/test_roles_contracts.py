"""End-to-end contracts for named roles, assignments and their guardrails."""
import tempfile
import unittest
from pathlib import Path

from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database import Base, get_db
from app.main import app
from app.models import (
    AuditLog,
    MembershipRole,
    Sheikh,
    Student,
    Tahfiz,
    TahfizRole,
    TahfizStatus,
    User,
    UserRole,
    UserTahfizMembership,
)
from app.permissions import ensure_system_roles, set_membership_roles
from app.routers.auth import create_access_token


def token_for(user_id: int) -> dict:
    token = create_access_token({"sub": str(user_id), "uid": user_id, "username": f"u{user_id}", "role": "admin"})
    return {"Authorization": f"Bearer {token}", "X-Tahfiz-ID": "1"}


class RoleContractTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="zamzam-roles-")
        self.engine = create_async_engine(f"sqlite+aiosqlite:///{Path(self.temporary.name) / 'test.db'}")
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with self.sessions() as db:
            db.add(Tahfiz(id=1, name="الأولى", status=TahfizStatus.active, owner_user_id=10))
            db.add(Tahfiz(id=2, name="الثانية", status=TahfizStatus.active))
            await db.flush()
            db.add_all([
                Sheikh(id=1, name="الشيخ أحمد", tahfiz_id=1),
                Sheikh(id=2, name="الشيخ علي", tahfiz_id=1),
                Student(id=101, name="طالب أحمد", tahfiz_id=1, sheikh_id=1),
                Student(id=102, name="طالب علي", tahfiz_id=1, sheikh_id=2),
            ])
            users = {
                10: UserRole.admin,   # owner
                11: UserRole.sheikh,  # sheikh linked to sheikh 1
                12: UserRole.auditor,
                13: UserRole.sheikh,  # becomes a non-admin staff manager
                14: UserRole.admin,   # second admin
            }
            for user_id, role in users.items():
                db.add(User(id=user_id, username=f"u{user_id}", password_hash="x", role=role,
                            tahfiz_id=1, default_tahfiz_id=1, is_active=True))
            await db.flush()
            system = await ensure_system_roles(db, 1)
            self.system_ids = {key: role.id for key, role in system.items()}
            self.memberships = {}
            for user_id, role in users.items():
                membership = UserTahfizMembership(
                    user_id=user_id, tahfiz_id=1, role=role, is_active=True,
                    sheikh_id=1 if user_id == 11 else None,
                )
                db.add(membership)
                await db.flush()
                self.memberships[user_id] = membership.id
                key = {UserRole.admin: "admin", UserRole.sheikh: "sheikh", UserRole.auditor: "auditor"}[role]
                await set_membership_roles(db, membership, [system[key]])
            # User 13: staff manager without admin.
            staff = TahfizRole(tahfiz_id=1, name="مشرف الطاقم",
                               permissions='["staff.manage", "students.view"]')
            db.add(staff)
            await db.flush()
            self.staff_role_id = staff.id
            staff_membership = await db.get(UserTahfizMembership, self.memberships[13])
            await set_membership_roles(db, staff_membership, [staff])
            await db.commit()

        async def override_db():
            async with self.sessions() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
        self.owner = token_for(10)
        self.sheikh = token_for(11)
        self.auditor = token_for(12)
        self.staff = token_for(13)

    async def asyncTearDown(self):
        await self.client.aclose()
        app.dependency_overrides.clear()
        await self.engine.dispose()
        self.temporary.cleanup()

    async def create_role(self, name, permissions, headers=None):
        return await self.client.post("/roles", headers=headers or self.owner, json={"name": name, "permissions": permissions})

    async def set_roles(self, user_id, role_ids, headers=None, **extra):
        return await self.client.put(f"/users/{user_id}", headers=headers or self.owner, json={"role_ids": role_ids, **extra})

    async def me(self, headers):
        response = await self.client.get("/auth/me", headers=headers)
        self.assertEqual(response.status_code, 200)
        return response.json()

    async def test_catalog_and_listing_show_system_roles_with_member_counts(self):
        catalog = await self.client.get("/roles/catalog", headers=self.sheikh)
        self.assertEqual(catalog.status_code, 200)
        self.assertIn("finance.manage", {item["key"] for item in catalog.json()["permissions"]})

        listing = await self.client.get("/roles", headers=self.owner)
        self.assertEqual(listing.status_code, 200)
        by_key = {role["system_key"]: role for role in listing.json()}
        self.assertEqual(by_key["admin"]["member_count"], 2)
        self.assertEqual(by_key["sheikh"]["member_count"], 1)
        self.assertTrue(by_key["admin"]["locked"])
        self.assertFalse(by_key["sheikh"]["deletable"])
        self.assertEqual((await self.client.get("/roles", headers=self.sheikh)).status_code, 403)

    async def test_me_reports_permissions_roles_and_legacy_fields(self):
        sheikh = await self.me(self.sheikh)
        self.assertEqual(sheikh["role"], "sheikh")
        self.assertEqual([role["system_key"] for role in sheikh["roles"]], ["sheikh"])
        self.assertIn("halaqat.record", sheikh["permissions"])
        self.assertNotIn("students.view", sheikh["permissions"])
        self.assertEqual(sheikh["capabilities"], ["attendance_editor", "report_viewer"])
        self.assertEqual(sheikh["memberships"][0]["roles"][0]["name"], "شيخ")

        owner = await self.me(self.owner)
        self.assertEqual(set(owner["permissions"]), set(catalog["key"] for catalog in (
            await self.client.get("/roles/catalog", headers=self.owner)).json()["permissions"]))
        self.assertIn("tenant_admin", owner["capabilities"])

    async def test_custom_role_normalizes_and_grants_exactly_its_permissions(self):
        created = await self.create_role("محاسب", ["finance.manage"])
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json()["permissions"], ["finance.manage", "finance.view"])
        self.assertEqual((await self.create_role("محاسب", ["finance.view"])).status_code, 409)
        unknown = await self.create_role("x", ["finance.everything"])
        self.assertEqual(unknown.status_code, 422)

        accountant = created.json()["id"]
        self.assertEqual((await self.set_roles(12, [accountant])).status_code, 200)
        self.assertEqual((await self.client.get("/finance/overview", headers=self.auditor)).status_code, 200)
        expense = await self.client.post("/finance/expenses", headers=self.auditor, json={
            "amount_minor": 1000, "category": "أخرى", "spent_on": "2026-11-01", "description": "x",
        })
        self.assertNotEqual(expense.status_code, 403)
        for path in ("/sessions/all", "/students", "/roles", "/tahfiz/settings"):
            self.assertEqual((await self.client.get(path, headers=self.auditor)).status_code, 403, path)

    async def test_finance_managers_edit_expense_categories_without_settings_access(self):
        accountant = (await self.create_role("محاسب", ["finance.manage"])).json()["id"]
        await self.set_roles(12, [accountant])
        categories = [{"id": "rent", "label": "إيجار", "enabled": True}, {"id": "other", "label": "أخرى", "enabled": False}]
        response = await self.client.put("/finance/expense-categories", headers=self.auditor, json={"expense_categories": categories})
        self.assertEqual(response.status_code, 200, response.text)
        settings = await self.client.get("/finance/settings", headers=self.auditor)
        self.assertEqual([item["id"] for item in settings.json()["expense_categories"]][:1], ["rent"])
        self.assertEqual((await self.client.get("/tahfiz/settings", headers=self.auditor)).status_code, 403)
        disabled = [{"id": "rent", "label": "إيجار", "enabled": False}]
        bad = await self.client.put("/finance/expense-categories", headers=self.auditor, json={"expense_categories": disabled})
        self.assertEqual(bad.status_code, 400)
        viewer = await self.client.put("/finance/expense-categories", headers=self.sheikh, json={"expense_categories": categories})
        self.assertEqual(viewer.status_code, 403)

    async def test_halaqat_managers_see_all_students_and_viewers_cannot_score(self):
        manager = (await self.create_role("مشرف الحلقات", ["halaqat.manage"])).json()["id"]
        await self.set_roles(11, [manager])
        students = await self.client.get("/students", headers=self.sheikh)
        self.assertEqual(students.status_code, 200)
        self.assertEqual({row["id"] for row in students.json()}, {101, 102})
        self.assertEqual((await self.client.get("/student-categories", headers=self.sheikh)).status_code, 200)
        self.assertEqual((await self.client.post("/students", headers=self.sheikh, json={"name": "x"})).status_code, 403)

    async def test_multiple_roles_union_permissions_and_keep_student_scope(self):
        accountant = (await self.create_role("محاسب", ["finance.view"])).json()["id"]
        response = await self.set_roles(11, [self.system_ids["sheikh"], accountant])
        self.assertEqual(response.status_code, 200)
        self.assertEqual({role["id"] for role in response.json()["roles"]}, {self.system_ids["sheikh"], accountant})

        self.assertEqual((await self.client.get("/finance/overview", headers=self.sheikh)).status_code, 200)
        self.assertEqual((await self.client.get("/sessions/all", headers=self.sheikh)).status_code, 200)
        self.assertEqual((await self.client.get("/students", headers=self.sheikh)).status_code, 403)
        own = await self.client.get("/students/101/profile", headers=self.sheikh)
        other = await self.client.get("/students/102/profile", headers=self.sheikh)
        self.assertEqual(own.status_code, 200)
        self.assertEqual(other.status_code, 404)

    async def test_students_manage_lifts_the_sheikh_scope(self):
        supervisor = (await self.create_role("مشرف", ["students.manage", "halaqat.record"])).json()["id"]
        await self.set_roles(11, [supervisor])
        self.assertEqual((await self.client.get("/students/102/profile", headers=self.sheikh)).status_code, 200)

    async def test_staff_manager_cannot_escalate(self):
        # Cannot create a role with permissions they do not hold.
        denied = await self.create_role("مالية", ["finance.view"], headers=self.staff)
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(denied.json()["detail"]["code"], "cannot_grant_permission")
        allowed = await self.create_role("مشاهد", ["students.view"], headers=self.staff)
        self.assertEqual(allowed.status_code, 201)
        viewer = await self.client.post("/users", headers=self.staff, json={
            "username": "viewer", "password": "password-123", "role_ids": [allowed.json()["id"]],
        })
        self.assertEqual(viewer.status_code, 200)
        viewer_id = viewer.json()["id"]
        # Cannot hand out the admin role or a role with permissions they lack.
        admin = await self.set_roles(viewer_id, [self.system_ids["admin"]], headers=self.staff)
        self.assertEqual(admin.json()["detail"]["code"], "admin_role_required")
        sheikh = await self.set_roles(viewer_id, [self.system_ids["sheikh"]], headers=self.staff)
        self.assertEqual(sheikh.json()["detail"]["code"], "cannot_grant_permission")
        create_sheikh = await self.client.post("/users", headers=self.staff, json={
            "username": "sneaky", "password": "password-123", "role_ids": [self.system_ids["sheikh"]],
        })
        self.assertEqual(create_sheikh.status_code, 403)
        # Cannot manage members who hold permissions they lack.
        self.assertEqual((await self.set_roles(12, [allowed.json()["id"]], headers=self.staff)).status_code, 403)
        # Cannot touch an admin (password, roles) or remove them.
        password = await self.client.put("/users/14", headers=self.staff, json={"password": "new-password-123"})
        self.assertEqual(password.status_code, 403)
        self.assertEqual((await self.client.delete("/users/14", headers=self.staff)).status_code, 403)
        # Cannot change their own roles, even to something they could grant.
        own = await self.set_roles(13, [allowed.json()["id"]], headers=self.staff)
        self.assertEqual(own.json()["detail"]["code"], "cannot_change_own_roles")
        # Cannot edit a role more powerful than themselves.
        edit = await self.client.put(f"/roles/{self.system_ids['sheikh']}", headers=self.staff, json={"name": "x"})
        self.assertEqual(edit.status_code, 403)

    async def test_admin_role_is_locked_and_built_in_roles_cannot_be_deleted(self):
        locked = await self.client.put(f"/roles/{self.system_ids['admin']}", headers=self.owner, json={"name": "x"})
        self.assertEqual(locked.json()["detail"]["code"], "role_locked")
        for key in ("admin", "sheikh", "auditor"):
            response = await self.client.delete(f"/roles/{self.system_ids[key]}", headers=self.owner)
            self.assertEqual(response.json()["detail"]["code"], "role_protected", key)
        renamed = await self.client.put(f"/roles/{self.system_ids['sheikh']}", headers=self.owner,
                                        json={"name": "معلم", "permissions": ["halaqat.record", "reports.view"]})
        self.assertEqual(renamed.status_code, 200)
        self.assertEqual(renamed.json()["permissions"], ["halaqat.record", "halaqat.view", "reports.view"])
        # The edit applies to every holder immediately.
        self.assertEqual((await self.client.get("/competitions", headers=self.sheikh)).status_code, 403)

    async def test_role_in_use_cannot_be_deleted_until_reassigned(self):
        role_id = (await self.create_role("مؤقت", ["reports.view"])).json()["id"]
        await self.set_roles(12, [role_id])
        blocked = await self.client.delete(f"/roles/{role_id}", headers=self.owner)
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.json()["detail"]["members"], [{"id": 12, "username": "u12"}])
        await self.set_roles(12, [self.system_ids["auditor"]])
        self.assertEqual((await self.client.delete(f"/roles/{role_id}", headers=self.owner)).status_code, 200)
        async with self.sessions() as db:
            self.assertIsNone(await db.get(TahfizRole, role_id))
            actions = set((await db.execute(select(AuditLog.action))).scalars())
        self.assertTrue({"role.created", "role.deleted", "member.roles_changed"} <= actions)

    async def test_owner_and_last_admin_keep_the_admin_role(self):
        owner = await self.set_roles(10, [self.system_ids["sheikh"]], headers=token_for(14))
        self.assertEqual(owner.json()["detail"]["code"], "owner_must_stay_admin")
        # Without an owner on record, the last admin is still protected.
        async with self.sessions() as db:
            tahfiz = await db.get(Tahfiz, 1)
            tahfiz.owner_user_id = None
            await db.commit()
        self.assertEqual((await self.set_roles(14, [self.system_ids["sheikh"]])).status_code, 200)
        last = await self.set_roles(10, [self.system_ids["sheikh"]], headers=token_for(14))
        self.assertEqual(last.status_code, 403)  # 14 is no longer an admin
        async with self.sessions() as db:
            count = await db.scalar(select(func.count()).select_from(MembershipRole).where(
                MembershipRole.tahfiz_role_id == self.system_ids["admin"]))
        self.assertEqual(count, 1)

    async def test_roles_must_belong_to_the_tahfiz(self):
        async with self.sessions() as db:
            other = await ensure_system_roles(db, 2)
            await db.commit()
            foreign_id = other["admin"].id
        response = await self.set_roles(12, [foreign_id])
        self.assertEqual(response.status_code, 404)
        self.assertEqual((await self.set_roles(12, [])).status_code, 422)

    async def test_legacy_single_role_requests_still_work(self):
        created = await self.client.post("/users", headers=self.owner, json={
            "username": "legacy-auditor", "password": "password-123", "role": "auditor",
        })
        self.assertEqual(created.status_code, 200)
        self.assertEqual(created.json()["role"], "auditor")
        self.assertEqual([role["system_key"] for role in created.json()["roles"]], ["auditor"])
        promoted = await self.client.put(f"/users/{created.json()['id']}", headers=self.owner, json={"role": "sheikh"})
        self.assertEqual([role["system_key"] for role in promoted.json()["roles"]], ["sheikh"])

    async def test_invitation_carries_roles_through_registration(self):
        role_id = (await self.create_role("مشرف مسابقات", ["competitions.manage"])).json()["id"]
        invitation = await self.client.post("/invitations/", headers=self.owner, json={
            "role_ids": [role_id], "expires_hours": 24,
        })
        self.assertEqual(invitation.status_code, 200)
        token = invitation.json()["token"]
        preview = await self.client.get(f"/invitations/preview/{token}")
        self.assertEqual([role["name"] for role in preview.json()["roles"]], ["مشرف مسابقات"])
        listed = await self.client.get("/invitations/", headers=self.owner)
        self.assertEqual(listed.json()[0]["roles"][0]["id"], role_id)
        # Staff managers cannot invite with roles beyond their own permissions.
        denied = await self.client.post("/invitations/", headers=self.staff, json={"role_ids": [role_id]})
        self.assertEqual(denied.status_code, 403)

        registered = await self.client.post(f"/invitations/register/{token}", json={
            "username": "competition-lead", "password": "password-123",
        })
        self.assertEqual(registered.status_code, 200)
        headers = {"Authorization": f"Bearer {registered.json()['access_token']}", "X-Tahfiz-ID": "1"}
        me = await self.me(headers)
        self.assertEqual([role["id"] for role in me["roles"]], [role_id])
        self.assertIn("competitions.manage", me["permissions"])
        self.assertEqual((await self.client.get("/competitions/students", headers=headers)).status_code, 200)
        self.assertEqual((await self.client.get("/sessions/all", headers=headers)).status_code, 403)

    async def test_signup_seeds_system_roles_and_makes_the_owner_admin(self):
        response = await self.client.post("/auth/signup", json={
            "username": "new-owner", "password": "password-123", "tahfiz_name": "تحفيظ جديد",
            "attendance_statuses": ["حاضر", "غائب"], "present_status": "حاضر", "absent_status": "غائب",
            "session_name_options": ["الصباحية"],
        })
        self.assertEqual(response.status_code, 201, response.text)
        tahfiz_id = response.json()["tahfiz_id"]
        async with self.sessions() as db:
            keys = set((await db.execute(select(TahfizRole.system_key).where(TahfizRole.tahfiz_id == tahfiz_id))).scalars())
            owner_roles = (await db.execute(
                select(TahfizRole.system_key)
                .join(MembershipRole, MembershipRole.tahfiz_role_id == TahfizRole.id)
                .join(UserTahfizMembership, UserTahfizMembership.id == MembershipRole.membership_id)
                .join(User, User.id == UserTahfizMembership.user_id)
                .where(User.username == "new-owner")
            )).scalars().all()
        self.assertEqual(keys, {"admin", "sheikh", "auditor"})
        self.assertEqual(owner_roles, ["admin"])


    async def test_legacy_role_echo_keeps_custom_roles_and_self_edits_work(self):
        custom = (await self.create_role("مشرف مسابقات", ["competitions.manage"])).json()["id"]
        assigned = await self.set_roles(12, [custom])
        legacy = assigned.json()["role"]
        # Old clients send the unchanged legacy role with every edit.
        renamed = await self.client.put("/users/12", headers=self.owner, json={"username": "renamed", "role": legacy})
        self.assertEqual(renamed.status_code, 200)
        self.assertEqual([role["id"] for role in renamed.json()["roles"]], [custom])
        # Members with staff.manage can edit their own profile while echoing their legacy role.
        me = await self.client.put("/users/13", headers=self.staff, json={"username": "self-renamed", "role": "sheikh"})
        self.assertEqual(me.status_code, 200, me.text)
        self.assertEqual([role["id"] for role in me.json()["roles"]], [self.staff_role_id])

    async def test_finance_only_members_cannot_list_sheikh_contacts(self):
        response = await self.client.get("/sheikhs", headers=self.auditor)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["detail"]["code"], "permission_required")
        self.assertEqual((await self.client.get("/sheikhs", headers=self.sheikh)).status_code, 200)
        self.assertEqual((await self.client.get("/finance/settings", headers=self.auditor)).status_code, 200)

    async def test_unlinked_legacy_members_are_protected_like_linked_ones(self):
        async with self.sessions() as db:
            await db.execute(MembershipRole.__table__.delete().where(
                MembershipRole.membership_id == self.memberships[12]))
            await db.commit()
        password = await self.client.put("/users/12", headers=self.staff, json={"password": "taken-over-123"})
        self.assertEqual(password.status_code, 403)
        self.assertEqual((await self.client.delete("/users/12", headers=self.staff)).status_code, 403)
        # The fallback still grants the legacy auditor access.
        self.assertEqual((await self.client.get("/finance/overview", headers=self.auditor)).status_code, 200)

    async def test_editing_a_role_refreshes_holders_legacy_role(self):
        role_id = (await self.create_role("محاسب", ["finance.view"])).json()["id"]
        self.assertEqual((await self.set_roles(12, [role_id])).json()["role"], "auditor")
        await self.client.put(f"/roles/{role_id}", headers=self.owner, json={"permissions": ["finance.view", "halaqat.record"]})
        users = {user["id"]: user for user in (await self.client.get("/users", headers=self.owner)).json()}
        self.assertEqual(users[12]["role"], "sheikh")
        self.assertEqual((await self.me(self.auditor))["role"], "sheikh")

    async def test_tenant_admin_capability_is_only_for_admins(self):
        self.assertNotIn("tenant_admin", (await self.me(self.staff))["capabilities"])
        self.assertIn("tenant_admin", (await self.me(self.owner))["capabilities"])

    async def test_permission_errors_name_what_is_missing(self):
        response = await self.client.get("/users", headers=self.sheikh)
        self.assertEqual(response.json()["detail"]["permission"], "staff.manage")
        self.assertEqual(response.json()["detail"]["missing"], ["staff.manage"])

    async def test_legacy_admin_invitation_still_cannot_be_linked_to_a_sheikh(self):
        response = await self.client.post("/invitations/", headers=self.owner, json={"role": "admin", "sheikh_id": 1})
        self.assertEqual(response.status_code, 400)


class RolesMigrationTests(unittest.TestCase):
    def alembic(self, database: Path, *args: str):
        import os
        import subprocess
        import sys
        result = subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=Path(__file__).resolve().parents[1],
            env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{database}"},
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_existing_memberships_and_invitations_map_to_built_in_roles(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as path:
            database = Path(path) / "roles.db"
            self.alembic(database, "upgrade", "20261129_40")
            with sqlite3.connect(database) as conn:
                def insert(table, **values):
                    for _, name, kind, notnull, default, pk in conn.execute(f"PRAGMA table_info({table})"):
                        if name in values or not notnull or default is not None or pk:
                            continue
                        kind = (kind or "").upper()
                        values[name] = (
                            0 if any(word in kind for word in ("INT", "BOOL")) else
                            "2026-01-01 00:00:00" if "DATE" in kind else
                            "[]" if kind == "TEXT" else "x"
                        )
                    columns = ", ".join(values)
                    marks = ", ".join("?" for _ in values)
                    conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({marks})", tuple(values.values()))

                insert("tahfiz", id=1, name="T", status="active")
                for user_id, role in ((1, "admin"), (2, "sheikh"), (3, "auditor")):
                    insert("users", id=user_id, username=f"u{user_id}", role=role, is_active=1)
                    insert("user_tahfiz_memberships", user_id=user_id, tahfiz_id=1, role=role, is_active=1)
                insert("tahfiz_invitations", tahfiz_id=1, token_hash="h", role="sheikh", created_by_id=1,
                       expires_at="2099-01-01 00:00:00")
            self.alembic(database, "upgrade", "head")
            self.alembic(database, "upgrade", "head")
            with sqlite3.connect(database) as conn:
                roles = dict(conn.execute("SELECT system_key, name FROM tahfiz_roles WHERE tahfiz_id = 1"))
                self.assertEqual(roles, {"admin": "مدير", "sheikh": "شيخ", "auditor": "مدقق مالي"})
                links = dict(conn.execute(
                    "SELECT m.user_id, r.system_key FROM membership_roles mr "
                    "JOIN user_tahfiz_memberships m ON m.id = mr.membership_id "
                    "JOIN tahfiz_roles r ON r.id = mr.tahfiz_role_id"
                ))
                self.assertEqual(links, {1: "admin", 2: "sheikh", 3: "auditor"})
                invitation = conn.execute(
                    "SELECT r.system_key FROM invitation_roles ir JOIN tahfiz_roles r ON r.id = ir.tahfiz_role_id"
                ).fetchall()
                self.assertEqual(invitation, [("sheikh",)])
            self.alembic(database, "downgrade", "20261129_40")
            with sqlite3.connect(database) as conn:
                tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                self.assertFalse({"tahfiz_roles", "membership_roles", "invitation_roles"} & tables)


if __name__ == "__main__":
    unittest.main()
