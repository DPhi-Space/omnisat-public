"""Public Keycloak device sign-in and persistent offline sessions."""

import asyncio
import base64
import hashlib
import os
import secrets
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import keyring
from keyring.errors import KeyringError

from omnicloud_cli.import_completion import set_current_identity
from omnicloud_cli.keycloak_auth import AuthenticationError, KeycloakTokens

ISSUER = "https://login.public.dphispace.com/realms/customers"
OIDC = ISSUER + "/protocol/openid-connect"
CLIENT_ID = "omnisat-cli"
GROUND = "https://ground.public.dphispace.com"


class PublicLogin:
    def __init__(self, http: httpx.AsyncClient):
        self.http = http
        self.tokens: KeycloakTokens | None = None
        self.directory = (
            Path(os.getenv("XDG_STATE_HOME", Path.home() / ".local/state"))
            / "omnicloud"
        )
        self.path = self.directory / "offline-token"

    @asynccontextmanager
    async def locked(self):
        from filelock import AsyncFileLock

        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        async with AsyncFileLock(
            str(self.directory / "session.lock"), run_in_executor=False
        ):
            yield

    def read(self):
        try:
            return self.path.read_text().strip()
        except FileNotFoundError:
            try:
                return keyring.get_password("omnicloud-cli", ISSUER)
            except KeyringError:
                return None

    def clear(self):
        set_current_identity(None)
        self.path.unlink(missing_ok=True)
        try:
            keyring.delete_password("omnicloud-cli", ISSUER)
        except KeyringError:
            pass

    def save(self, refresh_token):
        try:
            keyring.set_password("omnicloud-cli", ISSUER, refresh_token)
        except KeyringError:
            pass
        else:
            self.path.unlink(missing_ok=True)
            return
        with tempfile.NamedTemporaryFile(
            mode="w", dir=self.directory, delete=False
        ) as handle:
            temporary = Path(handle.name)
            try:
                handle.write(refresh_token)
                handle.close()
                temporary.replace(self.path)
            finally:
                temporary.unlink(missing_ok=True)

    async def authenticate(self):
        async with self.locked():
            tokens = await self._refresh_saved()
            if tokens is not None:
                return tokens
            return self.accept(await self.device_grant())

    async def _refresh_saved(self):
        saved = self.read()
        if not saved:
            return None
        payload = await self.post(
            "/token", grant_type="refresh_token", refresh_token=saved
        )
        if payload.get("error") == "invalid_grant":
            self.clear()
            return None
        return self.accept(payload, previous=saved)

    async def refresh(self, *, client_id=None):
        async with self.locked():
            tokens = await self._refresh_saved()
            if tokens is None:
                raise AuthenticationError("Public sign-in expired. Sign in again.")
            return tokens

    async def logout(self):
        async with self.locked():
            saved = self.read()
            if saved:
                await self.post("/revoke", token=saved, token_type_hint="refresh_token")
            self.clear()
            self.tokens = None

    async def post(self, path, **fields):
        try:
            response = await self.http.post(
                OIDC + path,
                data={"client_id": CLIENT_ID, **fields},
                follow_redirects=False,
            )
            if path == "/revoke":
                response.raise_for_status()
                return {}
            if response.status_code not in (200, 400):
                response.raise_for_status()
            payload = response.json()
            if isinstance(payload, dict):
                if response.status_code == 200 and "error" not in payload:
                    return payload
                if response.status_code == 400 and isinstance(
                    payload.get("error"), str
                ):
                    return {"error": payload["error"]}
        except (httpx.HTTPError, ValueError):
            pass
        raise AuthenticationError(
            "Public sign-in service returned an invalid response."
        )

    def accept(self, payload, previous=None):
        access = payload.get("access_token")
        refresh = payload.get("refresh_token", previous)
        if not all(isinstance(token, str) and token for token in (access, refresh)):
            raise AuthenticationError(
                "Public sign-in failed or returned incomplete credentials."
            )
        self.save(refresh)
        self.tokens = KeycloakTokens(access, refresh)
        set_current_identity(access)
        return self.tokens

    async def device_grant(self):
        verifier = secrets.token_urlsafe(48)
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        request = await self.post(
            "/auth/device",
            scope="openid offline_access",
            code_challenge=challenge,
            code_challenge_method="S256",
        )
        verification = request.get("verification_uri")
        user_code = request.get("user_code")
        device_code = request.get("device_code")
        expires = request.get("expires_in")
        interval = request.get("interval", 5)
        if (
            not all(
                isinstance(value, str) and value
                for value in (verification, user_code, device_code)
            )
            or type(expires) is not int
            or expires <= 0
            or type(interval) is not int
            or interval <= 0
        ):
            raise AuthenticationError(
                "Public sign-in did not provide a valid device code."
            )
        parsed = urlsplit(verification)
        if parsed.scheme != "https" or parsed.netloc != "login.public.dphispace.com":
            raise AuthenticationError(
                "Public sign-in returned an unexpected verification URL."
            )
        print(
            f"Open {verification} and enter code {user_code}.",
            file=sys.stderr,
            flush=True,
        )
        loop = asyncio.get_running_loop()
        deadline = loop.time() + expires
        while loop.time() + interval < deadline:
            await asyncio.sleep(interval)
            result = await self.post(
                "/token",
                grant_type="urn:ietf:params:oauth:grant-type:device_code",
                device_code=device_code,
                code_verifier=verifier,
            )
            error = result.get("error")
            if not error:
                return result
            if error == "slow_down":
                interval += 5
            elif error != "authorization_pending":
                raise AuthenticationError("Public sign-in was denied or expired.")
        raise AuthenticationError("Public sign-in expired. Run the command again.")
