from unittest.mock import AsyncMock

import pytest

from omnicloud_cli.command_line import _command_parser, _execute


@pytest.mark.asyncio
async def test_cli_submits_and_reads_image_import():
    parser = _command_parser()
    client = AsyncMock()
    client.create_image_import.return_value = {"importId": "imp-example"}
    args = parser.parse_args(
        ["image", "import", "camera.tar", "camera:v2", "--volume", "inputs"]
    )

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
