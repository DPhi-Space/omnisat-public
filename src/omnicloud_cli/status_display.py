"""Customer-facing mode, GEO ISL, and queue presentation for terminal output."""

from prompt_toolkit.formatted_text import FormattedText
from prompt_toolkit.styles import Style

MODE_COLORS = {"dev": "brightcyan", "real": "brightmagenta"}
BORDER_COLORS = {"dev": "#00E5FF", "real": "#FF4FD8"}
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
    "Status: bright cyan DEV; bright magenta REAL; "
    "The first row shows the selected mode and SIM time; captured operation modes remain in queue list. "
    "green ● connected; red ○ disconnected; amber ◌ unknown/status unavailable; "
    "≡ pending count; ▶ active operation (— idle); ⏸ pause reason. "
    "DEV uses direct access independently of the observed GEO ISL state. "
    "Commands share the GEO ISL row; uplinks share SBand and downlinks share XBand. S/X-band forecasts use simulation UTC: ● inside window, ○ outside/no pass, ◌ unavailable. Predicted visibility does not guarantee "
    "usable contact or transfer completion. "
    "SIM is simulation UTC sampled once per minute, without local ticking; — means unavailable."
)


def mode_text(mode):
    return "DEV " if mode == "dev" else "REAL"


def mode_fragments(mode):
    return FormattedText([(f"ansi{MODE_COLORS[mode]} bold", mode_text(mode))])


def prompt_fragments(mode=None):
    style = f"ansi{MODE_COLORS[mode]} bold" if mode in MODE_COLORS else ""
    return FormattedText([(style, "dphi> ")])


def status_fragments(mode, connection, *, include_mode=True):
    indicator, color = {
        "connected": ("●", "ansigreen"),
        "disconnected": ("○", "ansired"),
        "unknown": ("◌", "ansiyellow"),
    }.get(connection, ("◌", "ansiyellow"))
    return FormattedText(
        [
            *(mode_fragments(mode) if include_mode else []),
            ("", " | GEO ISL  " if include_mode else "GEO ISL  "),
            (color, indicator),
        ]
    )


def queue_fragments(
    mode,
    connection,
    pending,
    active=None,
    pause_reason=None,
    active_mode=None,
    authentication=None,
    *,
    link_fragments=None,
    queue_name=None,
):
    """Render queue state beside GEO ISL or a supplied band-visibility prefix.

    Indicators describe GEO ISL connectivity or predicted band visibility, rather
    than transfer completion. Cancellation remains available through
    ``queue cancel`` and its response messages.  An active captured mode is only
    useful when it differs from the selected mode.
    """
    fragments = list(
        status_fragments(mode, connection) if link_fragments is None else link_fragments
    )
    if active_mode and active_mode != mode:
        # Keep ``next`` attached to the selected mode rather than the GEO ISL
        # observation it precedes.
        fragments.append(("", " · next"))
    fragments.extend(
        [
            ("", f" | ≡ {pending} | ▶ "),
            ("", f"#{active}" if active is not None else "—"),
        ]
    )
    if active is not None and active_mode and active_mode != mode:
        fragments.extend(
            [
                ("", " "),
                (
                    f"ansi{MODE_COLORS[active_mode]} bold",
                    mode_text(active_mode).strip(),
                ),
            ]
        )
    if queue_name:
        fragments.append(("", " " + queue_name))
    if authentication == "authenticating":
        fragments.extend([("", " | "), ("ansiyellow", "authenticating")])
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
        "simulating",
        "uplinking",
    }
    percent = (
        min(100, int(100 * progress.transferred / progress.total))
        if progress.total
        else 0
    )
    if progress.phase == "complete":
        percent = 100
    detail = f"{percent}%" if known else progress.phase
    if progress.phase == "simulating":
        detail = f"sim {percent}%"
    elif progress.phase == "uplinking":
        detail = f"S {percent}%"
    elif progress.phase == "queued":
        detail = f"queue #{progress.queue_position}"
    elif progress.phase == "fetch_queued":
        detail = f"fetch queue #{progress.queue_position}"
    elif progress.phase == "waiting_channel":
        detail = "waiting"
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
    if len(base) > width:
        short = {
            "confirming": "confirm",
            "authenticating": "auth",
            "waiting_channel": "wait",
            "fetch_queued": "fetch queue",
            "waiting_idrs": "IDRS",
            "waiting_equipment": "SDR",
            "waiting_s": "S pass",
            "waiting_x": "X receive",
        }.get(progress.phase, progress.phase)
        base = f"{label} {short}"
        if len(base) > width:
            base = label if len(label) <= width else ""
    return [("" if "NO_COLOR" in os.environ else color, base)]
