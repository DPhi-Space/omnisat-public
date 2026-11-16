import os
import sys
from unittest.mock import patch

import pytest

from omnicloud_cli import clipboard


@pytest.mark.parametrize(
    "platform,environment,expected",
    [
        ("darwin", {}, ["pbcopy"]),
        ("linux", {"WAYLAND_DISPLAY": "wayland-1", "DISPLAY": ":0"}, ["wl-copy"]),
        ("linux", {"DISPLAY": ":0"}, ["xclip", "-selection", "clipboard"]),
    ],
)
def test_backend(platform, environment, expected):
    with (
        patch.object(clipboard.sys, "platform", platform),
        patch.dict(os.environ, environment, clear=True),
        patch.object(clipboard.shutil, "which", return_value="/bin/utility"),
    ):
        assert clipboard.clipboard_command() == expected


def test_headless_and_missing_utility_are_actionable(monkeypatch):
    monkeypatch.setattr(clipboard.sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    with pytest.raises(ValueError, match="desktop session"):
        clipboard.clipboard_command()
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    monkeypatch.setattr(clipboard.shutil, "which", lambda _: None)
    with pytest.raises(ValueError, match="install wl-clipboard"):
        clipboard.clipboard_command()


async def test_copy_uses_utf8_stdin_and_no_shell(tmp_path, monkeypatch):
    target = tmp_path / "clipboard"
    helper = tmp_path / "utility.py"
    helper.write_text(
        "import sys\nfrom pathlib import Path\nPath(sys.argv[1]).write_bytes(sys.stdin.buffer.read())\n"
    )
    monkeypatch.setattr(
        clipboard,
        "clipboard_command",
        lambda: [sys.executable, str(helper), str(target)],
    )
    text = "表 café é\n┌─┐\n$(touch never); `echo secret`"
    await clipboard.copy_text(text)
    assert target.read_text() == text
    assert not (tmp_path / "never").exists()


async def test_copy_failure_does_not_expose_text(monkeypatch):
    monkeypatch.setattr(
        clipboard,
        "clipboard_command",
        lambda: [sys.executable, "-c", "import sys; sys.exit(1)"],
    )
    with pytest.raises(ValueError, match="desktop clipboard service") as error:
        await clipboard.copy_text("private clipboard content")
    assert "private" not in str(error.value)


async def test_timeout_reaps_child(monkeypatch):
    monkeypatch.setattr(
        clipboard,
        "clipboard_command",
        lambda: [sys.executable, "-c", "import time; time.sleep(30)"],
    )
    original = clipboard.asyncio.wait_for
    monkeypatch.setattr(
        clipboard.asyncio, "wait_for", lambda future, timeout: original(future, 0.02)
    )
    with pytest.raises(ValueError, match="copy failed"):
        await clipboard.copy_text("text")
