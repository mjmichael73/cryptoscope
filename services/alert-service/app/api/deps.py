"""FastAPI dependencies for tenant resolution in the alert service.

The gateway validates the caller's token and forwards the authenticated tenant
id and slug as trusted headers. Alert routes derive their scope from that
identity; they never accept a caller-supplied tenant filter.
"""

from __future__ import annotations

from uuid import UUID

from cryptoscope_shared.tenant import TenantIdentity, set_tenant
from fastapi import Header, HTTPException, status


def _is_tenant_id(value: str) -> bool:
    try:
        UUID(value)
    except ValueError:
        return False
    return True


async def require_tenant(
    x_tenant_id: str = Header(default=""),
    x_tenant_slug: str = Header(default=""),
) -> TenantIdentity:
    """Resolve the authenticated tenant from gateway headers.

    Tenant columns are UUIDs, so an unusable identity is rejected up front
    instead of reaching the database as an invalid value.
    """
    if not x_tenant_id or not _is_tenant_id(x_tenant_id):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="missing or invalid tenant identity",
        )
    identity = TenantIdentity(id=x_tenant_id, slug=x_tenant_slug)
    set_tenant(identity)
    return identity
