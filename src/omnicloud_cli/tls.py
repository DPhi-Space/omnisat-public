"""Add approved platform trust to Python's normal public certificate store."""

import hashlib
import os
import ssl
import sys
from importlib import resources
from pathlib import Path

PLATFORM_CA_PATHS = (
    Path("/usr/local/share/ca-certificates/omnicloud-platform-root-ca.crt"),
    Path("/etc/ca-certificates/trust-source/anchors/omnicloud-platform-root-ca.crt"),
)
PINNED_CA_SHA256 = {"ad06e69e53d16a3b3ceab277af69cb48844cd5cb5ba9740a21cc07f8e255a4ff"}


def bundled_roots():
    for certificate in resources.files("omnicloud_cli").joinpath("certs").iterdir():
        if not certificate.name.endswith(".crt"):
            continue
        try:
            der = ssl.PEM_cert_to_DER_cert(certificate.read_text())
        except (OSError, ValueError):
            continue
        if hashlib.sha256(der).hexdigest() in PINNED_CA_SHA256:
            yield der


def tls_context(insecure=False, *, platform_paths=PLATFORM_CA_PATHS):
    context = ssl.create_default_context()
    for der in bundled_roots():
        context.load_verify_locations(cadata=der)
    if sys.platform.startswith("linux"):
        for certificate in platform_paths:
            if certificate.is_file():
                context.load_verify_locations(cafile=str(certificate))
    extra = os.environ.get("OMNICLOUD_CA_FILE")
    if extra:
        context.load_verify_locations(cafile=extra)
    if insecure:
        print(
            "Warning: TLS certificate verification disabled (--insecure).",
            file=sys.stderr,
        )
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return context
