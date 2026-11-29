import tempfile
import unittest

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database import Base, get_db
from app.models import Student, Tahfiz, TahfizStatus, User, UserRole
from app.routers import management
from app.routers.auth import TenantContext, require_permission


class StudentCreateIdempotencyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.engine = create_async_engine(f'sqlite+aiosqlite:///{self.tempdir.name}/idem.db')
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        async with self.sessions() as db:
            one = Tahfiz(id=1, name='تحفيظ', status=TahfizStatus.active)
            two = Tahfiz(id=2, name='آخر', status=TahfizStatus.active)
            admin = User(id=1, username='a', password_hash='x', role=UserRole.admin, tahfiz_id=1)
            other = User(id=2, username='b', password_hash='x', role=UserRole.admin, tahfiz_id=2)
            db.add_all([one, two, admin, other])
            await db.commit()
        self.contexts = {1: TenantContext(user=admin, tahfiz=one), 2: TenantContext(user=other, tahfiz=two)}
        self.current = 1
        app = FastAPI()
        app.include_router(management.router)

        async def database():
            async with self.sessions() as db:
                yield db
        app.dependency_overrides[get_db] = database
        app.dependency_overrides[require_permission("students.manage")] = lambda: self.contexts[self.current]
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url='http://test')

    async def asyncTearDown(self):
        await self.client.aclose()
        await self.engine.dispose()
        self.tempdir.cleanup()

    async def count(self, tahfiz_id):
        async with self.sessions() as db:
            return await db.scalar(select(func.count(Student.id)).where(Student.tahfiz_id == tahfiz_id))

    async def test_retry_with_same_request_id_returns_existing_student(self):
        body = {'name': 'أحمد', 'client_request_id': 'offline-abc12345'}
        first = await self.client.post('/students', json=body)
        second = await self.client.post('/students', json=body)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(first.json()['id'], second.json()['id'])
        self.assertTrue(second.json()['replayed'])
        self.assertEqual(await self.count(1), 1)

    async def test_request_id_is_scoped_per_tahfiz_and_optional(self):
        body = {'name': 'أحمد', 'client_request_id': 'offline-abc12345'}
        await self.client.post('/students', json=body)
        self.current = 2
        other = await self.client.post('/students', json=body)
        self.assertNotIn('replayed', other.json())
        self.assertEqual(await self.count(2), 1)
        self.current = 1
        await self.client.post('/students', json={'name': 'خالد'})
        await self.client.post('/students', json={'name': 'خالد'})
        self.assertEqual(await self.count(1), 3)

    async def test_rejects_malformed_request_id(self):
        response = await self.client.post('/students', json={'name': 'أحمد', 'client_request_id': 'bad id!'})
        self.assertEqual(response.status_code, 422)
