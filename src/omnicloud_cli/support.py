"""Local diagnostics for requests to Ground."""

import re
import socket
import ssl
from importlib.metadata import PackageNotFoundError, version

import httpx

try:
    _version = version("omnicloud-cli")
except PackageNotFoundError:
    _version = ""

VERSION_HEADER = (
    {"X-OmniCloud-CLI-Version": _version}
    if re.fullmatch(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}", _version)
    else {}
)


def ground_request_id(response):
    value = response.headers.get("x-request-id", "")
    return value if re.fullmatch(r"[0-9a-f]{32}", value) else None


def annotate(error, *, response=None, cause=None, request_id=None):
    error.ground_request_id = (
        ground_request_id(response) if response is not None else request_id
    )
    error.ground_diagnostic = diagnostic(cause)
    return error


def diagnostic(error):
    while error is not None:
        if isinstance(error, socket.gaierror):
            return "DNS lookup failed"
        if isinstance(error, ssl.SSLError):
            return "TLS connection failed"
        if isinstance(error, httpx.TimeoutException):
            return "Connection timed out"
        cause = error.__cause__
        if cause is None and isinstance(error, httpx.RequestError):
            return "Network connection failed"
        error = cause
    return None
