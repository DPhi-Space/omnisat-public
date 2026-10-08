import io
import json

import httpx
import pytest
from rich.console import Console

from omnicloud_cli import command_line
from omnicloud_cli.billing_manager import BillingManagerClient


@pytest.mark.parametrize("selection", [None, "revision-1"])
@pytest.mark.asyncio
async def test_history_fetches_one_page_and_preserves_exact_json(
    monkeypatch, selection
):
    requests = []
    page = {
        "items": [
            {"ratingRevisionId": "rating-1", "ratingVersion": 1, "cause": "adjustment"}
        ],
        "nextCursor": "next-page",
    }

    async def handler(request):
        requests.append(request)
        assert request.url.path == "/billing-manager/api/v1/rating-revisions"
        assert request.headers["Authorization"] == "Bearer tenant-token"
        assert dict(request.url.params) == {
            "limit": "3",
            "cursor": "first-page",
            **({"statementId": selection} if selection else {}),
        }
        return httpx.Response(200, json=page)

    words = [
        "billing",
        "statement",
        "history",
        "--limit",
        "3",
        "--cursor",
        "first-page",
        "--json",
    ]
    if selection:
        words.extend(["--statement-id", selection])
    args = command_line._command_parser().parse_args(words)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="https://api.dphi.space/billing-manager/",
    ) as http:
        result = await command_line._execute(
            None,
            args,
            billing_client=BillingManagerClient(http, access_token="tenant-token"),
        )
    assert len(requests) == 1 and result == page
    output = io.StringIO()
    monkeypatch.setattr(
        command_line, "console", Console(file=output, width=160, force_terminal=False)
    )
    command_line._render_billing(result, args, as_json=True)
    assert json.loads(output.getvalue()) == page
    output.seek(0)
    output.truncate()
    command_line._render_billing(result, args, as_json=False)
    assert "Rating Revision History" in output.getvalue()
    assert "Next Cursor: next-page" in output.getvalue()


@pytest.mark.asyncio
async def test_history_defaults_and_empty_page():
    async def handler(request):
        assert not request.url.params
        return httpx.Response(200, json={"items": [], "nextCursor": None})

    args = command_line._command_parser().parse_args(["bl", "s", "history"])
    assert args.limit is None and args.cursor is None and args.statement_id is None
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://billing.example/"
    ) as http:
        assert await command_line._execute(
            None, args, billing_client=BillingManagerClient(http, access_token="token")
        ) == {"items": [], "nextCursor": None}
    for limit in ("0", "101"):
        with pytest.raises(SystemExit):
            command_line._command_parser().parse_args(
                ["billing", "statement", "history", "--limit", limit]
            )
