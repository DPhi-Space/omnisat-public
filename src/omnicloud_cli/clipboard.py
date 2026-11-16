"""Copy displayed text without a shell or exposing clipboard contents."""

import asyncio
import os
import shutil
import sys


def clipboard_command():
    if sys.platform == "darwin":
        command = "pbcopy"
    elif sys.platform.startswith("linux") and os.environ.get("WAYLAND_DISPLAY"):
        command = "wl-copy"
    elif sys.platform.startswith("linux") and os.environ.get("DISPLAY"):
        command = "xclip"
    else:
        raise ValueError(
            "Clipboard unavailable: use a macOS, Wayland or X11 desktop session."
        )
    if not shutil.which(command):
        package = "wl-clipboard" if command == "wl-copy" else command
        raise ValueError(
            f"Clipboard unavailable: install {package} or rerun guided setup."
        )
    return [command, "-selection", "clipboard"] if command == "xclip" else [command]


async def copy_text(text):
    process = None
    try:
        command = clipboard_command()
        process = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.wait_for(process.communicate(text.encode("utf-8")), 3)
        if process.returncode:
            raise ValueError(
                "Clipboard copy failed: check your desktop clipboard service."
            )
    except (OSError, asyncio.TimeoutError) as error:
        raise ValueError(
            "Clipboard copy failed: check your desktop clipboard service."
        ) from error
    finally:
        if process is not None and process.returncode is None:
            process.kill()
            await process.wait()
