"""Customer-facing mode, IDRS, and queue presentation for terminal output."""

from prompt_toolkit.formatted_text import FormattedText
from prompt_toolkit.styles import Style

MODE_COLORS = {"dev": "brightcyan", "realistic": "brightmagenta"}
BORDER_COLORS = {"dev": "#00E5FF", "realistic": "#FF4FD8"}
HELP_STYLES = {
    "command": "ansicyan bold",
    "key": "ansiyellow",
    "alias": "dim",
    "muted": "dim",
    "good": "ansigreen",
    "bad": "ansired",
    "unknown": "ansiyellow",
}
TERMINAL_STYLE = Style.from_dict(
    {
        "bottom-toolbar": "noreverse",
        **{f"help.{role}": style for role, style in HELP_STYLES.items()},
        **{
            f"mode-{mode} help.heading": f"{color} bold"
            for mode, color in BORDER_COLORS.items()
        },
        **{
            f"mode-{mode} frame.{part}": f"{color} bold"
            for mode, color in BORDER_COLORS.items()
            for part in ("border", "label")
        },
    }
)
STATUS_LEGEND = (
    "Status: bright cyan DEV · direct; bright magenta REALISTIC; "
    "green ● connected; red ○ disconnected; amber ◌ unknown/status unavailable; "
    "≡ pending count; ▶ active command (— idle); ⏸ pause reason. "
    "DEV uses direct access independently of the observed IDRS state."
)


def mode_text(mode):
    return "DEV · direct" if mode == "dev" else "REALISTIC"


def mode_fragments(mode):
    return FormattedText([(f"ansi{MODE_COLORS[mode]} bold", mode_text(mode))])


def prompt_fragments(mode=None):
    style = f"ansi{MODE_COLORS[mode]} bold" if mode in MODE_COLORS else ""
    return FormattedText([(style, "cc-cli> ")])


def status_fragments(mode, connection):
    indicator, color = {
        "connected": ("●", "ansigreen"),
        "disconnected": ("○", "ansired"),
        "unknown": ("◌", "ansiyellow"),
    }.get(connection, ("◌", "ansiyellow"))
    return FormattedText(
        [
            *mode_fragments(mode),
            ("", " | IDRS "),
            (color, indicator),
        ]
    )


def queue_fragments(mode, connection, pending, active=None, pause_reason=None):
    fragments = list(status_fragments(mode, connection))
    fragments.extend(
        [
            ("", f" | ≡ {pending} | ▶ "),
            ("", f"#{active}" if active is not None else "—"),
        ]
    )
    if pause_reason:
        fragments.extend([("", " | "), ("ansiyellow", f"⏸ {pause_reason}")])
    return FormattedText(fragments)


def transfer_fragments(progress, width, *, tick=0):
    """Fit progress into the space remaining after the status indicators."""
    import os

    if width < 1:
        return []
    label = "↑UL" if progress.direction == "uplink" else "↓DL"
    color = "#FF9F43" if progress.direction == "uplink" else "#4DA3FF"
    known = progress.total is not None and progress.phase in {
        "sending",
        "receiving",
        "complete",
    }
    percent = (
        min(100, int(100 * progress.transferred / progress.total))
        if progress.total
        else 0
    )
    if progress.phase == "complete":
        percent = 100
    detail = f"{percent}%" if known else progress.phase
    base = f"{label} {detail}"

    def size(value):
        for unit in ("B", "KiB", "MiB", "GiB"):
            if value < 1024 or unit == "GiB":
                return f"{value:.3g} {unit}"
            value /= 1024

    suffix = ""
    if progress.total is not None:
        suffix = f" {size(progress.transferred)}/{size(progress.total)}"
    elif progress.transferred:
        suffix = f" {size(progress.transferred)}"
    bar_width = min(10, width - len(base) - len(suffix) - 4)
    if bar_width < 3:
        suffix = ""
        bar_width = min(10, width - len(base) - 4)
    if bar_width >= 3:
        filled = int(bar_width * percent / 100) if known else None
        bar = "".join(
            "█"
            if (i < filled if filled is not None else i == tick % bar_width)
            else "░"
            for i in range(bar_width)
        )
        base = f"{label} [{bar}] {detail}{suffix}"
    return [("" if "NO_COLOR" in os.environ else color, base)]
