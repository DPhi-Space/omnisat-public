"""Customer-visible terminal status stays compact, distinct, and readable."""

from io import StringIO
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from prompt_toolkit import print_formatted_text
from prompt_toolkit.formatted_text import fragment_list_to_text
from prompt_toolkit.output import ColorDepth
from prompt_toolkit.output.defaults import create_output

from omnicloud_cli.command_queue import CommandQueue, QueuedCommand
from omnicloud_cli.status_display import (
    MODE_COLORS,
    STATUS_LEGEND,
    mode_fragments,
    prompt_fragments,
    queue_fragments,
    status_fragments,
)


@pytest.mark.parametrize("mode,badge", [("dev", "DEV "), ("realistic", "REAL")])
@pytest.mark.parametrize(
    "state,indicator,color",
    [
        ("connected", "●", "ansigreen"),
        ("disconnected", "○", "ansired"),
        ("unknown", "◌", "ansiyellow"),
        ("GSM unreachable", "◌", "ansiyellow"),
    ],
)
def test_mode_and_connection_are_independent(mode, badge, state, indicator, color):
    fragments = status_fragments(mode, state)
    assert fragment_list_to_text(fragments) == f"{badge} | IDRS  {indicator}"
    assert (color, indicator) in fragments
    assert (f"ansi{MODE_COLORS[mode]} bold", badge) in fragments
    assert "GSM" not in fragment_list_to_text(fragments)
    assert "\x1b" not in fragment_list_to_text(fragments)


@pytest.mark.parametrize("mode", ["dev", "realistic"])
def test_prompt_matches_mode_badge(mode):
    assert mode_fragments(mode)[0][0] == prompt_fragments(mode)[0][0]
    assert fragment_list_to_text(prompt_fragments(mode)) == "dphi> "
    assert prompt_fragments()[0][0] == ""  # Non-gateway sessions stay neutral.


def test_queue_idle_active_and_pause_display():
    queue = CommandQueue(
        SimpleNamespace(),
        SimpleNamespace(mode="dev", connection="disconnected"),
        Mock(),
        {},
        lambda message: None,
    )
    queue.authentication = "authenticated"
    assert (
        queue.label().splitlines()[0].split("SIM")[0].rstrip()
        == "DEV  | IDRS  ○ | ≡ 0 | ▶ — commands"
    )
    pending = QueuedCommand(7, SimpleNamespace(command="storage"))
    active = QueuedCommand(6, SimpleNamespace(command="storage"), state="active")
    queue.records.extend([active, pending])
    queue.queues["commands"].active = active
    queue.pause_reason = "unknown outcome"
    assert (
        queue.label().splitlines()[0].split("SIM")[0].rstrip()
        == "DEV  | IDRS  ○ | ≡ 1 | ▶ #6 | ⏸ unknown outcome commands"
    )
    assert "auth" not in queue.label().splitlines()[0].split("SIM")[0].rstrip()
    assert "pending:" not in queue.label().splitlines()[0].split("SIM")[0].rstrip()
    assert "GSM" not in queue.label().splitlines()[0].split("SIM")[0].rstrip()
    queue.pause_reason = None
    assert "⏸" not in queue.label().splitlines()[0].split("SIM")[0].rstrip()


def test_waiting_uses_the_same_compact_footer_as_execution():
    assert (
        fragment_list_to_text(queue_fragments("realistic", "disconnected", 0, active=2))
        == "REAL | IDRS  ○ | ≡ 0 | ▶ #2"
    )


def test_active_captured_mode_is_only_shown_after_a_mode_switch():
    assert (
        fragment_list_to_text(
            queue_fragments("dev", "disconnected", 0, active=2, active_mode="realistic")
        )
        == "DEV  | IDRS  ○ · next | ≡ 0 | ▶ #2 REAL"
    )
    assert (
        fragment_list_to_text(
            queue_fragments(
                "realistic", "connected", 0, active=2, active_mode="realistic"
            )
        )
        == "REAL | IDRS  ● | ≡ 0 | ▶ #2"
    )


def test_authentication_text_is_preserved_without_wait_or_cancellation_labels():
    footer = fragment_list_to_text(
        queue_fragments(
            "realistic",
            "unknown",
            0,
            active=2,
            active_mode="realistic",
            authentication="authenticating",
        )
    )
    assert footer == "REAL | IDRS  ◌ | ≡ 0 | ▶ #2 | authenticating"
    assert "waiting for IDRS" not in footer
    assert "cancel" not in footer


@pytest.mark.parametrize(
    "reason",
    [
        "user",
        "command failed",
        "unknown outcome",
        "credentials required",
        "authentication",
    ],
)
def test_pause_reason_stays_actionable(reason):
    assert fragment_list_to_text(
        queue_fragments("realistic", "unknown", 2, pause_reason=reason)
    ).endswith("⏸ " + reason)


def test_plain_output_and_legend_remain_readable_without_color(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    stream = StringIO()
    output = create_output(stdout=stream)
    assert ColorDepth.from_env() == ColorDepth.DEPTH_1_BIT
    print_formatted_text(
        queue_fragments("dev", "unknown", 3, active=9, pause_reason="user"),
        output=output,
    )
    assert stream.getvalue().strip() == "DEV  | IDRS  ◌ | ≡ 3 | ▶ #9 | ⏸ user"
    assert "\x1b" not in stream.getvalue()
    for symbol in ("●", "○", "◌", "≡", "▶", "⏸"):
        assert symbol in STATUS_LEGEND


def test_toolbar_colors_are_not_inverted():
    from omnicloud_cli.status_display import TERMINAL_STYLE

    attrs = TERMINAL_STYLE.get_attrs_for_style_str("class:bottom-toolbar ansigreen")
    assert attrs.reverse is False
    assert attrs.color == "ansigreen"
