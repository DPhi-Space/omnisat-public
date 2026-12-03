from unittest.mock import AsyncMock

import pytest

from omnicloud_cli.command_line import _command_parser, _execute


@pytest.mark.asyncio
async def test_cli_submits_and_reads_image_import():
    parser = _command_parser()
    client = AsyncMock()
    client.create_image_import.return_value = {"importId": "imp-example"}
    args = parser.parse_args(["image", "import", "inputs", "camera.tar", "camera:v2"])

    result = await _execute(client, args)

    client.create_image_import.assert_awaited_once_with(
        request={
            "archivePath": "camera.tar",
            "volume": "inputs",
            "image": {"repository": "camera", "tag": "v2"},
        },
        idempotency_key=result["idempotencyKey"],
    )
    args = parser.parse_args(["image", "import", "get", "imp-example"])
    await _execute(client, args)

    client.get_image_import.assert_awaited_once_with("imp-example")


@pytest.mark.asyncio
async def test_import_history_and_wait_observe_existing_import():
    parser = _command_parser()
    client = AsyncMock()
    history = parser.parse_args(["image", "import", "history", "--limit", "2"])
    await _execute(client, history)
    client.list_image_imports.assert_awaited_once_with(
        limit=2, cursor=None, phases=["Canceled", "Failed", "Succeeded"]
    )

    wait = parser.parse_args(
        ["image", "import", "wait", "imp-demo", "--interval", "0.001"]
    )
    client.get_image_import.side_effect = [{"phase": "Pending"}, {"phase": "Failed"}]
    assert await _execute(client, wait) == {"phase": "Failed"}
    assert client.get_image_import.await_count == 2
    client.create_image_import.assert_not_awaited()


@pytest.mark.asyncio
async def test_volume_named_list_is_still_submitted():
    parser = _command_parser()
    client = AsyncMock()
    args = parser.parse_args(["image", "import", "list", "camera.tar", "camera:v2"])
    await _execute(client, args)
    assert client.create_image_import.await_args.kwargs["request"]["volume"] == "list"
    client.list_image_imports.assert_not_awaited()


@pytest.mark.asyncio
async def test_interrupting_import_wait_only_stops_local_polling():
    import asyncio

    from omnicloud_cli.command_line import _parser

    client = AsyncMock()
    started = asyncio.Event()

    async def pending(_import_id):
        started.set()
        return {"phase": "Running"}

    client.get_image_import.side_effect = pending
    args = _parser().parse_args(["image", "import", "wait", "imp-demo"])
    waiting = asyncio.create_task(_execute(client, args))
    await started.wait()
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting

    assert len(client.mock_calls) == 1
    client.get_image_import.assert_awaited_once_with("imp-demo")


@pytest.mark.asyncio
async def test_cancel_import_dispatches_without_shadowing_a_volume_named_cancel():
    parser = _command_parser()
    client = AsyncMock()
    args = parser.parse_args(["image", "import", "cancel", "imp-demo"])
    await _execute(client, args)
    client.cancel_image_import.assert_awaited_once_with("imp-demo")

    args = parser.parse_args(["image", "import", "cancel", "camera.tar", "camera:v2"])
    await _execute(client, args)
    assert client.create_image_import.await_args.kwargs["request"]["volume"] == "cancel"


@pytest.mark.asyncio
async def test_import_requires_explicit_volume():
    parser = _command_parser()
    client = AsyncMock()
    args = parser.parse_args(["image", "import", "camera.tar", "camera:v2"])
    with pytest.raises(ValueError, match="VOLUME ARCHIVE REPOSITORY:TAG"):
        await _execute(client, args)
    client.create_image_import.assert_not_awaited()

    args = parser.parse_args(["image", "import", "default", "camera.tar", "camera:v2"])
    await _execute(client, args)
    assert (
        client.create_image_import.await_args.kwargs["request"]["volume"] == "default"
    )
