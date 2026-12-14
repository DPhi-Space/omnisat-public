import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from urllib.parse import quote

import httpx

from omnicloud_cli.keycloak_auth import refresh_after_response
from omnicloud_cli.transfer_progress import TransferCallback, report

_CONTROLLER_REQUEST_TIMEOUT_SECONDS = 15.0
_FILE_CHUNK_SIZE = 16 * 1024


class CustomerControllerClient:
    def __init__(
        self,
        http_client: httpx.AsyncClient,
        *,
        access_token: str,
        refresh_access_token: Callable[[], Awaitable[str]] | None = None,
        downlink_base_url: str | None = None,
    ):
        self._transfer_gate = None
        self._http_client = http_client
        self._access_token = access_token
        self._refresh_access_token = refresh_access_token
        self._downlink_base_url = (
            downlink_base_url.rstrip("/") if downlink_base_url is not None else None
        )

    @property
    def access_token(self) -> str:
        return self._access_token

    async def list_definitions(self) -> list[dict]:
        return (await self._request("GET", "/api/v1/workloads")).json()

    async def list_storage_pvcs(self) -> dict:
        return (await self._request("GET", "/api/v1/storage/pvcs")).json()

    async def create_storage_volume(self, name: str, size: str) -> dict:
        return (
            await self._request(
                "POST", "/api/v1/storage/volumes", json={"name": name, "size": size}
            )
        ).json()

    async def get_storage_volume(self, name: str) -> dict:
        return (await self._request("GET", f"/api/v1/storage/volumes/{name}")).json()

    async def list_storage_volumes(
        self, limit: int | None = None, cursor: str | None = None
    ) -> dict:
        params = {
            name: str(value)
            for name, value in {"limit": limit, "cursor": cursor}.items()
            if value is not None
        }
        return (
            await self._request("GET", "/api/v1/storage/volumes", params=params or None)
        ).json()

    async def delete_storage_volume(self, name: str) -> dict:
        return (await self._request("DELETE", f"/api/v1/storage/volumes/{name}")).json()

    async def get_storage_summary(self) -> dict:
        return (await self._request("GET", "/api/v1/storage/summary")).json()

    async def list_files(
        self,
        pvc_name: str,
        *,
        path: str | None = None,
        depth: int = 3,
        breadth_first: bool = True,
    ) -> dict:
        if not 0 <= depth <= 32:
            raise ValueError("Depth must be between 0 and 32")
        params: list[tuple[str, str]] = [("depth", str(depth))]
        if path is not None:
            self._validate_remote_path(path)
            params.insert(0, ("path", path))
        params.append(("breadthFirst", str(breadth_first).lower()))
        return (
            await self._request(
                "GET",
                self._file_base_url(pvc_name),
                params=params,
            )
        ).json()

    async def uplink_file(
        self,
        pvc_name: str,
        local_path: Path,
        remote_path: str,
        *,
        snapshot: bytes | None = None,
        transfer_progress: TransferCallback | None = None,
    ) -> dict:
        local_path = local_path.expanduser()
        if snapshot is None and not local_path.is_file():
            raise ValueError(f"Uplink source is not a file: {local_path}")
        url = self._file_url(pvc_name, remote_path)

        total = len(snapshot) if snapshot is not None else local_path.stat().st_size

        async def content() -> AsyncIterator[bytes]:
            count = 0
            report(transfer_progress, "uplink", total=total, phase="sending")
            if snapshot is not None:
                for offset in range(0, len(snapshot), _FILE_CHUNK_SIZE):
                    chunk = snapshot[offset : offset + _FILE_CHUNK_SIZE]
                    yield chunk
                    count += len(chunk)
                    report(transfer_progress, "uplink", count, total, "sending")
                    await asyncio.sleep(0)
            else:
                with local_path.open("rb") as source:
                    while chunk := await asyncio.to_thread(
                        source.read, _FILE_CHUNK_SIZE
                    ):
                        yield chunk
                        count += len(chunk)
                        report(transfer_progress, "uplink", count, total, "sending")
            report(transfer_progress, "uplink", count, total, "confirming")

        report(transfer_progress, "uplink", total=total)
        if self._transfer_gate is not None and self._transfer_gate.enabled():
            await self._transfer_gate.upload(
                pvc_name, remote_path, total, content, transfer_progress
            )
        else:
            await self._file_request("PUT", url, content=content)
        report(transfer_progress, "uplink", total, total, "complete")
        return {
            "operation": "uplink",
            "pvc": pvc_name,
            "remotePath": remote_path,
            "localPath": str(local_path),
            "bytes": total,
        }

    async def downlink_file(
        self,
        pvc_name: str,
        remote_path: str,
        local_path: Path,
        *,
        transfer_progress: TransferCallback | None = None,
    ) -> dict:
        local_path = local_path.expanduser()
        if local_path.exists() and local_path.is_dir():
            raise ValueError(f"Downlink destination is a directory: {local_path}")
        try:
            local_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise ValueError(
                f"Could not create destination directory: {error}"
            ) from error

        temporary_path: Path | None = None
        try:
            with NamedTemporaryFile(
                dir=local_path.parent, prefix=f".{local_path.name}.", delete=False
            ) as temporary:
                temporary_path = Path(temporary.name)
                url = self._file_url(pvc_name, remote_path)
                if self._transfer_gate is not None and self._transfer_gate.enabled():
                    byte_count = await self._transfer_gate.download(
                        pvc_name, remote_path, temporary, transfer_progress
                    )
                else:
                    byte_count = await self._download_to(
                        url, temporary, transfer_progress
                    )
            temporary_path.replace(local_path)
            report(transfer_progress, "downlink", byte_count, byte_count, "complete")
        except OSError as error:
            raise ValueError(
                f"Could not write downlink destination {local_path}: {error}"
            ) from error
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink(missing_ok=True)
                except OSError:
                    pass
        return {
            "operation": "downlink",
            "pvc": pvc_name,
            "remotePath": remote_path,
            "localPath": str(local_path),
            "bytes": byte_count,
        }

    def _file_url(self, pvc_name: str, remote_path: str) -> str:
        if self._downlink_base_url is None:
            raise RuntimeError("Downlink Service URL is not configured")
        self._validate_remote_path(remote_path)
        return f"{self._file_base_url(pvc_name)}/{quote(remote_path, safe='/')}"

    def _file_base_url(self, pvc_name: str) -> str:
        if self._downlink_base_url is None:
            raise RuntimeError("Downlink Service URL is not configured")
        return f"{self._downlink_base_url}/api/v1/files/{quote(pvc_name, safe='')}"

    @staticmethod
    def _validate_remote_path(remote_path: str) -> None:
        """Reject anything that is not a usable relative path inside the PVC.

        The emptiness check is on the PARSED path, not the string (#158). ``.`` and
        ``./`` are non-empty strings that normalise to no path at all --
        ``PurePosixPath(".").parts`` is ``()`` -- and httpx then folds the trailing
        ``/.`` out of the request URL, so a caller who wrote ``.`` sends a bare
        ``PUT /api/v1/files/{pvc}`` naming no file. Downlink Service answers that 400,
        but the user gets a clearer error, and one round trip sooner, from here.

        Paths that merely CONTAIN a ``.`` segment (``a/.``, ``./a``) still normalise to
        a real file and stay valid.
        """
        path = PurePosixPath(remote_path)
        if not path.parts or path.is_absolute() or ".." in path.parts:
            raise ValueError(
                "Remote path must name a file inside the PVC: "
                "a relative path, without '..', that is not '.'"
            )

    async def _file_request(
        self,
        method: str,
        url: str,
        *,
        content: Callable[[], AsyncIterator[bytes]] | None = None,
    ) -> httpx.Response:
        response = await self._http_client.request(
            method,
            url,
            headers={"Authorization": f"Bearer {self._access_token}"},
            content=content() if content is not None else None,
            timeout=None,
        )
        if response.status_code == 401 and self._refresh_access_token is not None:
            self._access_token = await refresh_after_response(
                self._refresh_access_token, response
            )
            response = await self._http_client.request(
                method,
                url,
                headers={"Authorization": f"Bearer {self._access_token}"},
                content=content() if content is not None else None,
                timeout=None,
            )
        response.raise_for_status()
        return response

    async def _download_to(
        self, url: str, destination, transfer_progress: TransferCallback | None = None
    ) -> int:
        for attempt in range(2):
            report(transfer_progress, "downlink")
            async with self._http_client.stream(
                "GET",
                url,
                headers={"Authorization": f"Bearer {self._access_token}"},
                timeout=None,
            ) as response:
                if (
                    response.status_code == 401
                    and attempt == 0
                    and self._refresh_access_token is not None
                ):
                    self._access_token = await refresh_after_response(
                        self._refresh_access_token, response
                    )
                    continue
                if not response.is_success:
                    # Error reporting outlives this stream's context manager.
                    # Retain the body before raising; successful files stay streamed.
                    await response.aread()
                response.raise_for_status()
                length = response.headers.get("content-length", "")
                total = (
                    int(length)
                    if length.isascii()
                    and length.isdecimal()
                    and not response.headers.get("content-encoding")
                    else None
                )
                byte_count = 0
                report(transfer_progress, "downlink", 0, total, "receiving")
                async for chunk in response.aiter_bytes(_FILE_CHUNK_SIZE):
                    await asyncio.to_thread(destination.write, chunk)
                    byte_count += len(chunk)
                    report(
                        transfer_progress, "downlink", byte_count, total, "receiving"
                    )
                if total is not None and byte_count != total:
                    raise RuntimeError("Download incomplete; explicitly retry.")
                report(transfer_progress, "downlink", byte_count, total, "saving")
                return byte_count
        raise RuntimeError("Downlink authentication retry failed")

    async def get_definition(self, definition_name: str) -> dict:
        return (
            await self._request("GET", f"/api/v1/workloads/{definition_name}")
        ).json()

    async def delete_definition(self, definition_name: str) -> dict:
        await self._request("DELETE", f"/api/v1/workloads/{quote(definition_name, safe='')}")
        return {"name": definition_name, "status": "Deleted"}

    async def list_active_runs(
        self,
        *,
        limit: int | None = None,
        cursor: str | None = None,
        phases: list[str] | None = None,
    ) -> dict:
        params = [
            (name, str(value))
            for name, value in {"limit": limit, "cursor": cursor}.items()
            if value is not None
        ] + [("phase", phase) for phase in phases or []]
        return (
            await self._request("GET", "/api/v1/workloads/runs", params=params)
        ).json()

    async def start_run(self, definition_name: str, *, idempotency_key: str) -> dict:
        return (
            await self._request(
                "POST",
                f"/api/v1/workloads/{definition_name}/run",
                headers={"Idempotency-Key": idempotency_key},
            )
        ).json()

    async def create_definition(
        self,
        definition_name: str,
        *,
        spec: dict,
        idempotency_key: str,
    ) -> dict:
        return (
            await self._request(
                "POST",
                "/api/v1/workloads",
                headers={"Idempotency-Key": idempotency_key},
                json={"name": definition_name, "spec": spec},
            )
        ).json()

    async def update_definition(self, definition_name: str, *, spec: dict) -> dict:
        return (
            await self._request(
                "PUT",
                f"/api/v1/workloads/{definition_name}",
                json={"spec": spec},
            )
        ).json()

    async def start_ad_hoc_run(self, *, spec: dict, idempotency_key: str) -> dict:
        return (
            await self._request(
                "POST",
                "/api/v1/workloads",
                headers={"Idempotency-Key": idempotency_key},
                json={"spec": spec},
            )
        ).json()

    async def create_build(self, *, request: dict, idempotency_key: str) -> dict:
        return (
            await self._request(
                "POST",
                "/api/v1/builds",
                headers={"Idempotency-Key": idempotency_key},
                json=request,
            )
        ).json()

    async def create_image_import(self, *, request: dict, idempotency_key: str) -> dict:
        return (
            await self._request(
                "POST",
                "/api/v1/image-imports",
                headers={"Idempotency-Key": idempotency_key},
                json=request,
            )
        ).json()

    async def get_image_import(self, import_id: str) -> dict:
        return (await self._request("GET", f"/api/v1/image-imports/{import_id}")).json()

    async def cancel_image_import(self, import_id: str) -> dict:
        return (await self._request("POST", f"/api/v1/image-imports/{import_id}/cancel")).json()

    async def list_image_imports(
        self, *, limit: int | None, cursor: str | None, phases: list[str] | None
    ) -> dict:
        params = [
            (name, str(value))
            for name, value in {"limit": limit, "cursor": cursor}.items()
            if value is not None
        ] + [("phase", phase) for phase in phases or []]
        return (
            await self._request("GET", "/api/v1/image-imports", params=params)
        ).json()

    async def get_image_import_logs(
        self, import_id: str, *, limit: int | None, cursor: str | None
    ) -> dict:
        params = {
            key: str(value)
            for key, value in {"limit": limit, "cursor": cursor}.items()
            if value is not None
        }
        return (
            await self._request(
                "GET", f"/api/v1/image-imports/{import_id}/logs", params=params
            )
        ).json()

    async def list_builds(
        self,
        *,
        limit: int | None = None,
        cursor: str | None = None,
        phases: list[str] | None = None,
    ) -> dict:
        params = [
            (name, str(value))
            for name, value in {"limit": limit, "cursor": cursor}.items()
            if value is not None
        ] + [("phase", phase) for phase in phases or []]
        return (await self._request("GET", "/api/v1/builds", params=params)).json()

    async def list_images(
        self, *, repository: str | None = None, limit: int | None = None
    ) -> dict:
        params = [
            (name, str(value))
            for name, value in {"repository": repository, "limit": limit}.items()
            if value is not None
        ]
        return (await self._request("GET", "/api/v1/images", params=params)).json()

    async def get_build(self, build_id: str) -> dict:
        return (await self._request("GET", f"/api/v1/builds/{build_id}")).json()

    async def cancel_build(self, build_id: str) -> dict:
        return (await self._request("POST", f"/api/v1/builds/{build_id}/cancel")).json()

    async def get_build_logs(
        self,
        build_id: str,
        *,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> dict:
        return await self._get_logs(
            f"/api/v1/builds/{build_id}/logs", limit=limit, cursor=cursor
        )

    async def get_run(self, run_id: str) -> dict:
        return (await self._request("GET", f"/api/v1/workloads/runs/{run_id}")).json()

    async def cancel_run(self, run_id: str) -> dict:
        return (
            await self._request("POST", f"/api/v1/workloads/runs/{run_id}/cancel")
        ).json()

    async def get_logs(
        self,
        run_id: str,
        *,
        component_name: str | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> dict:
        return await self._get_logs(
            f"/api/v1/workloads/runs/{run_id}/logs",
            component_name=component_name,
            limit=limit,
            cursor=cursor,
        )

    async def _get_logs(
        self,
        path: str,
        *,
        component_name: str | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> dict:
        params = {
            name: str(value)
            for name, value in {
                "componentName": component_name,
                "limit": limit,
                "cursor": cursor,
            }.items()
            if value is not None
        }
        return (await self._request("GET", path, params=params or None)).json()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | list[tuple[str, str]] | None = None,
        json: dict | None = None,
        timeout: float = _CONTROLLER_REQUEST_TIMEOUT_SECONDS,
    ) -> httpx.Response:
        response = await self._http_client.request(
            method,
            path,
            headers={
                "Authorization": f"Bearer {self._access_token}",
                **(headers or {}),
            },
            params=params,
            json=json,
            timeout=timeout,
        )
        if response.status_code == 401 and self._refresh_access_token is not None:
            self._access_token = await refresh_after_response(
                self._refresh_access_token, response
            )
            response = await self._http_client.request(
                method,
                path,
                headers={
                    "Authorization": f"Bearer {self._access_token}",
                    **(headers or {}),
                },
                params=params,
                json=json,
                timeout=timeout,
            )
        response.raise_for_status()
        return response
