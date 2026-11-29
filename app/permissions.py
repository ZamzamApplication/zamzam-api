"""Fine-grained, per-tahfiz permissions grouped into named roles.

A member's effective permissions are the union of the permissions of every
``TahfizRole`` linked to their membership.  Memberships that have no role
links yet (rows created before the roles migration, or by legacy code paths)
fall back to the tahfiz's system role matching their legacy ``role`` column,
so access never silently disappears.
"""
from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import MembershipRole, TahfizRole, UserRole, UserTahfizMembership


@dataclass(frozen=True)
class PermissionDef:
    key: str
    label: str
    area: str


AREAS: list[tuple[str, str]] = [
    ("finance", "المالية"),
    ("competitions", "المسابقات"),
    ("halaqat", "التحفيظ والحلقات"),
    ("students", "الطلاب"),
    ("reports", "التقارير"),
    ("trips", "الرحلات"),
    ("administration", "الإدارة"),
]

PERMISSION_DEFS: list[PermissionDef] = [
    PermissionDef("finance.view", "عرض المالية", "finance"),
    PermissionDef("finance.manage", "إدارة المالية", "finance"),
    PermissionDef("competitions.view", "عرض المسابقات", "competitions"),
    PermissionDef("competitions.score", "تسجيل نتائج المسابقات", "competitions"),
    PermissionDef("competitions.manage", "إدارة المسابقات", "competitions"),
    PermissionDef("halaqat.view", "عرض الحلقات", "halaqat"),
    PermissionDef("halaqat.record", "تسجيل الحضور والتسميع", "halaqat"),
    PermissionDef("halaqat.manage", "إدارة الحلقات", "halaqat"),
    PermissionDef("students.view", "عرض الطلاب", "students"),
    PermissionDef("students.manage", "إدارة الطلاب", "students"),
    PermissionDef("registration.manage", "طلبات التسجيل", "students"),
    PermissionDef("reports.view", "عرض التقارير", "reports"),
    PermissionDef("trips.view", "عرض الرحلات", "trips"),
    PermissionDef("trips.manage", "إدارة الرحلات", "trips"),
    PermissionDef("staff.manage", "إدارة الطاقم والأدوار", "administration"),
    PermissionDef("settings.manage", "إعدادات التحفيظ", "administration"),
    PermissionDef("audit.view", "سجل التدقيق", "administration"),
    PermissionDef("data.export", "تصدير البيانات", "administration"),
]

PERMISSIONS: dict[str, PermissionDef] = {item.key: item for item in PERMISSION_DEFS}
ALL_PERMISSIONS: frozenset[str] = frozenset(PERMISSIONS)

# A permission on the left always brings the ones on the right with it.
IMPLIES: dict[str, tuple[str, ...]] = {
    "finance.manage": ("finance.view",),
    "competitions.manage": ("competitions.view", "competitions.score"),
    "competitions.score": ("competitions.view",),
    "halaqat.manage": ("halaqat.view", "halaqat.record"),
    "halaqat.record": ("halaqat.view",),
    "students.manage": ("students.view",),
    "trips.manage": ("trips.view",),
}

SYSTEM_ADMIN = "admin"
SYSTEM_SHEIKH = "sheikh"
SYSTEM_AUDITOR = "auditor"

SYSTEM_ROLE_DEFAULTS: dict[str, tuple[str, list[str]]] = {
    SYSTEM_ADMIN: ("مدير", sorted(ALL_PERMISSIONS)),
    SYSTEM_SHEIKH: (
        "شيخ",
        ["competitions.score", "competitions.view", "halaqat.record", "halaqat.view", "reports.view"],
    ),
    SYSTEM_AUDITOR: ("مدقق مالي", ["finance.view"]),
}

LEGACY_ROLE_TO_SYSTEM_KEY: dict[UserRole, str] = {
    UserRole.admin: SYSTEM_ADMIN,
    UserRole.super_admin: SYSTEM_ADMIN,
    UserRole.sheikh: SYSTEM_SHEIKH,
    UserRole.auditor: SYSTEM_AUDITOR,
}

# Old clients still read these coarse flags from /auth/me.
LEGACY_CAPABILITIES: list[tuple[str, str]] = [
    ("tenant_admin", "staff.manage"),
    ("attendance_editor", "halaqat.record"),
    ("report_viewer", "reports.view"),
]


def legacy_role_permissions(role: UserRole | None) -> frozenset[str]:
    key = LEGACY_ROLE_TO_SYSTEM_KEY.get(role) if role is not None else None
    return frozenset(SYSTEM_ROLE_DEFAULTS[key][1]) if key else frozenset()


class UnknownPermission(ValueError):
    pass


def normalize_permissions(values: Iterable[str]) -> list[str]:
    """Validate keys and close the set under ``IMPLIES``; returns a sorted list."""
    result: set[str] = set()
    pending = list(values)
    while pending:
        key = pending.pop()
        if key not in PERMISSIONS:
            raise UnknownPermission(key)
        if key in result:
            continue
        result.add(key)
        pending.extend(IMPLIES.get(key, ()))
    return sorted(result)


def parse_permissions(raw: str | None) -> frozenset[str]:
    try:
        value = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return frozenset()
    if not isinstance(value, list):
        return frozenset()
    return frozenset(item for item in value if isinstance(item, str) and item in PERMISSIONS)


def dump_permissions(values: Iterable[str]) -> str:
    return json.dumps(sorted(set(values)))


def legacy_role_for(*, holds_admin: bool, permissions: frozenset[str], sheikh_id: int | None) -> UserRole:
    """Coarse role kept on memberships/invitations for clients that predate permissions."""
    if holds_admin:
        return UserRole.admin
    if sheikh_id is not None or "halaqat.record" in permissions or "halaqat.view" in permissions:
        return UserRole.sheikh
    if permissions and permissions <= {"finance.view", "finance.manage"}:
        return UserRole.auditor
    return UserRole.sheikh


def legacy_capabilities(permissions: frozenset[str], *, platform_admin: bool = False, holds_admin: bool = False) -> list[str]:
    """Old clients treat ``tenant_admin`` as the full admin UI, so only real admins get it."""
    if platform_admin:
        return ["platform_admin"]
    return [
        name for name, key in LEGACY_CAPABILITIES
        if key in permissions and (name != "tenant_admin" or holds_admin)
    ]


async def ensure_system_roles(db: AsyncSession, tahfiz_id: int) -> dict[str, TahfizRole]:
    """Create the built-in roles for a tahfiz if missing; returns them by system key."""
    rows = (await db.execute(
        select(TahfizRole).where(TahfizRole.tahfiz_id == tahfiz_id, TahfizRole.system_key.is_not(None))
    )).scalars().all()
    by_key = {row.system_key: row for row in rows}
    taken_names = set((await db.execute(
        select(TahfizRole.name).where(TahfizRole.tahfiz_id == tahfiz_id)
    )).scalars().all())
    for key, (name, permissions) in SYSTEM_ROLE_DEFAULTS.items():
        if key in by_key:
            continue
        final_name = name
        suffix = 2
        while final_name in taken_names:
            final_name = f"{name} {suffix}"
            suffix += 1
        role = TahfizRole(
            tahfiz_id=tahfiz_id,
            name=final_name,
            system_key=key,
            permissions=dump_permissions(permissions),
        )
        try:
            async with db.begin_nested():
                db.add(role)
                await db.flush()
        except IntegrityError:
            # A concurrent request seeded it first; use theirs.
            role = await db.scalar(
                select(TahfizRole).where(TahfizRole.tahfiz_id == tahfiz_id, TahfizRole.system_key == key)
            )
            if role is None:
                raise
        taken_names.add(role.name)
        by_key[key] = role
    return by_key


async def system_role(db: AsyncSession, tahfiz_id: int, key: str) -> TahfizRole:
    return (await ensure_system_roles(db, tahfiz_id))[key]


async def membership_roles(db: AsyncSession, membership_id: int) -> list[TahfizRole]:
    return list((await db.execute(
        select(TahfizRole)
        .join(MembershipRole, MembershipRole.tahfiz_role_id == TahfizRole.id)
        .where(MembershipRole.membership_id == membership_id)
        .order_by(TahfizRole.id)
    )).scalars().all())


async def roles_by_membership(db: AsyncSession, membership_ids: Iterable[int]) -> dict[int, list[TahfizRole]]:
    ids = list(set(membership_ids))
    result: dict[int, list[TahfizRole]] = {membership_id: [] for membership_id in ids}
    if not ids:
        return result
    rows = (await db.execute(
        select(MembershipRole.membership_id, TahfizRole)
        .join(TahfizRole, TahfizRole.id == MembershipRole.tahfiz_role_id)
        .where(MembershipRole.membership_id.in_(ids))
        .order_by(TahfizRole.id)
    )).all()
    for membership_id, role in rows:
        result[membership_id].append(role)
    return result


@dataclass(frozen=True)
class ResolvedAccess:
    permissions: frozenset[str]
    roles: tuple[TahfizRole, ...]
    holds_admin: bool


async def resolve_membership_access(
    db: AsyncSession,
    *,
    tahfiz_id: int,
    membership: UserTahfizMembership | None,
    legacy_role: UserRole | None,
    roles: list[TahfizRole] | None = None,
) -> ResolvedAccess:
    if roles is None:
        roles = await membership_roles(db, membership.id) if membership is not None and membership.id else []
    if roles:
        permissions: set[str] = set()
        for role in roles:
            permissions |= parse_permissions(role.permissions)
            if role.system_key == SYSTEM_ADMIN:
                permissions |= ALL_PERMISSIONS
        return ResolvedAccess(
            permissions=frozenset(permissions),
            roles=tuple(roles),
            holds_admin=any(role.system_key == SYSTEM_ADMIN for role in roles),
        )
    if legacy_role is None:
        return ResolvedAccess(frozenset(), (), False)
    key = LEGACY_ROLE_TO_SYSTEM_KEY.get(legacy_role)
    if key is None:
        return ResolvedAccess(frozenset(), (), False)
    if key == SYSTEM_ADMIN:
        return ResolvedAccess(ALL_PERMISSIONS, (), True)
    existing = await db.scalar(
        select(TahfizRole).where(TahfizRole.tahfiz_id == tahfiz_id, TahfizRole.system_key == key)
    )
    if existing is not None:
        return ResolvedAccess(parse_permissions(existing.permissions), (existing,), False)
    return ResolvedAccess(frozenset(SYSTEM_ROLE_DEFAULTS[key][1]), (), False)


async def set_membership_roles(db: AsyncSession, membership: UserTahfizMembership, roles: list[TahfizRole]) -> None:
    """Replace a membership's role links and refresh its legacy role column."""
    await db.execute(MembershipRole.__table__.delete().where(MembershipRole.membership_id == membership.id))
    for role in roles:
        db.add(MembershipRole(membership_id=membership.id, tahfiz_role_id=role.id))
    permissions: set[str] = set()
    for role in roles:
        permissions |= parse_permissions(role.permissions)
    holds_admin = any(role.system_key == SYSTEM_ADMIN for role in roles)
    membership.role = legacy_role_for(
        holds_admin=holds_admin,
        permissions=frozenset(permissions),
        sheikh_id=membership.sheikh_id,
    )
    await db.flush()


def role_json(role: TahfizRole, *, member_count: int | None = None) -> dict:
    data = {
        "id": role.id,
        "name": role.name,
        "system_key": role.system_key,
        "permissions": sorted(ALL_PERMISSIONS) if role.system_key == SYSTEM_ADMIN else sorted(parse_permissions(role.permissions)),
        "locked": role.system_key == SYSTEM_ADMIN,
        "deletable": role.system_key is None,
    }
    if member_count is not None:
        data["member_count"] = member_count
    return data


def role_summary(role: TahfizRole) -> dict:
    return {"id": role.id, "name": role.name, "system_key": role.system_key}


def catalog_json() -> dict:
    return {
        "areas": [{"key": key, "label": label} for key, label in AREAS],
        "permissions": [
            {"key": item.key, "label": item.label, "area": item.area, "implies": list(IMPLIES.get(item.key, ()))}
            for item in PERMISSION_DEFS
        ],
    }
