import hashlib
import ssl
from pathlib import Path

from omnicloud_cli.command_line import _tls_context

ROOT = Path(__file__).resolve().parents[2]


def test_scoped_platform_ca_trust_keeps_tls_verification_enabled(monkeypatch):
    certificate = ROOT / "certs/omnicloud-platform-root-ca.crt"
    der = ssl.PEM_cert_to_DER_cert(certificate.read_text())
    fingerprint = hashlib.sha256(der).hexdigest().upper()
    expected = (ROOT / "certs/omnicloud-platform-root-ca.sha256").read_text().strip()
    assert fingerprint == expected.replace(":", "")
    assert expected in (ROOT / "docs/getting-started.md").read_text()

    monkeypatch.setenv("SSL_CERT_FILE", str(certificate))
    context = _tls_context(False)

    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True
    assert der in context.get_ca_certs(binary_form=True)


def test_installed_ca_is_loaded_when_python_default_store_omits_it(
    monkeypatch, tmp_path
):
    from omnicloud_cli import command_line as cli

    certificate = ROOT / "certs/omnicloud-platform-root-ca.crt"
    installed = tmp_path / "installed.crt"
    installed.write_bytes(certificate.read_bytes())
    # Model an isolated Python runtime whose default store excludes OS anchors.
    monkeypatch.setattr(cli, "_PLATFORM_CA_PATHS", (installed,), raising=False)
    monkeypatch.setattr(
        cli.ssl,
        "create_default_context",
        lambda: ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT),
    )
    context = cli._tls_context(False)
    assert ssl.PEM_cert_to_DER_cert(certificate.read_text()) in context.get_ca_certs(
        binary_form=True
    )
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname


def test_bundled_ca_matches_source_and_is_added_on_every_os(monkeypatch):
    from omnicloud_cli import tls

    certificate = ROOT / "certs/omnicloud-platform-root-ca.crt"
    packaged = ROOT / "src/omnicloud_cli/certs/omnicloud-platform-root-ca.crt"
    assert packaged.read_bytes() == certificate.read_bytes()
    der = ssl.PEM_cert_to_DER_cert(certificate.read_text())
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.delenv("OMNICLOUD_CA_FILE", raising=False)
    baseline = set(ssl.create_default_context().get_ca_certs(binary_form=True))
    for platform in ("darwin", "linux"):
        monkeypatch.setattr(tls.sys, "platform", platform)
        context = tls.tls_context(platform_paths=())
        roots = set(context.get_ca_certs(binary_form=True))
        assert der in roots
        assert baseline <= roots
        assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED


def test_unapproved_bundle_adds_no_trust(monkeypatch):
    from omnicloud_cli import tls

    monkeypatch.setattr(tls, "PINNED_CA_SHA256", set())
    monkeypatch.setattr(
        tls.ssl,
        "create_default_context",
        lambda: ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT),
    )
    monkeypatch.delenv("OMNICLOUD_CA_FILE", raising=False)
    assert tls.tls_context(platform_paths=()).get_ca_certs(binary_form=True) == []


def test_optional_ca_adds_to_trust(monkeypatch):
    from omnicloud_cli import tls

    certificate = ROOT / "certs/omnicloud-platform-root-ca.crt"
    monkeypatch.setattr(tls, "PINNED_CA_SHA256", set())
    monkeypatch.setattr(
        tls.ssl,
        "create_default_context",
        lambda: ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT),
    )
    monkeypatch.setenv("OMNICLOUD_CA_FILE", str(certificate))
    context = tls.tls_context(platform_paths=())
    assert ssl.PEM_cert_to_DER_cert(certificate.read_text()) in context.get_ca_certs(
        binary_form=True
    )
