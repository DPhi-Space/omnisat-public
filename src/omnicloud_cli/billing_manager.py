"""Authenticated Tenant reads from Billing Manager."""

from collections.abc import Awaitable, Callable
from urllib.parse import quote

import httpx

from omnicloud_cli.keycloak_auth import refresh_after_response

_REQUEST_TIMEOUT_SECONDS = 15.0


class BillingManagerClient:
    def __init__(
        self,
        http_client: httpx.AsyncClient,
        *,
        access_token: str,
        refresh_access_token: Callable[[], Awaitable[str]] | None = None,
    ) -> None:
        self._http_client = http_client
        self._access_token = access_token
        self._refresh_access_token = refresh_access_token

    async def get_control(self) -> dict:
        return await self._get("/api/v1/control-status")

    async def get_plan(self) -> dict:
        return await self._get("/api/v1/plan")

    async def get_current_usage(self) -> dict:
        # Billing Manager currently exposes this read at /usage.
        return await self._get("/api/v1/usage")

    async def get_current_statement(self) -> dict:
        return await self._get("/api/v1/statement")

    async def list_statements(
        self, *, limit: int | None = None, cursor: str | None = None
    ) -> dict:
        params = {
            name: str(value)
            for name, value in {"limit": limit, "cursor": cursor}.items()
            if value is not None
        }
        return await self._get("/api/v1/statements", params=params or None)

    async def list_rating_revisions(
        self,
        *,
        statement_id: str | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> dict:
        params = {
            name: str(value)
            for name, value in {
                "statementId": statement_id,
                "limit": limit,
                "cursor": cursor,
            }.items()
            if value is not None
        }
        return await self._get("/api/v1/rating-revisions", params=params or None)

    async def get_statement(self, statement_id: str) -> dict:
        return await self._get(f"/api/v1/statements/{quote(statement_id, safe='')}")

    async def _get(self, path: str, *, params: dict[str, str] | None = None) -> dict:
        for attempt in range(2):
            response = await self._http_client.get(
                path,
                headers={"Authorization": f"Bearer {self._access_token}"},
                params=params,
                timeout=_REQUEST_TIMEOUT_SECONDS,
            )
            if (
                response.status_code == 401
                and attempt == 0
                and self._refresh_access_token is not None
            ):
                self._access_token = await refresh_after_response(
                    self._refresh_access_token, response
                )
                continue
            response.raise_for_status()
            return response.json()
        raise RuntimeError("Billing Manager authentication retry failed")
