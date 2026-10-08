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
