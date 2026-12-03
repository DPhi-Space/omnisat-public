from prompt_toolkit.completion import CompleteEvent
from prompt_toolkit.document import Document
from prompt_toolkit.formatted_text import fragment_list_to_text

from omnicloud_cli import command_line as cli
from omnicloud_cli.completion import CustomerCompleter


def suggestions(text, *, queue_controls=True):
    return list(
        CustomerCompleter(
            {"run-123"}, {"build-456"}, queue_controls=queue_controls
        ).get_completions(Document(text), CompleteEvent())
    )


def test_grouped_commands_alias_matching_and_canonical_insertion():
    items = suggestions("")
    labels = {item.text: fragment_list_to_text(item.display) for item in items}
    assert labels["storage"] == "storage (s)"
    assert labels["workload"] == "workload (wl, w)"
    assert "s" not in labels and "wl" not in labels
    item = next(item for item in suggestions("wl") if item.text == "workload")
    assert item.start_position == -2
    assert Document("wl").text[: item.start_position] + item.text == "workload"
    assert cli._command_parser().parse_args(["s", "l"]).storage_command == "list"


def test_subcommand_grouping_and_noncommand_completion():
    for prefix in ("storage ", "s "):
        items = suggestions(prefix)
        assert any(
            item.text == "list" and fragment_list_to_text(item.display) == "list (l)"
            for item in items
        )
        assert not any(item.text == "l" for item in items)
    assert [item.text for item in suggestions("run get run-")] == ["run-123"]
    assert [item.text for item in suggestions("build get build-")] == ["build-456"]
    assert "--verbose" in [item.text for item in suggestions("billing usage --v")]
    assert [item.text for item in suggestions("layout r")] == ["right"]
    assert [item.text for item in suggestions("queue res")] == ["resume"]
    assert "queue" not in [item.text for item in suggestions("", queue_controls=False)]
    assert "s" in cli._completion_candidates("s", "s", set())


def test_login_and_mode_queue_control_completions():
    assert "login" in [item.text for item in suggestions("log")]
    assert "login" not in [item.text for item in suggestions("queue ")]
    assert "--mode" in [item.text for item in suggestions("queue pause uplink ")]
    assert [item.text for item in suggestions("queue list --mode ")] == [
        "dev",
        "real",
        "all",
    ]


def test_interactive_mode_completions():
    from prompt_toolkit.document import Document

    from omnicloud_cli.completion import CustomerCompleter

    completer = CustomerCompleter([], [], queue_controls=True)
    assert "mode" in {c.text for c in completer.get_completions(Document("mo"), None)}
    assert {c.text for c in completer.get_completions(Document("mode "), None)} == {
        "real",
        "real",
        "dev",
    }


def test_image_import_completion_handles_actions_ids_and_quoted_archives():
    hints = {
        "volumes": ["inputs", "list"],
        "ids": ["imp-123"],
        "archives": {"inputs": ["nested/camera image.tar"], "list": ["other.tar"]},
    }
    completer = CustomerCompleter([], [], import_hints=lambda: hints)

    def complete(text):
        return list(completer.get_completions(Document(text), CompleteEvent()))

    first = {fragment_list_to_text(item.display) for item in complete("i i ")}
    assert {
        "default",
        "inputs",
        "list",
        "get",
        "history",
        "wait",
        "logs",
        "cancel",
    } <= first
    assert [item.text for item in complete("image import get imp-")] == ["123"]
    (archive,) = complete("i import inputs 'nested/camera ")
    assert archive.text == "image.tar'"
    assert not complete("i import default nested/")
    assert [item.text for item in complete("i import history --phase S")] == [
        "ucceeded"
    ]


def test_image_import_cache_and_shell_completion_are_scoped(monkeypatch, tmp_path):
    import argparse
    import base64
    import json
    from types import SimpleNamespace

    from omnicloud_cli import import_completion

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))

    def token(tenant, name):
        claims = {"iss": "test", "sub": name, "tenant_id": [tenant]}
        payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode()
        return f"header.{payload}.signature"

    endpoint = cli.GROUND
    first_token = token("tenant-a", "one")
    identity = import_completion.identity_for_token(first_token)
    import_completion.set_current_identity(first_token)
    import_completion.remember(
        SimpleNamespace(command="storage", storage_command="uplink"),
        {"operation": "uplink", "pvc": "inputs", "remotePath": "new.tar"},
        endpoint,
        first_token,
    )
    import_completion.remember(
        SimpleNamespace(command="storage", storage_command="files", pvc_name="inputs"),
        {"files": [{"path": "nested/camera image.tar"}, {"path": "ignore.txt"}]},
        endpoint,
        first_token,
    )
    import_completion.remember(
        SimpleNamespace(command="image-import"),
        {"imports": [{"importId": "imp-123"}]},
        endpoint,
        first_token,
    )
    assert import_completion.hints(endpoint, identity)["archives"] == {
        "inputs": ["nested/camera image.tar", "new.tar"]
    }
    assert not import_completion.hints("https://other.example", identity)
    for other in (token("tenant-b", "one"), token("tenant-a", "two")):
        assert not import_completion.hints(
            endpoint, import_completion.identity_for_token(other)
        )

    args = argparse.Namespace(
        spacecraft="thor-devkit-stable", volume_or_action="inputs"
    )
    shell = cli._import_shell_completer(archive=True)
    assert shell("nested/", parsed_args=args) == ["nested/camera image.tar"]
    args.volume_or_action = "get"
    assert shell("imp-", parsed_args=args) == ["imp-123"]
    args.spacecraft = "thor-devkit-01"
    assert shell("imp-", parsed_args=args) == []
    args.spacecraft = "thor-devkit-stable"
    import_completion.set_current_identity(None)
    assert shell("imp-", parsed_args=args) == []
