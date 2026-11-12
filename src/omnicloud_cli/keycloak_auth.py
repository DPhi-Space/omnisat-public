"""Async Keycloak password and refresh grant client."""

import base64
import json
from dataclasses import dataclass
from typing import Any

import httpx


async def refresh_after_response(callback, response):
    """Coordinate a rejected generation while retaining legacy callbacks."""
    refresh = getattr(callback, "for_token", None)
    if refresh is None:
        return await callback()
    authorization = response.request.headers.get("Authorization", "")
    return await refresh(authorization.removeprefix("Bearer "))


@dataclass(frozen=True)
class KeycloakTokens:
    """The tokens returned by Keycloak for an authenticated customer."""

    access_token: str
    refresh_token: str


class AuthenticationError(ValueError):
    """Credentials or tokens need explicit correction; never include secrets."""


class KeycloakAuthenticator:
    """Authenticate a customer and retain its current Keycloak tokens."""

    def __init__(
        self, http_client: httpx.AsyncClient, *, token_url: str, tenant_id: str | None
    ):
        self._http_client = http_client
        self._token_url = token_url
        self._tenant_id = tenant_id
        self.tokens: KeycloakTokens | None = None

    async def password_grant(
        self, *, username: str, password: str, client_id: str
    ) -> KeycloakTokens:
        """Exchange customer credentials for tokens belonging to this tenant."""
        return await self._request_tokens(
            {
                "grant_type": "password",
                "username": username,
                "password": password,
                "client_id": client_id,
            }
        )

    async def refresh(self, *, client_id: str) -> KeycloakTokens:
        """Replace the current tokens using the stored refresh token."""
        if self.tokens is None:
            raise ValueError("No refresh token is available. Sign in first.")

        return await self._request_tokens(
            {
                "grant_type": "refresh_token",
                "refresh_token": self.tokens.refresh_token,
                "client_id": client_id,
            }
        )

    async def _request_tokens(self, data: dict[str, str]) -> KeycloakTokens:
        response = await self._http_client.post(self._token_url, data=data)
        response.raise_for_status()
        try:
            payload: dict[str, Any] = response.json()
        except ValueError:
            raise AuthenticationError(
                "Keycloak returned an invalid token response."
            ) from None
        if not isinstance(payload, dict):
            raise AuthenticationError("Keycloak returned an invalid token response.")

        try:
            tokens = KeycloakTokens(
                access_token=payload["access_token"],
                refresh_token=payload["refresh_token"],
            )
        except KeyError as error:
            raise AuthenticationError(
                f"Keycloak response is missing {error.args[0]}."
            ) from None

        if not all(
            isinstance(value, str) and value
            for value in (tokens.access_token, tokens.refresh_token)
        ):
            raise AuthenticationError("Keycloak returned invalid tokens.")
        try:
            self._validate_tenant(tokens.access_token)
        except ValueError as error:
            raise AuthenticationError(str(error)) from None
        self.tokens = tokens
        return tokens

    def _validate_tenant(self, access_token: str) -> None:
        if self._tenant_id is None:
            return
        try:
            _, encoded_payload, _ = access_token.split(".")
            padding = "=" * (-len(encoded_payload) % 4)
            payload = json.loads(base64.urlsafe_b64decode(encoded_payload + padding))
        except (ValueError, json.JSONDecodeError) as error:
            raise ValueError("Access token has an invalid JWT payload.") from error

        tenant_id = payload.get("tenant_id")
        if tenant_id is None:
            raise ValueError("Access token is missing the tenant_id claim.")
        if tenant_id != self._tenant_id:
            raise ValueError(
                "Access token tenant_id does not match the expected tenant."
            )
