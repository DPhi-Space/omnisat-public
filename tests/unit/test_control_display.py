import io
from datetime import datetime, timedelta, timezone

import pytest
from rich.console import Console

from omnicloud_cli import command_line


def display(monkeypatch, result, *options):
    output = io.StringIO()
    monkeypatch.setattr(command_line, "console", Console(file=output, width=160))
    args = command_line._command_parser().parse_args(["bl", "control", "get", *options])
    command_line._render_billing(result, args, as_json="--json" in options)
    return output.getvalue()


@pytest.mark.parametrize(
    ("decision", "status", "reason"),
    [
        ("allow_included", "Allowed", "Included allowance remains"),
        ("allow_overage", "Allowed", "Resource overage permitted"),
        ("deny_no_entitlement", "Blocked", "No resource entitlement"),
        ("deny_allowance_exhausted", "Blocked", "Resource allowance exhausted"),
    ],
)
def test_decision_explanations(monkeypatch, decision, status, reason):
    result = {"meters": [{"meter": "gpu", "decision": decision, "uncertain": False}]}
    output = display(monkeypatch, result)
    assert status in output and reason in output
    assert decision not in output
    assert "Resource Class" not in output
    assert "Overage Limit" in output
    assert decision in display(monkeypatch, result, "--verbose")
    assert decision in display(monkeypatch, result, "--json")


@pytest.mark.parametrize(
    "extra",
    [
        {
            "valid_until": (
                datetime.now(timezone.utc) - timedelta(minutes=1)
            ).isoformat()
        },
        {"control_availability": "accounting_storage_exhausted"},
        {"accounting_time_status": "untrusted"},
    ],
)
def test_unusable_snapshots_never_claim_allowance(monkeypatch, extra):
    output = display(
        monkeypatch,
        {"meters": [{"meter": "cpu", "decision": "allow_included"}], **extra},
    )
    assert "Blocked" in output
    assert "Allowed" not in output


@pytest.mark.parametrize(
    "limit,remaining,warning", [("2", "1", True), (None, None, False)]
)
def test_resource_allowance_and_uncertainty(monkeypatch, limit, remaining, warning):
    result = {
        "meters": [
            {
                "meter": "gpu",
                "resource_class": "thor",
                "decision": "allow_overage",
                "uncertain": True,
                "unit": "capacity_unit_hour",
                "overage_enabled": True,
                "remaining_included_quantity": "0",
                "overage_quantity": "1",
                "overage_limit_quantity": limit,
                "remaining_overage_quantity": remaining,
                "warning": warning,
            }
        ]
    }
    output = display(monkeypatch, result)
    assert "Allowed" in output
    assert "reservation evidence uncertain" in output
    assert "Resource Class" in output and "thor" in output
    assert ("Unlimited" in output) == (limit is None)
    assert ("Warning level reached" in output) == warning
    assert "USD" not in output
