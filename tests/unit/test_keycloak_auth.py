import base64
import json
from urllib.parse import parse_qsl

import httpx
import pytest

from omnicloud_cli.keycloak_auth import KeycloakAuthenticator


def jwt_with_claims(claims: dict[str, object]) -> str:
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"header.{payload}.signature"


@pytest.mark.asyncio
async def test_password_grant_returns_tokens_for_the_expected_tenant():
    access_token = jwt_with_claims({"tenant_id": "tenant-a"})

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert dict(parse_qsl(request.content.decode())) == {
            "grant_type": "password",
            "username": "alice",
            "password": "correct-horse-battery-staple",
            "client_id": "omnicloud-cli",
        }
        return httpx.Response(
            200, json={"access_token": access_token, "refresh_token": "refresh-1"}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        tokens = await KeycloakAuthenticator(
            http_client, token_url="https://login.example/token", tenant_id="tenant-a"
        ).password_grant(
            username="alice",
            password="correct-horse-battery-staple",
            client_id="omnicloud-cli",
        )

    assert tokens.access_token == access_token
    assert tokens.refresh_token == "refresh-1"


@pytest.mark.asyncio
async def test_password_grant_rejects_a_token_for_another_tenant():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={
                    "access_token": jwt_with_claims({"tenant_id": "tenant-b"}),
                    "refresh_token": "refresh-1",
                },
            )
        )
    ) as http_client:
        authenticator = KeycloakAuthenticator(
            http_client, token_url="https://login.example/token", tenant_id="tenant-a"
        )
        with pytest.raises(ValueError, match="does not match the expected tenant"):
            await authenticator.password_grant(
                username="alice", password="password", client_id="omnicloud-cli"
            )


@pytest.mark.asyncio
async def test_password_grant_rejects_a_token_without_a_tenant_claim():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={
                    "access_token": jwt_with_claims({}),
                    "refresh_token": "refresh-1",
                },
            )
        )
    ) as http_client:
        authenticator = KeycloakAuthenticator(
            http_client, token_url="https://login.example/token", tenant_id="tenant-a"
        )
        with pytest.raises(ValueError, match="missing the tenant_id claim"):
            await authenticator.password_grant(
                username="alice", password="password", client_id="omnicloud-cli"
            )


@pytest.mark.asyncio
async def test_refresh_grant_replaces_stored_tokens():
    tokens = iter(
        [
            jwt_with_claims({"tenant_id": "tenant-a", "revision": 1}),
            jwt_with_claims({"tenant_id": "tenant-a", "revision": 2}),
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        grant = dict(parse_qsl(request.content.decode()))
        assert grant["client_id"] == "omnicloud-cli"
        return httpx.Response(
            200, json={"access_token": next(tokens), "refresh_token": "refresh-2"}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        authenticator = KeycloakAuthenticator(
            http_client, token_url="https://login.example/token", tenant_id="tenant-a"
        )
        await authenticator.password_grant(
            username="alice", password="password", client_id="omnicloud-cli"
        )
        refreshed = await authenticator.refresh(client_id="omnicloud-cli")

    assert refreshed.refresh_token == "refresh-2"
    assert authenticator.tokens == refreshed
