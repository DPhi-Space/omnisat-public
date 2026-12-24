"""Check the commands customers copy, with no live account or network."""

import json
import shlex
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest

from omnicloud_cli import command_line as cli

ROOT = Path(__file__).parents[2]
PARTIALS = ROOT / "docs/_partials/cli-output"


def published(name):
    block = (PARTIALS / f"_{name}.md").read_text().split("```text\n")[1]
    command, output = block.split("\n```")[0].split("\n", 1)
    prompt, executable, *words = shlex.split(command)
    assert (prompt, executable) == ("$", "omnicloud-cli")
    return words, output


@pytest.fixture
def examples(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import render_cli_examples as generator

    return generator


def test_published_one_shot_commands_match_the_public_parser(examples):
    run_id = examples.EXAMPLES["wait-progress"]["result"]["runId"]
    expected = {
        "billing-usage-json": ["--json", "billing", "usage"],
        "request-error": ["storage", "get", "missing-volume"],
        "wait-progress": ["run", "wait", run_id],
        "exec-session-ended": ["run", "exec", run_id],
    }
    names = {
        path.stem[1:]
        for path in PARTIALS.glob("_*.md")
        if "$ omnicloud-cli " in path.read_text()
    }
    assert names == {name for name, f in examples.EXAMPLES.items() if f["one_shot"]}
    assert expected.keys() <= names
    for name in names:
        words, _ = published(name)
        args = cli._parser().parse_args(words)
        if name in expected:
            assert words == expected[name]
        assert args.command is not None
        fixture = examples.EXAMPLES[name]
        assert examples.render(name, fixture) == (PARTIALS / f"_{name}.md").read_text()


def test_documented_idempotency_actions_match_cli_help():
    reference = (ROOT / "docs/reference/omnicloud-cli.md").read_text()
    section = reference.split("These actions accept `--idempotency-key`:", 1)[1]
    bullets = section.strip().split("\n\n", 1)[0].splitlines()
    documented = [line.split("`")[1] for line in bullets]

    def accepting_commands(parser, words=()):
        commands = cli._subcommands(parser)
        if commands is None:
            if "--idempotency-key" in parser.format_help():
                yield " ".join(words)
            return
        # Each alias points to the same parser as its canonical command.
        seen = set()
        for name, child in commands.choices.items():
            if child not in seen:
                seen.add(child)
                yield from accepting_commands(child, (*words, name))

    assert sorted(documented) == sorted(accepting_commands(cli._parser()))


def test_workload_delete_accepts_confirmation_but_rejects_retry_key(capsys):
    parser = cli._parser()
    guide = (ROOT / "docs/guides/workloads.md").read_text()
    command = "omnicloud-cli workload delete report"
    assert f"\n{command}\n" in guide
    assert f"\n{command} --yes\n" in guide
    words = shlex.split(command)[1:] + ["--yes"]
    assert parser.parse_args(words).yes
    with pytest.raises(SystemExit) as error:
        parser.parse_args([*words, "--idempotency-key", "report-delete"])
    assert error.value.code == 2
    assert "--idempotency-key" in capsys.readouterr().err


@pytest.mark.asyncio
async def test_image_import_key_applies_only_to_submission():
    parser = cli._parser()
    client = AsyncMock()
    reference = (ROOT / "docs/reference/omnicloud-cli.md").read_text()
    submit = next(
        shlex.split(line)[1:]
        for line in reference.splitlines()
        if line.startswith("dphi> image import ") and "--idempotency-key" in line
    )
    args = parser.parse_args(submit)
    await cli._execute(client, args)
    client.create_image_import.assert_awaited_once()
    assert (
        client.create_image_import.await_args.kwargs["idempotency_key"]
        == args.idempotency_key
    )

    client.reset_mock()
    lookup = ["image", "import", "get", "imp-example"]
    with pytest.raises(ValueError, match="unsupported options for image import get"):
        await cli._execute(
            client, parser.parse_args([*lookup, "--idempotency-key", "lookup"])
        )
    assert not client.mock_calls


@pytest.fixture
def offline(monkeypatch, tmp_path):
    controller = AsyncMock()
    billing = AsyncMock()

    @asynccontextmanager
    async def session(username, tenant, **kwargs):
        assert (username, tenant) == (None, None)
        yield controller, billing

    monkeypatch.setattr(cli, "_session", session)
    monkeypatch.setattr(cli.GSMStatus, "run", AsyncMock())
    monkeypatch.setenv("COLUMNS", "180")
    monkeypatch.delenv("_ARGCOMPLETE", raising=False)
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("NO_COLOR", "1")
    return controller, billing


def invoke(name, monkeypatch, extra=()):
    words, expected = published(name)
    monkeypatch.setattr(sys, "argv", ["omnicloud-cli", *extra, *words])
    cli.main()
    return expected


def test_billing_example_preserves_exact_json(examples, offline, monkeypatch, capsys):
    _, billing = offline
    billing.get_current_usage.return_value = examples.EXAMPLES["billing-usage-json"][
        "result"
    ]
    expected = invoke("billing-usage-json", monkeypatch)
    assert json.loads(capsys.readouterr().out) == json.loads(expected)
    billing.get_current_usage.assert_awaited_once_with()


def test_storage_example_reaches_missing_volume(offline, monkeypatch, capsys):
    controller, _ = offline
    request = httpx.Request(
        "GET",
        "https://ground.example/customer-controller/api/v1/storage/volumes/missing-volume",
    )
    response = httpx.Response(
        404,
        request=request,
        json={"detail": "storage volume was not found"},
        headers={"x-correlation-id": "00000000-0000-4000-8000-000000000004"},
    )
    controller.get_storage_volume.side_effect = httpx.HTTPStatusError(
        "missing", request=request, response=response
    )
    with pytest.raises(SystemExit) as exc:
        invoke("request-error", monkeypatch)
    assert exc.value.code == 1
    controller.get_storage_volume.assert_awaited_once_with("missing-volume")
    assert published("request-error")[1] in capsys.readouterr().err


@pytest.mark.parametrize("as_json", [False, True])
def test_wait_example_streams(examples, offline, monkeypatch, capsys, as_json):
    controller, _ = offline
    result = examples.EXAMPLES["wait-progress"]["result"]
    controller.get_run.side_effect = [
        {**result, "phase": phase}
        for phase in ("Pending", "Running", "Running", "Succeeded")
    ]
    monkeypatch.setattr(cli.asyncio, "sleep", AsyncMock())
    expected = invoke("wait-progress", monkeypatch, ["--json"] if as_json else [])
    output = capsys.readouterr()
    assert [call.args for call in controller.get_run.await_args_list] == [
        (result["runId"],)
    ] * 4
    if as_json:
        progress = [line for line in output.err.splitlines() if line.startswith("Run ")]
        assert progress == expected.splitlines()[:3]
        assert json.loads(output.out) == result
    else:
        assert output.out.strip() == expected
