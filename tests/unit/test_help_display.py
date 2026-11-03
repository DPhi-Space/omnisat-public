from io import StringIO

import pytest
from prompt_toolkit.document import Document
from rich.console import Console

from omnicloud_cli.command_line import _command_parser
from omnicloud_cli.help_display import HelpLexer, help_document


def test_overview_groups_and_aliases_follow_parser():
    parser = _command_parser()
    help = help_document(parser)
    headings = [text for line in help.lines for role, text in line if role == "heading"]
    assert headings[:4] == ["Commands", "Queue", "Layout and shortcuts", "Status"]
    for name in ("storage (s)", "workload (wl, w)", "billing (bl)"):
        assert help.text.count(name) == 1
    for text in ("queue cancel ID", "queue login", "Ctrl-L", "j/k", "↑UL / ↓DL"):
        assert text in help.text
    assert "\x1b" not in help.text


@pytest.mark.parametrize("words", [("storage",), ("s", "u"), ("build", "create")])
def test_contextual_help_preserves_argparse_text(words, capsys):
    parser = _command_parser()
    with pytest.raises(SystemExit):
        parser.parse_args([*words, "--help"])
    expected = capsys.readouterr().out.rstrip()
    help = help_document(parser, words)
    assert help.success
    assert help.text == expected
    assert "Queue\n" not in help.text
    assert any(role == "heading" for line in help.lines for role, _ in line)


def test_unknown_command_returns_error():
    help = help_document(_command_parser(), ["nonexistent"])
    assert not help.success
    assert "invalid choice" in help.text


@pytest.mark.parametrize("mode,color", [("dev", "00e5ff"), ("realistic", "ff4fd8")])
def test_help_adapters_color_and_plain_text(monkeypatch, mode, color):
    monkeypatch.delenv("NO_COLOR", raising=False)
    help = help_document(_command_parser())
    lexer = HelpLexer()
    lexer.document = help
    get_line = lexer.lex_document(Document(help.text))
    assert get_line(0) == [("class:help.heading", "Commands")]
    styled = help.rich_text(mode)
    assert styled.plain == help.text
    assert color in str(styled.spans[0].style).lower()
    output = StringIO()
    Console(
        file=output,
        width=80,
        force_terminal=True,
        color_system="truecolor",
        no_color=False,
    ).print(styled)
    assert "\x1b[" in output.getvalue()
    monkeypatch.setenv("NO_COLOR", "1")
    assert get_line(0) == [("", "Commands")]
    assert not help.rich_text(mode).spans
