import base64
import hashlib
from urllib.parse import parse_qs

import httpx

from omnicloud_cli.public_login import ISSUER, PublicLogin


async def test_device_sign_in_refresh_and_logout(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    saved = {}
    monkeypatch.setattr("keyring.get_password", lambda service, user: saved.get(user))
    monkeypatch.setattr(
        "keyring.set_password", lambda service, user, token: saved.update({user: token})
    )
    monkeypatch.setattr(
        "keyring.delete_password", lambda service, user: saved.pop(user)
    )
    calls = []

    def serve(request):
        assert str(request.url).startswith(ISSUER + "/")
        body = {
            key: values[0] for key, values in parse_qs(request.content.decode()).items()
        }
        calls.append(body)
        if request.url.path.endswith("/auth/device"):
            assert body["scope"] == "openid offline_access"
            assert body["code_challenge_method"] == "S256"
            return httpx.Response(
                200,
                json={
                    "verification_uri": ISSUER + "/device",
                    "user_code": "ABCD",
                    "device_code": "device",
                    "expires_in": 10,
                    "interval": 1,
                },
            )
        if body.get("device_code"):
            expected = base64.urlsafe_b64encode(
                hashlib.sha256(body["code_verifier"].encode()).digest()
            )
            assert calls[0]["code_challenge"] == expected.rstrip(b"=").decode()
            return httpx.Response(
                200, json={"access_token": "access", "refresh_token": "offline"}
            )
        if body.get("refresh_token"):
            assert body["refresh_token"] == "offline"
            return httpx.Response(
                200, json={"access_token": "new", "refresh_token": "rotated"}
            )
        assert body["token"] == "rotated"
        return httpx.Response(200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as http:
        assert (await PublicLogin(http).authenticate()).access_token == "access"
        session = PublicLogin(http)
        assert (await session.authenticate()).access_token == "new"
        await session.logout()
        assert not saved


async def test_concurrent_sessions_use_rotated_fallback_token(tmp_path, monkeypatch):
    import asyncio
    from stat import S_IMODE

    from keyring.errors import NoKeyringError

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))

    def unavailable(*args):
        raise NoKeyringError

    monkeypatch.setattr("keyring.set_password", unavailable)
    seen = []

    async def serve(request):
        body = parse_qs(request.content.decode())
        current = body["refresh_token"][0]
        assert current == f"refresh-{len(seen)}"
        seen.append(current)
        await asyncio.sleep(0.01)
        return httpx.Response(
            200,
            json={"access_token": "access", "refresh_token": f"refresh-{len(seen)}"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as http:
        first, second = PublicLogin(http), PublicLogin(http)
        async with first.locked():
            first.save("refresh-0")
        await asyncio.gather(first.authenticate(), second.authenticate())
        assert first.path.read_text() == "refresh-2"
        assert S_IMODE(first.path.stat().st_mode) == 0o600
