"""Plain-language billing admission display."""

from datetime import datetime, timezone
from decimal import Decimal

from rich.console import Console
from rich.table import Table

_DECISIONS = {
    "allow_included": ("Allowed", "Included allowance remains"),
    "allow_overage": ("Allowed", "Resource overage permitted"),
    "deny_no_entitlement": ("Blocked", "No resource entitlement"),
    "deny_allowance_exhausted": ("Blocked", "Resource allowance exhausted"),
}


def _blocking_reason(result: dict) -> str | None:
    if result.get("control_availability", "available") != "available":
        return "Billing control is unavailable"
    if result.get("accounting_time_status", "trusted") != "trusted":
        return "Accounting time cannot be trusted"
    if result.get("valid_until"):
        try:
            expires = datetime.fromisoformat(result["valid_until"])
            if expires.tzinfo is None or expires <= datetime.now(timezone.utc):
                return "Billing control snapshot has expired"
        except (ValueError, TypeError):
            return "Billing control expiry cannot be verified"
    return None


def render_control(console: Console, result: dict) -> None:
    console.print("[bold]Billing admission · New workloads[/bold]")
    blocked = _blocking_reason(result)
    if blocked:
        console.print(f"[red]Blocked: {blocked}[/red]")
    table = Table("Resource", "Status", "Reason")
    meters = result.get("meters", [])
    classes = any(meter.get("resource_class") for meter in meters)
    if classes:
        table.add_column("Resource Class")
    for meter in meters:
        status, reason = _DECISIONS.get(
            meter.get("decision"), ("Unknown", "Admission decision unavailable")
        )
        if blocked:
            status, reason = "Blocked", blocked
        elif meter.get("uncertain"):
            reason += "; reservation evidence uncertain"
        resource = {"cpu": "CPU", "gpu": "GPU"}.get(
            meter.get("meter"), str(meter.get("meter", "Unknown")).capitalize()
        )
        row = [resource, status, reason]
        if classes:
            row.append(meter.get("resource_class") or "—")
        table.add_row(*row)
    console.print(table)
    allowances = Table(
        "Resource",
        "Unit",
        "Included Left",
        "Overage Used",
        "Overage Limit",
        "Overage Left",
        "Warning",
    )
    for meter in meters:

        def quantity(field):
            item = meter.get(field)
            if field not in meter:
                return "—"
            if item is None and meter.get("overage_enabled"):
                return "Unlimited"
            return "—" if item is None else f"{Decimal(item).normalize():f}"

        allowances.add_row(
            str(meter.get("meter", "Unknown")),
            str(meter.get("unit", "—")),
            quantity("remaining_included_quantity"),
            quantity("overage_quantity"),
            quantity("overage_limit_quantity"),
            quantity("remaining_overage_quantity"),
            "Warning level reached" if meter.get("warning") else "—",
        )
    console.print(allowances)
    console.print("A workload must pass every resource it requests.")
    console.print("Storage does not affect compute admission.")
    console.print("Capacity and Kubernetes availability are checked separately.")
