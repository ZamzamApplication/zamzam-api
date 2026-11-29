import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.config import settings
from app.models import (
    AuditLog,
    InvitationRole,
    Sheikh,
    TahfizInvitation,
    TahfizRole,
    User,
    UserRole,
    UserTahfizMembership,
)
from app.permissions import (
    LEGACY_ROLE_TO_SYSTEM_KEY,
    SYSTEM_ADMIN,
    SYSTEM_SHEIKH,
    legacy_role_for,
    parse_permissions,
    role_summary,
    set_membership_roles,
    system_role,
)
from app.routers.auth import (
    TenantContext,
    check_rate_limit,
    clear_rate_limit,
    client_ip,
    create_access_token,
    get_current_user_depends,
    pwd_context,
    record_rate_limit,
    require_permission,
    set_web_session,
)
from app.routers.roles import assert_can_grant_roles, resolve_requested_roles
from app.schemas import CreateTahfizInvitationRequest, InvitationRegistrationRequest

router = APIRouter(prefix="/invitations", tags=["invitations"])


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def invitation_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def invitation_status(invitation: TahfizInvitation, now: datetime | None = None) -> str:
    now = now or utcnow()
    if invitation.used_at:
        return "used"
    if invitation.revoked_at:
        return "revoked"
    if invitation.expires_at <= now:
        return "expired"
    return "active"


def serialize_invitation(
    invitation: TahfizInvitation,
    creator_username: str | None = None,
    sheikh_name: str | None = None,
    roles: list[TahfizRole] | None = None,
) -> dict:
    return {
        "id": invitation.id,
        "tahfiz_id": invitation.tahfiz_id,
        "role": invitation.role.value,
        "roles": [role_summary(role) for role in roles or []],
        "sheikh_id": invitation.sheikh_id,
        "sheikh_name": sheikh_name,
        "status": invitation_status(invitation),
        "created_by_id": invitation.created_by_id,
        "creator_username": creator_username,
        "created_at": invitation.created_at.isoformat(),
        "expires_at": invitation.expires_at.isoformat(),
        "used_at": invitation.used_at.isoformat() if invitation.used_at else None,
        "used_by_id": invitation.used_by_id,
        "revoked_at": invitation.revoked_at.isoformat() if invitation.revoked_at else None,
    }


async def invitation_roles_by_id(db: AsyncSession, invitation_ids: list[int]) -> dict[int, list[TahfizRole]]:
    result: dict[int, list[TahfizRole]] = {invitation_id: [] for invitation_id in invitation_ids}
    if not invitation_ids:
        return result
    rows = (await db.execute(
        select(InvitationRole.invitation_id, TahfizRole)
        .join(TahfizRole, TahfizRole.id == InvitationRole.tahfiz_role_id)
        .where(InvitationRole.invitation_id.in_(invitation_ids))
        .order_by(TahfizRole.id)
    )).all()
    for invitation_id, role in rows:
        result[invitation_id].append(role)
    return result


async def roles_for_invitation(db: AsyncSession, invitation: TahfizInvitation) -> list[TahfizRole]:
    """Roles granted by an invitation; invitations predating role links use their legacy role."""
    roles = (await invitation_roles_by_id(db, [invitation.id]))[invitation.id]
    if roles:
        return roles
    key = LEGACY_ROLE_TO_SYSTEM_KEY.get(invitation.role, SYSTEM_SHEIKH)
    return [await system_role(db, invitation.tahfiz_id, key)]


async def apply_invitation_roles(db: AsyncSession, membership: UserTahfizMembership, invitation: TahfizInvitation) -> None:
    await set_membership_roles(db, membership, await roles_for_invitation(db, invitation))


async def validate_invitation_sheikh(sheikh_id: int | None, tahfiz_id: int, db: AsyncSession) -> Sheikh | None:
    if sheikh_id is None:
        return None
    sheikh = await db.scalar(select(Sheikh).where(
        Sheikh.id == sheikh_id,
        Sheikh.tahfiz_id == tahfiz_id,
    ))
    if not sheikh:
        raise HTTPException(status_code=404, detail="Sheikh not found in this Tahfiz")
    return sheikh


@router.get("/")
async def list_invitations(
    db: AsyncSession = Depends(get_db),
    context: TenantContext = Depends(require_permission("staff.manage")),
):
    rows = (await db.execute(
        select(TahfizInvitation, User.username, Sheikh.name)
        .join(User, User.id == TahfizInvitation.created_by_id)
        .outerjoin(Sheikh, Sheikh.id == TahfizInvitation.sheikh_id)
        .where(TahfizInvitation.tahfiz_id == context.tahfiz_id)
        .order_by(TahfizInvitation.created_at.desc())
        .limit(100)
    )).all()
    roles_map = await invitation_roles_by_id(db, [invitation.id for invitation, _, _ in rows])
    return [
        serialize_invitation(invitation, username, sheikh_name, roles_map.get(invitation.id))
        for invitation, username, sheikh_name in rows
    ]


@router.post("/")
async def create_invitation(
    body: CreateTahfizInvitationRequest,
    db: AsyncSession = Depends(get_db),
    context: TenantContext = Depends(require_permission("staff.manage")),
):
    if body.role_ids is None and body.role == UserRole.admin.value and body.sheikh_id is not None:
        raise HTTPException(status_code=400, detail="Admin invitations cannot be assigned to a sheikh")
    roles = await resolve_requested_roles(db, context.tahfiz_id, role_ids=body.role_ids, legacy_role=body.role)
    assert_can_grant_roles(context, roles)
    sheikh = await validate_invitation_sheikh(body.sheikh_id, context.tahfiz_id, db)
    permissions: set[str] = set()
    for role in roles:
        permissions |= parse_permissions(role.permissions)
    raw_token = secrets.token_urlsafe(32)
    invitation = TahfizInvitation(
        tahfiz_id=context.tahfiz_id,
        token_hash=invitation_token_hash(raw_token),
        role=legacy_role_for(
            holds_admin=any(role.system_key == SYSTEM_ADMIN for role in roles),
            permissions=frozenset(permissions),
            sheikh_id=sheikh.id if sheikh else None,
        ),
        sheikh_id=sheikh.id if sheikh else None,
        created_by_id=context.user.id,
        expires_at=utcnow() + timedelta(hours=body.expires_hours),
    )
    db.add(invitation)
    await db.flush()
    for role in roles:
        db.add(InvitationRole(invitation_id=invitation.id, tahfiz_role_id=role.id))
    db.add(AuditLog(
        actor_user_id=context.user.id,
        tahfiz_id=context.tahfiz_id,
        action="invitation.created",
        details=(
            f"role={invitation.role.value}; roles={','.join(str(role.id) for role in roles)}; "
            f"sheikh={body.sheikh_id}; expires_hours={body.expires_hours}"
        ),
    ))
    await db.commit()
    await db.refresh(invitation)
    result = serialize_invitation(
        invitation,
        context.user.username,
        sheikh.name if sheikh else None,
        roles,
    )
    result.update({"token": raw_token, "path": f"/invite/{raw_token}"})
    return result


@router.get("/preview/{token}")
async def preview_invitation(
    token: str,
    db: AsyncSession = Depends(get_db),
):
    invitation = await db.scalar(
        select(TahfizInvitation)
        .options(
            selectinload(TahfizInvitation.tahfiz),
            selectinload(TahfizInvitation.sheikh),
        )
        .where(TahfizInvitation.token_hash == invitation_token_hash(token))
    )
    if not invitation:
        raise HTTPException(status_code=404, detail="Invitation not found")
    return {
        **serialize_invitation(
            invitation,
            sheikh_name=invitation.sheikh.name if invitation.sheikh else None,
            roles=(await invitation_roles_by_id(db, [invitation.id]))[invitation.id],
        ),
        "tahfiz_name": invitation.tahfiz.name,
        "available": invitation_status(invitation) == "active",
    }


@router.post("/register/{token}")
async def register_with_invitation(
    token: str,
    body: InvitationRegistrationRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    rate_key = f"invite-register:{client_ip(request)}"
    await check_rate_limit(
        db,
        rate_key,
        settings.SIGNUP_RATE_LIMIT_ATTEMPTS,
        settings.SIGNUP_RATE_LIMIT_WINDOW_SECONDS,
    )
    await record_rate_limit(db, rate_key, settings.SIGNUP_RATE_LIMIT_WINDOW_SECONDS)
    username = body.username.strip()
    if len(username) < 3 or len(body.password) < 8:
        raise HTTPException(status_code=400, detail="Username must be 3+ characters and password 8+ characters")
    existing_user = await db.scalar(select(User.id).where(User.username == username))
    if existing_user:
        raise HTTPException(status_code=409, detail="Username already exists")

    token_hash = invitation_token_hash(token)
    invitation = await db.scalar(select(TahfizInvitation).where(
        TahfizInvitation.token_hash == token_hash,
    ))
    if not invitation:
        raise HTTPException(status_code=404, detail="Invitation not found")
    if invitation_status(invitation) != "active":
        raise HTTPException(status_code=409, detail=f"Invitation is {invitation_status(invitation)}")

    user = User(
        username=username,
        password_hash=pwd_context.hash(body.password),
        role=invitation.role,
        sheikh_id=invitation.sheikh_id,
        tahfiz_id=invitation.tahfiz_id,
        default_tahfiz_id=invitation.tahfiz_id,
        is_active=True,
    )
    db.add(user)
    await db.flush()

    now = utcnow()
    consumed = await db.execute(
        update(TahfizInvitation)
        .where(
            TahfizInvitation.id == invitation.id,
            TahfizInvitation.used_at.is_(None),
            TahfizInvitation.revoked_at.is_(None),
            TahfizInvitation.expires_at > now,
        )
        .values(used_at=now, used_by_id=user.id)
    )
    if consumed.rowcount != 1:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Invitation has already been used")

    membership = UserTahfizMembership(
        user_id=user.id,
        tahfiz_id=invitation.tahfiz_id,
        role=invitation.role,
        sheikh_id=invitation.sheikh_id,
        is_active=True,
        created_by_id=invitation.created_by_id,
    )
    db.add(membership)
    await db.flush()
    await apply_invitation_roles(db, membership, invitation)
    user.role = membership.role
    db.add(AuditLog(
        actor_user_id=user.id,
        tahfiz_id=invitation.tahfiz_id,
        action="invitation.registered",
        details=f"invitation={invitation.id}; role={invitation.role.value}",
    ))
    await db.commit()
    await clear_rate_limit(db, rate_key)
    access_token = create_access_token({
        "sub": str(user.id),
        "uid": user.id,
        "username": user.username,
        "role": user.role.value,
        "ver": user.auth_version,
    })
    set_web_session(response, access_token)
    return {
        "access_token": access_token,
        "token_type": "bearer",
    }


@router.post("/accept/{token}")
async def accept_invitation(
    token: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user_depends),
):
    if user.role == UserRole.super_admin:
        raise HTTPException(status_code=409, detail="Platform administrators do not accept tenant invitations")
    token_hash = invitation_token_hash(token)
    invitation = await db.scalar(select(TahfizInvitation).where(
        TahfizInvitation.token_hash == token_hash,
    ))
    if not invitation:
        raise HTTPException(status_code=404, detail="Invitation not found")
    if invitation_status(invitation) != "active":
        raise HTTPException(status_code=409, detail=f"Invitation is {invitation_status(invitation)}")

    membership = await db.scalar(select(UserTahfizMembership).where(
        UserTahfizMembership.user_id == user.id,
        UserTahfizMembership.tahfiz_id == invitation.tahfiz_id,
    ))
    if membership and membership.is_active:
        raise HTTPException(status_code=409, detail="User is already a member of this Tahfiz")

    now = utcnow()
    consumed = await db.execute(
        update(TahfizInvitation)
        .where(
            TahfizInvitation.id == invitation.id,
            TahfizInvitation.used_at.is_(None),
            TahfizInvitation.revoked_at.is_(None),
            TahfizInvitation.expires_at > now,
        )
        .values(used_at=now, used_by_id=user.id)
    )
    if consumed.rowcount != 1:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Invitation has already been used")

    if membership:
        membership.role = invitation.role
        membership.sheikh_id = invitation.sheikh_id
        membership.is_active = True
    else:
        membership = UserTahfizMembership(
            user_id=user.id,
            tahfiz_id=invitation.tahfiz_id,
            role=invitation.role,
            sheikh_id=invitation.sheikh_id,
            is_active=True,
            created_by_id=invitation.created_by_id,
        )
        db.add(membership)
    await db.flush()
    await apply_invitation_roles(db, membership, invitation)
    if user.default_tahfiz_id is None:
        user.default_tahfiz_id = invitation.tahfiz_id
    user.is_active = True
    db.add(AuditLog(
        actor_user_id=user.id,
        tahfiz_id=invitation.tahfiz_id,
        action="invitation.accepted",
        details=f"invitation={invitation.id}; role={invitation.role.value}",
    ))
    await db.commit()
    return {
        "message": "Invitation accepted",
        "tahfiz_id": invitation.tahfiz_id,
        "role": invitation.role.value,
    }


@router.delete("/{invitation_id}")
async def revoke_invitation(
    invitation_id: int,
    db: AsyncSession = Depends(get_db),
    context: TenantContext = Depends(require_permission("staff.manage")),
):
    invitation = await db.scalar(select(TahfizInvitation).where(
        TahfizInvitation.id == invitation_id,
        TahfizInvitation.tahfiz_id == context.tahfiz_id,
    ))
    if not invitation:
        raise HTTPException(status_code=404, detail="Invitation not found")
    if invitation.used_at:
        raise HTTPException(status_code=409, detail="Used invitations cannot be revoked")
    if invitation.revoked_at is None:
        invitation.revoked_at = utcnow()
        db.add(AuditLog(
            actor_user_id=context.user.id,
            tahfiz_id=context.tahfiz_id,
            action="invitation.revoked",
            details=f"invitation={invitation.id}",
        ))
        await db.commit()
    return {"message": "Invitation revoked"}


@router.post("/{invitation_id}/resend")
async def resend_invitation(
    invitation_id: int,
    db: AsyncSession = Depends(get_db),
    context: TenantContext = Depends(require_permission("staff.manage")),
):
    invitation = await db.scalar(select(TahfizInvitation).where(
        TahfizInvitation.id == invitation_id,
        TahfizInvitation.tahfiz_id == context.tahfiz_id,
    ))
    if not invitation:
        raise HTTPException(status_code=404, detail="Invitation not found")
    if invitation.used_at:
        raise HTTPException(status_code=409, detail="Used invitations cannot be resent")
    invitation.revoked_at = invitation.revoked_at or utcnow()
    raw_token = secrets.token_urlsafe(32)
    replacement = TahfizInvitation(
        tahfiz_id=context.tahfiz_id,
        token_hash=invitation_token_hash(raw_token),
        role=invitation.role,
        sheikh_id=invitation.sheikh_id,
        created_by_id=context.user.id,
        expires_at=utcnow() + timedelta(hours=48),
    )
    roles = await roles_for_invitation(db, invitation)
    assert_can_grant_roles(context, roles)
    db.add(replacement)
    await db.flush()
    for role in roles:
        db.add(InvitationRole(invitation_id=replacement.id, tahfiz_role_id=role.id))
    db.add(AuditLog(
        actor_user_id=context.user.id,
        tahfiz_id=context.tahfiz_id,
        action="invitation.resent",
        details=f"previous={invitation.id}; role={invitation.role.value}; sheikh={invitation.sheikh_id}",
    ))
    await db.commit()
    await db.refresh(replacement)
    sheikh = await db.get(Sheikh, invitation.sheikh_id) if invitation.sheikh_id else None
    result = serialize_invitation(
        replacement,
        context.user.username,
        sheikh.name if sheikh else None,
        roles,
    )
    result.update({"token": raw_token, "path": f"/invite/{raw_token}"})
    return result
