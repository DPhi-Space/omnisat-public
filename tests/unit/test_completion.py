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
        "realistic",
        "dev",
    }
