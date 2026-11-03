"""Collect in-memory credentials without exposing them to shell history or stdout."""

import os
import sys

from prompt_toolkit import PromptSession
from prompt_toolkit.history import DummyHistory
from prompt_toolkit.output.defaults import create_output

from omnicloud_cli.status_display import TERMINAL_STYLE


async def read_password(
    *, use_environment=True, input=None, output=None, bottom_toolbar=None
):
    if use_environment and (password := os.environ.get("KEYCLOAK_PASSWORD")):
        return password
    if input is None and not sys.stdin.isatty():
        raise ValueError("Set KEYCLOAK_PASSWORD or provide an interactive terminal.")
    session = PromptSession(
        input=input,
        output=output if output is not None else create_output(stdout=sys.stderr),
        history=DummyHistory(),
        bottom_toolbar=bottom_toolbar,
        style=TERMINAL_STYLE,
    )
    while True:
        password = await session.prompt_async("Password: ", is_password=True)
        if password:
            return password
        print("Password must not be empty.", file=sys.stderr)
