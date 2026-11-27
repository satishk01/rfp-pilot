"""API-key auth with roles and tenant binding.

Keys are configured as "key:role:tenant" triples (see Settings.api_keys). Each
request's key resolves to a Principal (role + tenant); tenant isolation is
enforced downstream so one client's corpus is never visible to another.

This is a pragmatic reference mechanism. In production, federate with the
client's IdP (OIDC/SAML) and map groups to roles; the Principal shape stays the same.
"""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import Header, HTTPException

from .settings import get_settings

ROLE_PRIVILEGES = {
    "admin": {"ingest", "query", "review", "read", "metrics", "manage"},
    "author": {"ingest", "query", "read"},
    "reviewer": {"query", "review", "read"},
    "viewer": {"query", "read"},
}


@dataclass
class Principal:
    api_key: str
    role: str
    tenant: str

    def can(self, privilege: str) -> bool:
        return privilege in ROLE_PRIVILEGES.get(self.role, set())


def _parse_keys(raw: str) -> dict[str, tuple[str, str]]:
    table: dict[str, tuple[str, str]] = {}
    for triple in raw.split(","):
        triple = triple.strip()
        if not triple:
            continue
        parts = triple.split(":")
        if len(parts) != 3:
            continue
        key, role, tenant = parts
        table[key] = (role, tenant)
    return table


def authenticate(x_api_key: str | None = Header(default=None)) -> Principal:
    settings = get_settings()
    if not settings.auth_enabled:
        return Principal(api_key="anonymous", role="admin", tenant="default")
    if not x_api_key:
        raise HTTPException(401, "Missing X-API-Key header")
    table = _parse_keys(settings.api_keys)
    if x_api_key not in table:
        raise HTTPException(401, "Invalid API key")
    role, tenant = table[x_api_key]
    return Principal(api_key=x_api_key, role=role, tenant=tenant)


def require(principal: Principal, privilege: str) -> None:
    if not principal.can(privilege):
        raise HTTPException(403, f"Role '{principal.role}' lacks privilege '{privilege}'")
