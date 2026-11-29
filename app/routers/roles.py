"""Per-tahfiz named roles and the guardrails for granting them."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import and_, exists, func, not_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import (
    AuditLog,
    InvitationRole,
    MembershipRole,
    TahfizInvitation,
    TahfizRole,
    User,
    UserRole,
    UserTahfizMembership,
)
from app.permissions import (
    ALL_PERMISSIONS,
    SYSTEM_ADMIN,
    LEGACY_ROLE_TO_SYSTEM_KEY,
    UnknownPermission,
    catalog_json,
    dump_permissions,
    ensure_system_roles,
    membership_roles,
    normalize_permissions,
    parse_permissions,
    resolve_membership_access,
    role_json,
    set_membership_roles,
)
from app.routers.auth import TenantContext, get_tenant_context, require_permission
from app.time import utcnow

router = APIRouter(prefix="/roles", tags=["roles"])


class RoleInput(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    permissions: list[str] = Field(min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Role name is required")
        return value


class RoleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    permissions: list[str] | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = " ".join(value.split())
        if not value:
            raise ValueError("Role name is required")
        return value


def http_error(status: int, code: str, message: str, **extra) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message, **extra})


def role_permissions(role: TahfizRole) -> frozenset[str]:
    return ALL_PERMISSIONS if role.system_key == SYSTEM_ADMIN else parse_permissions(role.permissions)


def validated_permissions(values: list[str]) -> list[str]:
    try:
        return normalize_permissions(values)
    except UnknownPermission as error:
        raise http_error(422, "unknown_permission", "صلاحية غير معروفة", permission=str(error)) from error


def assert_can_grant_permissions(context: TenantContext, permissions: frozenset[str] | set[str]) -> None:
    """Nobody can hand out a permission they do not hold themselves."""
    if context.is_platform_admin:
        return
    missing = sorted(set(permissions) - set(context.permissions))
    if missing:
        raise http_error(403, "cannot_grant_permission", "لا يمكنك منح صلاحيات لا تملكها", permissions=missing)


def assert_can_grant_roles(context: TenantContext, roles: list[TahfizRole]) -> None:
    if context.is_platform_admin:
        return
    if any(role.system_key == SYSTEM_ADMIN for role in roles) and not context.holds_admin_role:
        raise http_error(403, "admin_role_required", "منح دور المدير يتطلب أن تكون مديرًا")
    granted: set[str] = set()
    for role in roles:
        granted |= role_permissions(role)
    assert_can_grant_permissions(context, granted)


async def load_tahfiz_roles(db: AsyncSession, tahfiz_id: int, role_ids: list[int]) -> list[TahfizRole]:
    unique_ids = list(dict.fromkeys(role_ids))
    if not unique_ids:
        raise http_error(422, "roles_required", "اختر دورًا واحدًا على الأقل")
    await ensure_system_roles(db, tahfiz_id)
    roles = list((await db.execute(
        select(TahfizRole).where(TahfizRole.tahfiz_id == tahfiz_id, TahfizRole.id.in_(unique_ids))
    )).scalars().all())
    if len(roles) != len(unique_ids):
        raise http_error(404, "role_not_found", "الدور غير موجود في هذا التحفيظ")
    return sorted(roles, key=lambda role: unique_ids.index(role.id))


async def resolve_requested_roles(
    db: AsyncSession,
    tahfiz_id: int,
    *,
    role_ids: list[int] | None,
    legacy_role: str | None,
) -> list[TahfizRole]:
    """Roles from ``role_ids``; older clients may still send a single legacy role name."""
    if role_ids is not None:
        return await load_tahfiz_roles(db, tahfiz_id, role_ids)
    if legacy_role is None:
        raise http_error(422, "roles_required", "اختر دورًا واحدًا على الأقل")
    key = LEGACY_ROLE_TO_SYSTEM_KEY.get(UserRole(legacy_role))
    if key is None or legacy_role == UserRole.super_admin.value:
        raise http_error(400, "invalid_role", "Invalid tenant role")
    return [(await ensure_system_roles(db, tahfiz_id))[key]]


async def assert_can_manage_member(
    db: AsyncSession, context: TenantContext, membership: UserTahfizMembership,
) -> list[TahfizRole]:
    """A member may only be edited or removed by someone who could have granted their access.

    Returns the member's current role links (empty for legacy, unlinked memberships).
    """
    roles = await membership_roles(db, membership.id)
    if roles:
        assert_can_grant_roles(context, roles)
        return roles
    if context.is_platform_admin:
        return []
    access = await resolve_membership_access(
        db, tahfiz_id=membership.tahfiz_id, membership=membership, legacy_role=membership.role, roles=[],
    )
    if access.holds_admin and not context.holds_admin_role:
        raise http_error(403, "admin_role_required", "إدارة المدير تتطلب أن تكون مديرًا")
    assert_can_grant_permissions(context, access.permissions)
    return []


async def refresh_legacy_role(db: AsyncSession, membership: UserTahfizMembership, user: User | None = None) -> None:
    """Recompute the deprecated ``role`` columns that old clients still read."""
    roles = await membership_roles(db, membership.id)
    if not roles:
        return
    await set_membership_roles(db, membership, roles)
    user = user or await db.get(User, membership.user_id)
    if user is not None and user.tahfiz_id == membership.tahfiz_id and user.role != UserRole.super_admin:
        user.role = membership.role


async def refresh_role_holders(db: AsyncSession, role: TahfizRole) -> None:
    memberships = (await db.execute(
        select(UserTahfizMembership)
        .join(MembershipRole, MembershipRole.membership_id == UserTahfizMembership.id)
        .where(MembershipRole.tahfiz_role_id == role.id)
    )).scalars().all()
    for membership in memberships:
        await refresh_legacy_role(db, membership)


def admin_holder_clause(tahfiz_id: int):
    """Active memberships that hold the built-in admin role (or legacy admins without role links yet)."""
    linked_admin = exists().where(
        MembershipRole.membership_id == UserTahfizMembership.id,
        MembershipRole.tahfiz_role_id == TahfizRole.id,
        TahfizRole.system_key == SYSTEM_ADMIN,
    )
    any_link = exists().where(MembershipRole.membership_id == UserTahfizMembership.id)
    return and_(
        UserTahfizMembership.tahfiz_id == tahfiz_id,
        UserTahfizMembership.is_active == True,  # noqa: E712
        linked_admin | (not_(any_link) & (UserTahfizMembership.role == UserRole.admin)),
    )


async def membership_holds_admin(db: AsyncSession, membership: UserTahfizMembership) -> bool:
    return bool(await db.scalar(
        select(func.count(UserTahfizMembership.id)).where(
            UserTahfizMembership.id == membership.id,
            admin_holder_clause(membership.tahfiz_id),
        )
    ))


async def assert_admin_continuity(
    db: AsyncSession,
    *,
    tahfiz_id: int,
    owner_user_id: int | None,
    membership: UserTahfizMembership,
    keeps_admin: bool,
) -> None:
    """Block changes that would strip the owner of admin or leave the tahfiz without any admin."""
    if keeps_admin:
        return
    if owner_user_id is not None and membership.user_id == owner_user_id:
        raise http_error(409, "owner_must_stay_admin", "مالك التحفيظ يجب أن يبقى مديرًا")
    if not await membership_holds_admin(db, membership):
        return
    others = await db.scalar(
        select(func.count(UserTahfizMembership.id)).where(
            admin_holder_clause(tahfiz_id),
            UserTahfizMembership.id != membership.id,
        )
    )
    if not others:
        raise http_error(409, "last_admin", "يجب أن يبقى مدير واحد على الأقل في التحفيظ")


async def role_member_counts(db: AsyncSession, tahfiz_id: int) -> dict[int, int]:
    rows = (await db.execute(
        select(MembershipRole.tahfiz_role_id, func.count(MembershipRole.membership_id))
        .join(UserTahfizMembership, UserTahfizMembership.id == MembershipRole.membership_id)
        .where(UserTahfizMembership.tahfiz_id == tahfiz_id, UserTahfizMembership.is_active == True)  # noqa: E712
        .group_by(MembershipRole.tahfiz_role_id)
    )).all()
    return {role_id: count for role_id, count in rows}


async def get_role(db: AsyncSession, context: TenantContext, role_id: int) -> TahfizRole:
    role = await db.scalar(select(TahfizRole).where(TahfizRole.id == role_id, TahfizRole.tahfiz_id == context.tahfiz_id))
    if role is None:
        raise http_error(404, "role_not_found", "الدور غير موجود")
    return role


async def assert_unique_name(db: AsyncSession, tahfiz_id: int, name: str, exclude_id: int | None = None) -> None:
    query = select(TahfizRole.id).where(TahfizRole.tahfiz_id == tahfiz_id, func.lower(TahfizRole.name) == name.lower())
    if exclude_id is not None:
        query = query.where(TahfizRole.id != exclude_id)
    if await db.scalar(query):
        raise http_error(409, "role_name_exists", "يوجد دور بهذا الاسم")


@router.get("/catalog")
async def permission_catalog(_: TenantContext = Depends(get_tenant_context)):
    return catalog_json()


@router.get("")
async def list_roles(
    db: AsyncSession = Depends(get_db),
    context: TenantContext = Depends(require_permission("staff.manage")),
):
    await ensure_system_roles(db, context.tahfiz_id)
    await db.commit()
    roles = (await db.execute(
        select(TahfizRole).where(TahfizRole.tahfiz_id == context.tahfiz_id).order_by(
            TahfizRole.system_key.is_(None), TahfizRole.id,
        )
    )).scalars().all()
    counts = await role_member_counts(db, context.tahfiz_id)
    return [role_json(role, member_count=counts.get(role.id, 0)) for role in roles]


@router.post("", status_code=201)
async def create_role(
    body: RoleInput,
    db: AsyncSession = Depends(get_db),
    context: TenantContext = Depends(require_permission("staff.manage")),
):
    permissions = validated_permissions(body.permissions)
    assert_can_grant_permissions(context, set(permissions))
    await ensure_system_roles(db, context.tahfiz_id)
    await assert_unique_name(db, context.tahfiz_id, body.name)
    role = TahfizRole(
        tahfiz_id=context.tahfiz_id,
        name=body.name,
        permissions=dump_permissions(permissions),
        created_by_id=context.user.id,
    )
    db.add(role)
    await db.flush()
    db.add(AuditLog(
        actor_user_id=context.user.id,
        tahfiz_id=context.tahfiz_id,
        action="role.created",
        details=f"role={role.id}; name={role.name}; permissions={','.join(permissions)}",
    ))
    await db.commit()
    return role_json(role, member_count=0)


@router.put("/{role_id}")
async def update_role(
    role_id: int,
    body: RoleUpdate,
    db: AsyncSession = Depends(get_db),
    context: TenantContext = Depends(require_permission("staff.manage")),
):
    role = await get_role(db, context, role_id)
    if role.system_key == SYSTEM_ADMIN:
        raise http_error(409, "role_locked", "دور المدير ثابت ولا يمكن تعديله")
    before = role_permissions(role)
    # Editing a role that is more powerful than you would let you reshape someone else's access.
    assert_can_grant_permissions(context, before)
    changes: list[str] = []
    if body.name is not None and body.name != role.name:
        await assert_unique_name(db, context.tahfiz_id, body.name, exclude_id=role.id)
        changes.append(f"name={role.name}->{body.name}")
        role.name = body.name
    if body.permissions is not None:
        after = validated_permissions(body.permissions)
        assert_can_grant_permissions(context, set(after))
        if set(after) != before:
            changes.append(f"permissions={','.join(sorted(before))}->{','.join(after)}")
            role.permissions = dump_permissions(after)
    if changes:
        role.updated_at = utcnow()
        await db.flush()
        await refresh_role_holders(db, role)
        db.add(AuditLog(
            actor_user_id=context.user.id,
            tahfiz_id=context.tahfiz_id,
            action="role.updated",
            details=f"role={role.id}; " + "; ".join(changes),
        ))
    await db.commit()
    counts = await role_member_counts(db, context.tahfiz_id)
    return role_json(role, member_count=counts.get(role.id, 0))


@router.delete("/{role_id}")
async def delete_role(
    role_id: int,
    db: AsyncSession = Depends(get_db),
    context: TenantContext = Depends(require_permission("staff.manage")),
):
    role = await get_role(db, context, role_id)
    if role.system_key is not None:
        raise http_error(409, "role_protected", "لا يمكن حذف هذا الدور الأساسي")
    assert_can_grant_permissions(context, role_permissions(role))
    members = (await db.execute(
        select(User.id, User.username)
        .join(UserTahfizMembership, UserTahfizMembership.user_id == User.id)
        .join(MembershipRole, MembershipRole.membership_id == UserTahfizMembership.id)
        .where(
            MembershipRole.tahfiz_role_id == role.id,
            UserTahfizMembership.is_active == True,  # noqa: E712
        )
        .order_by(User.username)
    )).all()
    pending_invitations = await db.scalar(
        select(func.count(TahfizInvitation.id))
        .join(InvitationRole, InvitationRole.invitation_id == TahfizInvitation.id)
        .where(
            InvitationRole.tahfiz_role_id == role.id,
            TahfizInvitation.used_at.is_(None),
            TahfizInvitation.revoked_at.is_(None),
            TahfizInvitation.expires_at > utcnow(),
        )
    )
    if members or pending_invitations:
        raise http_error(
            409,
            "role_in_use",
            "الدور مُسند إلى أعضاء أو دعوات قائمة؛ انقلهم إلى دور آخر أولًا",
            members=[{"id": user_id, "username": username} for user_id, username in members],
            pending_invitations=int(pending_invitations or 0),
        )
    await db.execute(MembershipRole.__table__.delete().where(MembershipRole.tahfiz_role_id == role.id))
    await db.execute(InvitationRole.__table__.delete().where(InvitationRole.tahfiz_role_id == role.id))
    db.add(AuditLog(
        actor_user_id=context.user.id,
        tahfiz_id=context.tahfiz_id,
        action="role.deleted",
        details=f"role={role.id}; name={role.name}",
    ))
    await db.delete(role)
    await db.commit()
    return {"message": "تم حذف الدور"}


__all__ = [
    "router",
    "assert_admin_continuity",
    "assert_can_grant_roles",
    "assert_can_manage_member",
    "refresh_legacy_role",
    "load_tahfiz_roles",
    "membership_holds_admin",
    "resolve_requested_roles",
]
