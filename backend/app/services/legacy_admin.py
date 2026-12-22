"""Authenticated client for the existing PythonAnywhere Developer Admin.

This module deliberately does not access or share the legacy SQLite database.
"""
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote
from uuid import UUID

import httpx

from app.core.config import settings


class LegacyAdminNotConfigured(RuntimeError):
    pass


class LegacyAdminUnavailable(RuntimeError):
    pass


class LegacyAdminRejected(RuntimeError):
    pass


@dataclass(frozen=True)
class LegacySubscription:
    store_id: str
    active: bool
    expiry_millis: int


class LegacyAdminClient:
    def __init__(self) -> None:
        if not settings.legacy_admin_enabled:
            raise LegacyAdminNotConfigured("Legacy Developer Admin bridge is not configured")
        self.base_url = settings.legacy_admin_base_url.rstrip("/")
        self.timeout = settings.legacy_admin_timeout_seconds
        self.headers = {
            "Authorization": f"Bearer {settings.legacy_admin_api_token}",
            "Accept": "application/json",
        }

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout, connect=min(self.timeout, 3.0)),
                follow_redirects=False,
            ) as client:
                response = await client.request(
                    method,
                    f"{self.base_url}{path}",
                    headers=self.headers,
                    **kwargs,
                )
        except httpx.HTTPError as exc:
            raise LegacyAdminUnavailable("Legacy Developer Admin is unreachable") from exc

        if response.status_code in (401, 403):
            raise LegacyAdminRejected("Legacy Developer Admin rejected service authentication")
        if response.status_code >= 500:
            raise LegacyAdminUnavailable("Legacy Developer Admin returned a server error")
        if not response.is_success:
            raise LegacyAdminRejected(
                f"Legacy Developer Admin rejected the request ({response.status_code})"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise LegacyAdminUnavailable("Legacy Developer Admin returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise LegacyAdminUnavailable("Legacy Developer Admin returned an invalid response")
        return payload

    async def create_store(
        self,
        *,
        external_ref: UUID,
        store_name: str,
        phone: str,
        category: str | None = None,
    ) -> str:
        """Create or retrieve the canonical legacy store using an idempotent external ref."""
        payload = await self._request(
            "POST",
            "/internal/v1/stores",
            json={
                "external_ref": str(external_ref),
                "store_name": store_name,
                "phone": phone,
                "category": category or "Umumiy",
            },
        )
        store_id = payload.get("store_id")
        if not isinstance(store_id, str) or not store_id.strip() or len(store_id) > 80:
            raise LegacyAdminUnavailable("Legacy Developer Admin returned an invalid store ID")
        return store_id

    async def get_subscription(self, store_id: str) -> LegacySubscription:
        payload = await self._request(
            "GET",
            f"/internal/v1/stores/{quote(store_id, safe='')}/subscription",
        )
        active = payload.get("active")
        expiry = payload.get("expiry_millis")
        if not isinstance(active, bool) or not isinstance(expiry, int):
            raise LegacyAdminUnavailable("Legacy Developer Admin returned invalid subscription data")
        return LegacySubscription(store_id=store_id, active=active, expiry_millis=expiry)
