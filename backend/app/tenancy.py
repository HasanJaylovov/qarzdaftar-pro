from dataclasses import dataclass
import json
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import Membership, User
from app.security import decode_access_token

_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class TenantContext:
    user_id: UUID
    store_id: UUID
    role: str
    permissions: str


async def require_tenant(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> TenantContext:
    unauthorized = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    if credentials is None:
        raise unauthorized
    try:
        claims = decode_access_token(credentials.credentials)
        user_id, store_id = UUID(claims["sub"]), UUID(claims["store_id"])
    except Exception:
        raise unauthorized

    result = await db.execute(
        select(User, Membership)
        .join(Membership, Membership.user_id == User.id)
        .where(
            User.id == user_id,
            User.is_active.is_(True),
            Membership.store_id == store_id,
            Membership.is_blocked.is_(False),
        )
    )
    row = result.first()
    if row is None:
        raise unauthorized
    user, membership = row
    return TenantContext(user.id, membership.store_id, membership.role.value, membership.permissions)


def require_roles(*roles: str):
    async def guard(ctx: TenantContext = Depends(require_tenant)) -> TenantContext:
        if ctx.role not in roles:
            raise HTTPException(status_code=403, detail="Insufficient role")
        return ctx
    return guard



def has_permission(ctx: TenantContext, permission: str, *, default_roles: tuple[str, ...] = ()) -> bool:
    """Owner always has access; explicit membership overrides otherwise apply."""
    if ctx.role == "owner":
        return True
    try:
        overrides = json.loads(ctx.permissions or "{}")
    except (TypeError, ValueError):
        overrides = {}
    if isinstance(overrides, dict) and permission in overrides:
        return overrides[permission] is True
    return ctx.role in default_roles


def require_permission(permission: str, *, default_roles: tuple[str, ...] = ()):
    async def guard(ctx: TenantContext = Depends(require_tenant)) -> TenantContext:
        if not has_permission(ctx, permission, default_roles=default_roles):
            raise HTTPException(status_code=403, detail=f"Missing permission: {permission}")
        return ctx
    return guard
