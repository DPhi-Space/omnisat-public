"""CONOPS imaging: plan a pass, image the target, segment it, analyse it, downlink it.

One module, one Job, and one callback listener. The listener starts before the Job
submits its capture request, so callback payloads stay in the Job process rather than
crossing the tenant storage volume.

The driver runs eight phases, each announced with a `phase=` line:

    0 plan         ask the camera when each of ~76 ground targets next comes into view,
                   rank them, and take the soonest
    1 task         put the camera in `idle` and fire ONE `capture_image` at that target
    2 slew         hold until that window opens, watching the pointing error
    3 capture      collect the frame the camera POSTs to the Job callback listener
    4 segment      MobileSAM on the GPU, plus the structured facts about what it found
    5 characterise what the SPACECRAFT was doing across the pass, from telemetry-service
    6 analyse      a short observation report from the platform's vLLM endpoint
    7 downlink     downlink the frame, the report and the pass record, and wait for
                   `completed`

Phase 0 is what makes this runnable at any time. The camera owns the orbital maths on
both sides -- `POST /access` predicts the window, and the capture gate decides the
exposure -- so this driver never carries a TLE, and never assumes a particular target is
about to pass. Pinning one target with TARGET_LAT/TARGET_LON is still possible, and still
plans, so the waits stay bounded either way.

Every wait has a deadline derived from that plan. A wait that expires says what it was
waiting for, how long it waited, and what it last saw: the retired version of this demo
looped forever on a `while True` and its only symptom was silence.

The Job still mounts the tenant `default` PVC at /data for its durable artifacts, but the
capture callback is delivered directly to the listener in this same process.

The Job runs as a generated Workload Pod, so Customer Controller injects
OMNISAT_TOKEN_URL / OMNISAT_CLIENT_ID / OMNISAT_CLIENT_SECRET, the Default Workload
Machine Account. Every call to the first-party APIs carries a token minted from those.
"""

import base64
import json
import os
import sys
import time
from datetime import datetime
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import import_module
from math import isnan
from operator import itemgetter
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Thread
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

GATEWAY = "https://api.dphi.space"

CAMERA_API = os.getenv("CAMERA_API_URL", f"{GATEWAY}/camera/api/v1")
DOWNLINK_API = os.getenv("DOWNLINK_API_URL", f"{GATEWAY}/downlink/api/v1")

# telemetry-service rides the same gateway, and a Tenant granted `telemetry.read` reaches
# it exactly like the two above. What it is FOR is the constraint worth copying: it is the
# historical surface, deliberately outside every control path, and it answers seconds to
# tens of seconds behind the spacecraft (KV bucket -> JetStream -> relay -> Alloy ->
# VictoriaMetrics). Phase 5 reports on a capture that already exists. Nothing in this demo
# waits on it, gates on it, or points an instrument with it -- phase 2 reads camera-service
# for that, which reads current state from the Domain Telemetry KV bucket. Keep that split
# in your own Workloads.
TELEMETRY_API = os.getenv("TELEMETRY_API_URL", f"{GATEWAY}/telemetry/api/v1")

# AI inference is exposed through the same public gateway as the other customer APIs.
# The URL and model remain overridable so the example can follow the live model catalog.
VLLM_URL = os.getenv("VLLM_URL", f"{GATEWAY}/vllm/v1/chat/completions")
VLLM_MODEL = os.getenv("VLLM_MODEL", "qwen2.5-0.5b-instruct")

# Runtime state lives OUTSIDE the Image Build context directory (`conops-imaging/`), so a
# run never adds files to what the next build would package.
RUN_DIRECTORY = Path(os.getenv("CONOPS_RUN_DIRECTORY", "/data/conops-imaging-run"))

# Port 8080 is not a free choice: camera-service declares its tenant-callback egress on
# exactly this port, so a receiver on any other port is dropped.
CALLBACK_PORT = int(os.getenv("CALLBACK_PORT", "8080"))
MAX_CALLBACK_BYTES = 100 * 1024 * 1024

SAM_WEIGHTS = Path(os.getenv("SAM_WEIGHTS", "/app/mobile_sam.pt"))
POLL_SECONDS = float(os.getenv("POLL_SECONDS", "5"))
REQUEST_TIMEOUT_SECONDS = 30
# The downlink accept path makes two synchronous inter-service calls before it can answer
# 202, and the request body carries the whole base64 image. 30s is not enough for it.
DOWNLINK_TIMEOUT_SECONDS = 120
VLLM_TIMEOUT_SECONDS = float(os.getenv("VLLM_TIMEOUT_SECONDS", "120"))

# How far ahead to plan. Six hours over the shipped catalog has always contained a window
# on this orbit; the tail of "soonest window" across a whole day is about an hour.
ACCESS_HORIZON_SECONDS = float(os.getenv("ACCESS_HORIZON_SECONDS", "21600"))

# The camera commands the slew only once the target is ALREADY in view, so the whole slew
# and the exposure have to fit inside the window. Windows at this elevation gate run about
# 225 s and a six-hour horizon offers ~30 of them, so declining the grazes costs seconds of
# waiting -- in a sample plan the soonest 90 s window was followed 15 s later by a 225 s
# one. Set to 0 to take the soonest window of any length.
MIN_WINDOW_SECONDS = float(os.getenv("MIN_WINDOW_SECONDS", "120"))

# Every capture deadline is `predicted seconds x WAIT_SLACK + WAIT_MARGIN_SECONDS`, and it
# is spent in WALL seconds against a prediction made in MISSION seconds. The two are not
# the same clock: the simulator can run mission time faster than real time, which only ever
# makes the window arrive early, but a slower-than-real-time clock would make a tight
# budget expire before a window that is still coming. The slack is what covers that, and
# the margin is what covers the slew, the exposure and the Sentinel-2 fetch after it.
WAIT_SLACK = float(os.getenv("WAIT_SLACK", "2.0"))
WAIT_MARGIN_SECONDS = float(os.getenv("WAIT_MARGIN_SECONDS", "900"))
# Downlink completion is paced by IDRS relay windows, not by the plan, so it gets its own
# budget rather than one derived from the access window.
DOWNLINK_DEADLINE_SECONDS = float(os.getenv("DOWNLINK_DEADLINE_SECONDS", "3600"))

# Phase 5 asks VictoriaMetrics for the pass at this resolution. satellite-manager pushes at
# about 1 Hz, so 5 s is several samples per point and still resolves a slew that settles in
# tens of seconds. The point cap is what keeps a 67-minute wait -- the worst first window
# observed over a simulated day -- from asking for a response with tens of thousands of
# points in it: past the cap the step widens instead, and the phase says that it did.
PASS_STEP_SECONDS = float(os.getenv("PASS_STEP_SECONDS", "5"))
PASS_MAX_POINTS = int(os.getenv("PASS_MAX_POINTS", "720"))
# How far past the capture to keep querying. The exposure, the counter that records it and
# the KV write behind it do not land on the same instant, and the relay adds its own lag.
PASS_QUERY_SLACK_SECONDS = float(os.getenv("PASS_QUERY_SLACK_SECONDS", "60"))
# ...and how long to WAIT for that window to actually exist. Asking for it the instant the
# frame lands returns a window whose tail has not been written yet -- which is exactly the
# tail the exposure is in. Measured on the cluster: querying 8 s after the capture returned
# 7 of the ~17 points asked for, ending before the imager's counter stepped.
PASS_RELAY_DEADLINE_SECONDS = float(os.getenv("PASS_RELAY_DEADLINE_SECONDS", "180"))

DOWNLINK_COMPLETED = "completed"
RANKED_TARGETS_LOGGED = 8

# The Measurements phase 5 reads, mapped to the names the pass record calls them by.
#
# Every one of these is a single-projection Measurement, so the canonical name IS the
# series name in VictoriaMetrics. A *structured* Measurement is not: the catalog projects
# `…aocs.wheel_momentum_nms` into `.wheel_0` … `.wheel_3` and stores no series under the
# bare name, so querying the bare name returns nothing at all -- silently, since an empty
# matrix is a valid answer. Check the catalog before adding a name here.
PASS_MEASUREMENTS = {
    # The capture itself, seen from the OBC rather than from camera-service.
    "obc.subsystem.telemetry.dphicam.pointing_error_deg": "pointing_error_deg",
    # Read, reported in `series`, and deliberately NOT summarised into a headline fact.
    # It is flat on this platform: 10.0 across all 213 samples of an 18-minute window
    # containing a confirmed exposure, and flat across the previous run's window too.
    # camera-service keeps its own, separate count, which does move. A headline
    # "exposures_during_pass: 0" next to a downlinked frame is worse than no field at all,
    # especially in a prompt handed to a model that cannot check it.
    "obc.subsystem.telemetry.dphicam.captured_images_count": "captured_images_count",
    # The slew the AOCS flew to make it possible.
    "obc.satellite.control.err_angle_deg": "attitude_error_deg",
    "obc.satellite.orientation.w_mag_deg_s": "body_rate_deg_s",
    "obc.satellite.attitude.cmd.euler.321.visible_bool": "target_visible",
    "obc.subsystem.telemetry.aocs.assembly_saturated": "wheels_saturated",
    # What the pass cost.
    "obc.satellite.eps.status.battery_percent": "battery_percent",
    "obc.satellite.eps.status.power_consumption_w": "power_consumption_w",
    # Where the spacecraft was, independently of where the camera says it aimed.
    "obc.satellite.ground.position.lat": "ground_lat",
    "obc.satellite.ground.position.lon": "ground_lon",
}

# `obc.subsystem.state.dphicam.state` is deliberately NOT in that list. It is in the
# catalog and its sibling `obc.subsystem.state.*.state` series do reach VictoriaMetrics,
# but this one carries no samples on the reference cluster -- none over six hours spanning
# a completed imaging Run, with no projection fault logged by telemetry-service, so the
# updates are not arriving rather than being rejected. A headline field that is always
# null teaches a reader nothing; put it back when the producer publishes it.

_token = {"value": None, "expires_at": 0.0}


class ConopsAborted(RuntimeError):
    """This Run cannot proceed, and says why rather than continuing to wait."""


# ---------------------------------------------------------------------------
# The tasking catalog
# ---------------------------------------------------------------------------

# Well-spread land targets, drawn from softsat's demo imaging catalog. The size and the
# spread are the point: the camera flies a ~97.5 deg sun-synchronous orbit, so with this
# many candidates something is always inside a six-hour horizon (median soonest window
# ~11 minutes, worst ~67 minutes across a simulated day), and the demo never has to be
# started at a particular moment. The remote entries are not decoration -- they cover the
# Pacific, where a continents-only catalog leaves gaps hours long. Anything added here
# should be over land with Sentinel-2 coverage, since that is what the camera images.
TARGET_CATALOG = {
    "London": (51.5074, -0.1276),
    "Paris": (48.8566, 2.3522),
    "Berlin": (52.5200, 13.4050),
    "Madrid": (40.4168, -3.7038),
    "Rome": (41.9028, 12.4964),
    "Venice": (45.4408, 12.3155),
    "Amsterdam": (52.3676, 4.9041),
    "Vienna": (48.2082, 16.3738),
    "Warsaw": (52.2297, 21.0122),
    "Stockholm": (59.3293, 18.0686),
    "Lisbon": (38.7223, -9.1393),
    "Athens": (37.9838, 23.7275),
    "Istanbul": (41.0082, 28.9784),
    "Moscow": (55.7558, 37.6173),
    "Reykjavik": (64.1466, -21.9426),
    "Casablanca": (33.5731, -7.5898),
    "Algiers": (36.7538, 3.0588),
    "Cairo": (30.0444, 31.2357),
    "Dakar": (14.7167, -17.4677),
    "Lagos": (6.5244, 3.3792),
    "Addis Ababa": (9.0300, 38.7400),
    "Nairobi": (-1.2921, 36.8219),
    "Kinshasa": (-4.4419, 15.2663),
    "Johannesburg": (-26.2041, 28.0473),
    "Cape Town": (-33.9249, 18.4241),
    "Riyadh": (24.7136, 46.6753),
    "Dubai": (25.2048, 55.2708),
    "Tehran": (35.6892, 51.3890),
    "Baghdad": (33.3152, 44.3661),
    "Tashkent": (41.2995, 69.2401),
    "Almaty": (43.2220, 76.8512),
    "Karachi": (24.8607, 67.0011),
    "Delhi": (28.7041, 77.1025),
    "Mumbai": (19.0760, 72.8777),
    "Dhaka": (23.8103, 90.4125),
    "Colombo": (6.9271, 79.8612),
    "Beijing": (39.9042, 116.4074),
    "Shanghai": (31.2304, 121.4737),
    "Tokyo": (35.6895, 139.6917),
    "Seoul": (37.5665, 126.9780),
    "Taipei": (25.0330, 121.5654),
    "Bangkok": (13.7563, 100.5018),
    "Singapore": (1.3521, 103.8198),
    "Jakarta": (-6.2088, 106.8456),
    "Manila": (14.5995, 120.9842),
    "Guam": (13.4443, 144.7937),
    "Port Moresby": (-9.4438, 147.1803),
    "Darwin": (-12.4634, 130.8456),
    "Perth": (-31.9505, 115.8605),
    "Sydney": (-33.8688, 151.2093),
    "Melbourne": (-37.8136, 144.9631),
    "Noumea": (-22.2758, 166.4580),
    "Suva": (-18.1248, 178.4501),
    "Auckland": (-36.8485, 174.7633),
    "Christchurch": (-43.5321, 172.6362),
    "Papeete": (-17.5516, -149.5585),
    "Honolulu": (21.3069, -157.8583),
    "Anchorage": (61.2181, -149.9003),
    "Nuuk": (64.1836, -51.7214),
    "Vancouver": (49.2827, -123.1216),
    "Los Angeles": (34.0522, -118.2437),
    "Chicago": (41.8781, -87.6298),
    "New York": (40.7128, -74.0060),
    "Toronto": (43.6532, -79.3832),
    "Mexico City": (19.4326, -99.1332),
    "Panama City": (8.9824, -79.5199),
    "Caracas": (10.4806, -66.9036),
    "Bogota": (4.7110, -74.0721),
    "Manaus": (-3.1190, -60.0217),
    "Recife": (-8.0476, -34.8770),
    "Lima": (-12.0464, -77.0428),
    "Santiago": (-33.4489, -70.6693),
    "Buenos Aires": (-34.6037, -58.3816),
    "Sao Paulo": (-23.5505, -46.6333),
    "Rio de Janeiro": (-22.9068, -43.1729),
    "Ushuaia": (-54.8019, -68.3030),
}


def requested_catalog() -> Any:
    """The catalog to plan over: the whole thing, or the one target the env pins.

    A pinned target still goes through `POST /access`. Bypassing the plan would also
    bypass every deadline derived from it, which is the failure this demo was rewritten
    to remove -- so a pin narrows the choice, it does not skip the phase.
    """
    latitude = os.getenv("TARGET_LAT")
    longitude = os.getenv("TARGET_LON")
    if bool(latitude) != bool(longitude):
        raise ConopsAborted("TARGET_LAT and TARGET_LON must be set together")
    if latitude and longitude:
        return {
            os.getenv("TARGET_NAME", "pinned-target"): (
                float(latitude),
                float(longitude),
            )
        }
    return TARGET_CATALOG


# ---------------------------------------------------------------------------
# The bounded waits
# ---------------------------------------------------------------------------


def plan_target(
    http: Any,
    camera_api: str,
    catalog: Any,
    horizon_s: float,
    **options: Any,
) -> Any:
    """Phase 0: ask the camera when these targets come into view, and take the soonest.

    The camera answers from the TLE and the elevation gate it images with, so the window
    this returns is the window the capture gate will act on. No orbital maths runs here,
    and no target is assumed to be about to pass.

    "Soonest" means soonest window long enough to slew into (see MIN_WINDOW_SECONDS), and
    falls back to the soonest of any length rather than refusing to task -- a pinned target
    gets whatever window it has.
    """
    min_window_s = options.get("min_window_s", MIN_WINDOW_SECONDS)
    log = options.get("log", print)
    try:
        response = http(
            "POST",
            f"{camera_api}/access",
            {
                "targets": [
                    {"name": name, "lat": latitude, "lon": longitude}
                    for name, (latitude, longitude) in catalog.items()
                ],
                "horizon_s": horizon_s,
            },
        )
    except HTTPError as error:
        raise ConopsAborted(
            f"the camera cannot plan a pass ({error.code}): {error_detail(error)}"
        ) from None
    candidates = sorted(
        (
            {
                "name": name,
                "lat": catalog[name][0],
                "lon": catalog[name][1],
                "starts_in_s": windows[0]["starts_in_s"],
                "duration_s": windows[0]["duration_s"],
                "start": windows[0]["start"],
            }
            for name, windows in filter(itemgetter(1), response["windows"].items())
        ),
        key=itemgetter("starts_in_s"),
    )
    log(
        f"[plan] camera mission clock {response['now']}, "
        f"elevation gate {response['min_elevation_deg']} deg, "
        f"horizon {clock(horizon_s)}, {len(catalog)} targets",
        flush=True,
    )
    if not candidates:
        raise ConopsAborted(
            f"no target in the {len(catalog)}-target catalog has an access window within "
            f"{clock(horizon_s)} of mission time {response['now']}. Widen the horizon with "
            f"ACCESS_HORIZON_SECONDS, or check the scenario TLE."
        )
    for rank, candidate in enumerate(candidates[:RANKED_TARGETS_LOGGED], start=1):
        log(
            f"[plan] {rank:>2}. {candidate['name']:<16} "
            f"+{clock(candidate['starts_in_s'])} ({candidate['duration_s']:.0f}s)",
            flush=True,
        )
    if len(candidates) > RANKED_TARGETS_LOGGED:
        log(
            f"[plan] ... and {len(candidates) - RANKED_TARGETS_LOGGED} further windows",
            flush=True,
        )
    usable = list(
        filter(lambda candidate: candidate["duration_s"] >= min_window_s, candidates)
    )
    if not usable:
        log(
            f"[plan] no window reaches {min_window_s:.0f}s; taking the soonest one anyway, "
            "the exposure may land at the edge of it",
            flush=True,
        )
        return candidates[0]
    skipped = candidates.index(usable[0])
    if skipped:
        log(f"[plan] skipped {skipped} window(s) under {min_window_s:.0f}s", flush=True)
    return usable[0]


def watch_slew(
    http: Any,
    camera_api: str,
    delivered: Any,
    **options: Any,
) -> Any:
    """Phase 2: hold until the planned window opens, reporting where the camera is pointing.

    Bounded by the plan and by nothing else, because this phase decides nothing. The camera
    commands the AOCS into GROUND_TRACKING itself, and only once the target is actually in
    view -- so the pointing error collapses at the very end of this phase and through phase
    3, which reports the same line. It returns early on a delivered capture, so a frame that
    arrives ahead of the prediction is never sat on.

    The countdown is read off the camera's own mission clock, not off a wall-clock timer.
    Returns an early callback payload so phase 3 cannot wait for a capture it already consumed.
    `opens_in_s` is a MISSION duration: the simulator runs its clock at an operator-chosen
    multiple of real time, so counting it down in wall seconds shows a number that is wrong
    by exactly that multiple -- at 2x it reads half an hour remaining as the shutter fires.
    The wall-clock bound below stays as the backstop for a camera whose status has stopped
    answering, and it is deliberately the SLOW reading: mission time never runs slower than
    the plan predicted here, so this cannot cut a pass short.
    """
    opens_in_s = options["opens_in_s"]
    opens_at = options.get("opens_at")
    poll_seconds = options.get("poll_seconds", POLL_SECONDS)
    sleep = options.get("sleep", time.sleep)
    log = options.get("log", print)
    monotonic = options.get("monotonic", time.monotonic)
    started = monotonic()
    while monotonic() - started < opens_in_s:
        capture = delivered()
        if capture is not None:
            return capture
        status = camera_status(http, camera_api, log=log)
        if status is not None:
            remaining = _mission_remaining(status, opens_at)
            if remaining is None:
                remaining = opens_in_s - (monotonic() - started)
            elif remaining <= 0:
                log(f"[slew] window OPEN | {describe_pointing(status)}", flush=True)
                sleep(poll_seconds)
                continue
            log(
                f"[slew] window opens in {clock(remaining)} | {describe_pointing(status)}",
                flush=True,
            )
        sleep(poll_seconds)
    return None


def _mission_remaining(status: Any, opens_at: Any) -> Any:
    """Mission seconds until `opens_at`, or None when the camera did not report a clock.

    `observed_at` is the instant the camera last held usable OBC state for -- the same
    clock POST /access planned against -- so the difference is in the units the plan is in.
    """
    if not opens_at:
        return None
    observed_at = status.get("observed_at")
    if not observed_at:
        return None
    try:
        now = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
        opens = datetime.fromisoformat(opens_at.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return (opens - now).total_seconds()


def wait_for_capture(
    http: Any,
    camera_api: str,
    delivered: Any,
    **options: Any,
) -> Any:
    """Phase 3: block until the callback component has delivered a capture, then return it.

    `delivered` is consulted FIRST and independently of the camera read, so a camera
    hiccup cannot strand an image that has already arrived at the callback. The camera
    read is progress reporting only: it decides nothing, and a failing one is logged and
    retried. Note this reads camera-service's own `GET /status`, not the deprecated
    telemetry snapshot.

    `deadline_seconds` comes from the planned window plus slack. This component holds a
    GPU, so a capture that is never coming has to end the Run rather than wait on it.
    """
    deadline_seconds = options["deadline_seconds"]
    poll_seconds = options.get("poll_seconds", POLL_SECONDS)
    sleep = options.get("sleep", time.sleep)
    log = options.get("log", print)
    monotonic = options.get("monotonic", time.monotonic)
    started = monotonic()
    last_seen = "nothing yet"
    while True:
        capture = delivered()
        if capture is not None:
            return capture
        status = camera_status(http, camera_api, log=log)
        if status is not None:
            last_seen = (
                f"state={status.get('state')} "
                f"captured_images_count={status.get('captured_images_count')}"
            )
            log(f"[capture] {last_seen} | {describe_pointing(status)}", flush=True)
        waited = monotonic() - started
        if waited >= deadline_seconds:
            raise ConopsAborted(
                f"no capture reached the callback after {clock(waited)} of waiting "
                f"(budget {clock(deadline_seconds)}); the camera last reported {last_seen}"
            )
        sleep(poll_seconds)


def wait_for_downlink_completion(
    http: Any,
    downlink_api: str,
    accepted: Any,
    **options: Any,
) -> Any:
    """Phase 7: block until the accepted downlink session reports `completed`.

    `POST /downlink_message` answers 202 with the `downlink_id` of one session, and only
    `GET /session/{downlink_id}/status` reports that session's status. The service-wide
    `GET /status` returns sessions, AOCS pointing, and IDRS state -- it has no top-level
    `status` field at all, so waiting for one there never terminates.
    """
    deadline_seconds = options.get("deadline_seconds", DOWNLINK_DEADLINE_SECONDS)
    poll_seconds = options.get("poll_seconds", POLL_SECONDS)
    sleep = options.get("sleep", time.sleep)
    monotonic = options.get("monotonic", time.monotonic)
    log = options.get("log", print)
    session_url = f"{downlink_api}/session/{accepted['downlink_id']}/status"
    started = monotonic()
    status: Any = "unavailable"
    while True:
        try:
            session = http("GET", session_url)
            status = session.get("status")
            if status == DOWNLINK_COMPLETED:
                return session
        except OSError as error:
            log(f"[downlink] session status unavailable: {error}", flush=True)
        waited = monotonic() - started
        if waited >= deadline_seconds:
            raise ConopsAborted(
                f"downlink session {accepted['downlink_id']} was still {status!r} after "
                f"{clock(waited)} (budget {clock(deadline_seconds)}); IDRS relay windows "
                f"pace this, so raise DOWNLINK_DEADLINE_SECONDS if the pass is simply long"
            )
        sleep(poll_seconds)


def error_detail(error: Any) -> Any:
    """The `detail` an HTTPError carries, or its reason when there is no JSON body."""
    try:
        return json.loads(error.read())["detail"]
    except (ValueError, KeyError, OSError, AttributeError):
        return getattr(error, "reason", "") or ""


def camera_status(http: Any, camera_api: str, *, log: Any = print) -> Any:
    """The camera's own status, or None when the read failed. Never a decision."""
    try:
        return http("GET", f"{camera_api}/status")
    except OSError as error:
        log(f"[camera] status unavailable: {error}", flush=True)
        return None


def describe_pointing(status: Any) -> str:
    """The slew, as one line: where the pointing error is against what opens the shutter."""
    task = status.get("current_image_task") or {}
    permitted = task.get("max_permitted_pointing_error_deg")
    error = status.get("pointing_error_deg")
    if error is None:
        return f"pointing error unknown, target {task.get('name', 'none')}"
    permitted_text = "n/a" if permitted is None else f"{permitted:.2f}"
    return f"pointing error {error:8.3f} deg -> {permitted_text} deg permitted"


def clock(seconds: float) -> str:
    """Seconds as `07m18s` / `2h04m18s`, for lines a human reads while waiting."""
    seconds = round(seconds)
    sign = "-" if seconds < 0 else ""
    hours, remainder = divmod(abs(seconds), 3600)
    minutes, whole_seconds = divmod(remainder, 60)
    if hours:
        return f"{sign}{hours}h{minutes:02d}m{whole_seconds:02d}s"
    return f"{sign}{minutes:02d}m{whole_seconds:02d}s"


def access_token() -> Any:
    """A client_credentials token for the Default Workload Machine Account, cached."""
    value, expires_at = _token["value"], _token["expires_at"]
    if value and expires_at is not None and time.monotonic() < expires_at:
        return value
    request = Request(
        os.environ["OMNISAT_TOKEN_URL"],
        data=urlencode(
            {
                "grant_type": "client_credentials",
                "client_id": os.environ["OMNISAT_CLIENT_ID"],
                "client_secret": os.environ["OMNISAT_CLIENT_SECRET"],
            }
        ).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        body = json.load(response)
    _token["value"] = body["access_token"]
    _token["expires_at"] = time.monotonic() + float(body.get("expires_in", 300)) - 30
    return _token["value"]


def http_json(
    method: str, url: str, body: Any = None, timeout: float = REQUEST_TIMEOUT_SECONDS
) -> Any:
    """One authenticated JSON request. This is the callable every phase is given."""
    request = Request(
        url,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {access_token()}",
        },
        method=method,
    )
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


# ---------------------------------------------------------------------------
# The in-process callback receiver
# ---------------------------------------------------------------------------


def write_json(path: Path, payload: Any) -> None:
    """Publish a durable artifact, visible only once it is complete."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.partial")
    partial.write_text(json.dumps(payload))
    partial.replace(path)


class WebhookHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        if self.path != "/webhook/image":
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > MAX_CALLBACK_BYTES:
            self.send_response(413)
            self.end_headers()
            return
        try:
            payload = json.loads(self.rfile.read(length))
        except ValueError:
            self.send_response(400)
            self.end_headers()
            return
        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("image_name"), str)
            or not isinstance(payload.get("image_content_base64"), str)
        ):
            self.send_response(400)
            self.end_headers()
            return
        try:
            self.server.callback_receiver.enqueue_capture(payload)
        except Full:
            self.send_response(409)
            self.end_headers()
            return
        print(f"received {self.path} ({length} bytes)", flush=True)
        body = b'{"status":"ok"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        pass


class CallbackServer:
    """Serve the camera and downlink callbacks inside the active Job."""

    def __init__(
        self,
        host: str = "",
        port: int = CALLBACK_PORT,
        expected_image_name: str | None = None,
    ) -> None:
        self._captures: Queue[Any] = Queue(maxsize=1)
        self._expected_image_name = expected_image_name
        self._server = ThreadingHTTPServer((host, port), WebhookHandler)
        self._server.callback_receiver = self
        self._thread: Thread | None = None

    @property
    def url(self) -> str:
        host, port = self._server.server_address
        return f"http://{host or '127.0.0.1'}:{port}"

    def start(self) -> None:
        self._thread = Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        print(f"callback listening on {self.url}", flush=True)

    def poll(self) -> Any:
        try:
            return self._captures.get_nowait()
        except Empty:
            return None

    def enqueue_capture(self, payload: Any) -> None:
        if (
            self._expected_image_name is not None
            and payload.get("image_name") != self._expected_image_name
        ):
            print(
                f"[capture] rejecting a capture named {payload.get('image_name')!r}",
                flush=True,
            )
            return
        self._captures.put_nowait(payload)

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)


# ---------------------------------------------------------------------------
# Role: conops-driver (mode: job, gpuRequest: 1)
# ---------------------------------------------------------------------------


def save_capture(capture: Any, directory: Path, image_name: str) -> Path:
    content = capture.get("image_content_base64")
    if not content:
        raise ConopsAborted("capture payload has no image_content_base64")
    content_type = (capture.get("image_content_type") or "").lower()
    suffix = ".jpg" if "jpeg" in content_type or "jpg" in content_type else ".bin"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{image_name}{suffix}"
    path.write_bytes(base64.b64decode(content))
    return path


def segment(image_path: Path, output_path: Path) -> Any:
    """Phase 4: run MobileSAM over the capture, and report what it found.

    Returns `(path, facts)`; the facts are what phase 6 reasons over, since the analysis
    model reads text. torch and ultralytics are imported HERE, not at module scope, so the
    module stays importable wherever the GPU stack is not installed, and the unit tests
    import the module directly. Any heavy import added later belongs here too.
    """
    torch = import_module("torch")
    SAM = import_module("ultralytics").SAM

    if not SAM_WEIGHTS.is_file():
        raise ConopsAborted(f"SAM weights not found: {SAM_WEIGHTS}")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"segmenting {image_path} on {device}", flush=True)
    predictions = SAM(str(SAM_WEIGHTS)).predict(
        str(image_path), imgsz=640, device=device, verbose=True
    )
    if not predictions:
        size = image_path.stat().st_size if image_path.is_file() else 0
        raise ConopsAborted(
            f"the capture at {image_path} ({size} bytes) is not an image the segmenter "
            "could read. A camera-service running with copernicus.offlineStub=true "
            "serves a placeholder rather than a real frame; phases 4-7 need a live "
            "Copernicus fetch."
        )
    results = predictions[0]
    if results.masks is None:
        size = image_path.stat().st_size if image_path.is_file() else 0
        raise ConopsAborted(
            f"MobileSAM found no masks in {image_path} ({size} bytes); verify that "
            "camera-service returned a live Copernicus frame"
        )
    masks = results.masks.data  # (N, H, W)
    height, width = masks.shape[1], masks.shape[2]
    area = masks.sum(dim=(1, 2))
    # Drop the frame-sized masks and the specks; what is left is the scene content.
    keep = (area < 0.75 * height * width) & (area > 0.005 * height * width)
    results.masks.data = masks[keep]
    if results.boxes is not None:
        results.boxes = results.boxes[keep]
    kept_area = area[keep]
    facts = {
        "mask_count": int(kept_area.numel()),
        "largest_mask_coverage": (
            round(float(kept_area.max()) / (height * width), 4)
            if kept_area.numel()
            else 0.0
        ),
        "width": int(width),
        "height": int(height),
    }
    results.save(filename=str(output_path), boxes=True)
    return output_path, facts


def achieved_pointing(
    http: Any, camera_api: str, image_name: str, *, log: Any = print
) -> Any:
    """What the camera actually achieved on this capture, as far as it can be read.

    The capture payload is the imaging provider's and carries no pointing data; the
    camera's own `captured_images` entry does. A read that fails costs the report a line,
    never the Run -- the frame is already in hand by the time this is asked.
    """
    status = camera_status(http, camera_api, log=log)
    for image in reversed((status or {}).get("captured_images") or []):
        if image.get("name") == image_name:
            return {
                "achieved_pointing_error_deg": image.get("pointing_error_deg"),
                "image_centre_lat": image.get("image_lat"),
                "image_centre_lon": image.get("image_lon"),
            }
    return {}


def pass_telemetry(
    http: Any,
    telemetry_api: str,
    **options: Any,
) -> Any:
    """Phase 5: range-query the Measurements of PASS_MEASUREMENTS across the pass.

    `start` and `end` are UNIX WALL-CLOCK seconds, and getting that wrong is the trap this
    phase exists to demonstrate. Everything else in this driver reasons in MISSION seconds
    -- the camera's clock, which the simulator runs at an operator-chosen multiple of real
    time and which can sit months from wall clock. VictoriaMetrics is not on that axis: the
    relay stamps every sample with the instant the update was stored in JetStream, because
    an accelerated mission timeline does not fit inside a timeline advancing at 1x. Hand
    this a mission timestamp and the answer is an empty matrix -- a valid, silent, wholly
    wrong answer. Mission time is carried alongside as `<name>.observed_at_epsec`, a
    companion series to plot against, never a time axis to query on.

    One request for ALL of them, not one each: they share a selector, so this phase stays
    a single round trip whatever PASS_MEASUREMENTS grows to.

    It does WAIT for that request to be answerable. The relay is asynchronous -- KV bucket
    to JetStream to here to Alloy to VictoriaMetrics -- so the window ending after the
    capture does not exist yet at the moment the frame lands. Asking anyway returns a
    truncated pass that looks complete: measured on the cluster, a query 8 s after the
    capture returned 7 of ~17 points and stopped before the imager's counter stepped, so
    the exposure this phase exists to corroborate read as `0`. The loop below re-asks until
    the newest sample reaches the end of the window, and says how short it is while it
    waits.

    Returns the query and its raw matrix, or None when telemetry could not be read. A
    Tenant without `telemetry.read` gets 403 here, and an unconfigured or unavailable
    VictoriaMetrics gets 503; both are reported and neither is fatal. This phase describes
    a capture that is already on disk.
    """
    start, end = options["start"], options["end"]
    step_seconds = options.get("step_seconds", PASS_STEP_SECONDS)
    max_points = options.get("max_points", PASS_MAX_POINTS)
    deadline_seconds = options.get("deadline_seconds", PASS_RELAY_DEADLINE_SECONDS)
    poll_seconds = options.get("poll_seconds", POLL_SECONDS)
    sleep = options.get("sleep", time.sleep)
    monotonic = options.get("monotonic", time.monotonic)
    log = options.get("log", print)
    span = max(0.0, end - start)
    selector = "|".join(name.replace(".", "\\\\.") for name in PASS_MEASUREMENTS)
    step = max(step_seconds, span / max_points if max_points > 0 else step_seconds)
    if step > step_seconds:
        log(
            f"[pass] {clock(span)} of pass at {step_seconds:.0f}s would exceed "
            f"{max_points} points; querying at {step:.0f}s instead",
            flush=True,
        )
    query = {
        "query": f'telemetry_value{{name=~"{selector}"}}',
        "start": f"{start:.3f}",
        "end": f"{end:.3f}",
        "step": f"{step:.0f}s",
    }
    started = monotonic()
    while True:
        result = _read_pass(http, telemetry_api, query, log)
        if result is None:
            return None
        newest = _newest_sample(result)
        if _covers_window(newest, end, step):
            return query | {"result": result}
        waited = monotonic() - started
        if waited >= deadline_seconds:
            break
        if newest is None:
            log(
                f"[pass] nothing forwarded yet for this window, {clock(waited)} waited",
                flush=True,
            )
        else:
            log(
                f"[pass] relay is {end - newest:.0f}s short of the window, {clock(waited)} waited",
                flush=True,
            )
        sleep(poll_seconds)
    if not result:
        log(
            f"[pass] telemetry-service answered with no series for {clock(span)} of pass. "
            "Either the Domain Telemetry relay is not forwarding into VictoriaMetrics, or "
            "the window was queried on the wrong clock.",
            flush=True,
        )
        return None
    # Short, but not empty. Reporting it is better than discarding it, and the record says
    # where it stops -- `series[...]["last"]` against the window's own end.
    log(
        f"[pass] the relay never covered the window ({end - newest:.0f}s short after "
        f"{clock(monotonic() - started)}); reporting the pass as far as it goes",
        flush=True,
    )
    return query | {"result": result}


def _covers_window(newest: Any, end: float, step: float) -> bool:
    return newest is not None and newest >= end - step


def _read_pass(http: Any, telemetry_api: str, query: dict[str, str], log: Any) -> Any:
    try:
        return http(
            "GET", f"{telemetry_api}/telemetry/metrics/range?{urlencode(query)}"
        )["data"]["result"]
    except HTTPError as error:
        detail = error_detail(error)
        if error.code == 403:
            detail = f"{detail} -- grant the Tenant `telemetry.read` to read the pass"
        log(
            f"[pass] telemetry-service refused the query ({error.code}): {detail}",
            flush=True,
        )
    except (OSError, ValueError, KeyError, TypeError) as error:
        log(f"[pass] telemetry unavailable ({error!r})", flush=True)
    return None


def _newest_sample(result: Any) -> Any:
    """The latest sample timestamp anywhere in the matrix, or None when it holds nothing."""
    newest = None
    for entry in result:
        for sample in entry.get("values") or []:
            try:
                timestamp = float(sample[0])
            except (TypeError, ValueError, IndexError):
                continue
            if newest is None or timestamp > newest:
                newest = timestamp
    return newest


def _series_stats(points: Any, at: float) -> Any:
    """first/last/min/max/at_capture over one series, or None when it carries nothing.

    `at_capture` is the sample NEAREST the capture, not the last one: the window runs on
    past the exposure by PASS_QUERY_SLACK_SECONDS, and the sub-satellite point moves some
    hundreds of kilometres in that time.
    """
    readings = []
    for sample in points:
        try:
            readings.append((float(sample[0]), float(sample[1])))
        except (TypeError, ValueError, IndexError):
            # VictoriaMetrics renders a non-finite value as the string "NaN"; float()
            # accepts it, so drop what does not compare rather than what does not parse.
            continue
    readings = [(timestamp, value) for timestamp, value in readings if not isnan(value)]
    if not readings:
        return None
    values = [value for _, value in readings]
    nearest = min(readings, key=lambda reading: abs(reading[0] - at))
    return {
        "first": round(values[0], 4),
        "last": round(values[-1], 4),
        "min": round(min(values), 4),
        "max": round(max(values), 4),
        "at_capture": round(nearest[1], 4),
        "samples": len(values),
    }


def summarise_pass(queried: Any, *, at: float) -> Any:
    """The pass record: one compact headline for the model, full statistics for the ground.

    Split deliberately. The default analysis model holds 2048 tokens of context and phase 6
    already spends some of it on the plan and the segmentation, so it is handed `headline`
    only -- eleven scalars. `series` is the same pass at full width and goes to the
    downlink, where the context budget is the link, not the model.

    Pure: everything it needs is in `queried`. The interesting facts are the ones the rest
    of the Run cannot assert on its own -- that the imager's own counter stepped, what the
    AOCS actually settled to, and what the frame cost the battery.
    """
    series = {}
    for entry in queried["result"]:
        name = (entry.get("metric") or {}).get("name")
        key = PASS_MEASUREMENTS.get(name) if isinstance(name, str) else None
        if key is None:
            continue
        stats = _series_stats(entry.get("values") or [], at)
        if stats is not None:
            series[key] = stats

    def stat(key: str, field: str) -> Any:
        return (series.get(key) or {}).get(field)

    headline = {
        # camera-service reports the pointing error it saw; this is the same slew read off
        # the spacecraft, and the two agreeing is the point of reading it twice. Measured
        # together on the cluster: 1.187 deg here against the camera's own 1.128 deg.
        #
        # There is deliberately no "settled" minimum. The window opens before the slew
        # does, and an untracked camera reports a pointing error of 0 -- so the minimum
        # over the pass is the idle reading, which reads as flawless aim. `describe_pointing`
        # says the same thing about the live value one screen up.
        "pointing_error_at_capture_deg": stat("pointing_error_deg", "at_capture"),
        "peak_pointing_error_deg": stat("pointing_error_deg", "max"),
        "peak_attitude_error_deg": stat("attitude_error_deg", "max"),
        "peak_body_rate_deg_s": stat("body_rate_deg_s", "max"),
        "target_visible_during_pass": _flagged(series, "target_visible"),
        "wheels_saturated_during_pass": _flagged(series, "wheels_saturated"),
        "battery_percent_at_capture": stat("battery_percent", "at_capture"),
        "battery_delta_percent": _delta(series.get("battery_percent")),
        "peak_power_consumption_w": stat("power_consumption_w", "max"),
        "sub_satellite_point_at_capture": [
            stat("ground_lat", "at_capture"),
            stat("ground_lon", "at_capture"),
        ],
    }
    return {
        "window": {
            "start_wall_epoch": float(queried["start"]),
            "end_wall_epoch": float(queried["end"]),
            "capture_wall_epoch": round(at, 3),
            "step": queried["step"],
            # Repeated so the record on the ground can be re-run against the same window.
            "promql": queried["query"],
        },
        "headline": headline,
        "series": series,
    }


def _flagged(series: Any, key: str) -> Any:
    """Whether a boolean Measurement was ever true across the pass (1/0 in the relay)."""
    stats = series.get(key)
    return None if stats is None else stats["max"] >= 1


def _delta(stats: Any) -> Any:
    """Change across the pass: how far a counter advanced, or how far a level moved."""
    return None if stats is None else round(stats["last"] - stats["first"], 4)


def analyse(
    http: Any,
    facts: Any,
    *,
    url: str = VLLM_URL,
    model: str = VLLM_MODEL,
    log: Any = print,
) -> str:
    """Phase 6: a short observation report over the facts phases 0-5 established.

    The default model is text-only and capped at 2048 tokens of context, so it is sent the
    structured facts and NOT the image -- the numbers below are the whole prompt. URL and
    model are env-overridable, but adapting this request to a vision model requires adding
    the model's image-content payload shape.

    Analysis is commentary on a capture that already exists, so a vLLM that is unreachable,
    unauthorised or slow must not cost the Run its downlink: the failure is logged and a
    placeholder carrying the same facts goes to phase 7 instead.
    """
    prompt = (
        "You are a satellite tasking analyst. Write a short observation report (at most "
        "six lines) and end with one line beginning 'RECOMMENDATION:' saying whether to "
        "downlink this frame. Facts:\n" + json.dumps(facts, indent=2)
    )
    try:
        body = http(
            "POST",
            url,
            {
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": 300,
                "temperature": 0.2,
            },
            VLLM_TIMEOUT_SECONDS,
        )
        report: str = body["choices"][0]["message"]["content"].strip()
        if not report:
            raise ValueError("empty completion")
    except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
        log(
            f"[analyse] {model} unavailable ({error!r}); carrying a placeholder report",
            flush=True,
        )
        return (
            f"OBSERVATION REPORT (unanalysed)\nThe analysis model {model} could not be "
            f"reached: {error!r}\n{json.dumps(facts, indent=2)}\n"
            "RECOMMENDATION: downlink, and analyse on the ground.\n"
        )
    return report


def downlink(
    http: Any,
    downlink_api: str,
    *args: Any,
    **options: Any,
) -> Any:
    """Hand one artefact to downlink-service and return its accepted session."""
    name, content, webhook_url = args
    log = options.get("log", print)
    accepted = http(
        "POST",
        f"{downlink_api}/downlink_message",
        {
            "name": name,
            "content": base64.b64encode(content).decode("ascii"),
            # Required by the API. The off-cluster OBC cannot resolve this Job's tenant-local
            # Service, so the workload supplies a public or platform-provided sink instead.
            "webhook_url": webhook_url,
        },
        DOWNLINK_TIMEOUT_SECONDS,
    )
    log(f"[downlink] accepted {name}: {accepted}", flush=True)
    return accepted


def phase(number: int, name: str, detail: str = "") -> None:
    print(f"phase={name} ({number}/7) {detail}".rstrip(), flush=True)


def _delivered(
    image_name: str,
    ignored: set[Any],
    receiver: CallbackServer,
    *,
    log: Any = print,
) -> Any:
    while (capture := receiver.poll()) is not None:
        delivered_name = capture.get("image_name")
        if delivered_name == image_name:
            return capture
        if delivered_name not in ignored:
            ignored.add(delivered_name)
            log(f"[capture] ignoring a capture named {delivered_name!r}", flush=True)
    return None


def _downlink_artifacts(
    queried: Any,
    image_name: str,
    paths: tuple[Path, Path, Path],
    callback_url: str,
) -> None:
    segmented_path, report_path, pass_path = paths
    artefacts = [
        (f"{image_name}-segmented", segmented_path.read_bytes()),
        (f"{image_name}-report", report_path.read_bytes()),
        *(
            [(f"{image_name}-pass", pass_path.read_bytes())]
            if queried is not None
            else []
        ),
    ]
    phase(7, "downlink", ", ".join(name for name, _ in artefacts))
    if queried is None:
        print(
            "[downlink] no pass record to send; telemetry was unavailable", flush=True
        )
    sessions = [
        downlink(http_json, DOWNLINK_API, name, content, callback_url)
        for name, content in artefacts
    ]
    for accepted in sessions:
        session = wait_for_downlink_completion(http_json, DOWNLINK_API, accepted)
        print(f"[downlink] completed: {session}", flush=True)


def _characterise(
    image_name: str, facts: dict[str, Any], tasked_wall: float, captured_wall: float
) -> tuple[Any, Path]:
    phase(5, "characterise", "what the spacecraft was doing across this pass")
    queried = pass_telemetry(
        http_json,
        TELEMETRY_API,
        start=tasked_wall,
        end=captured_wall + PASS_QUERY_SLACK_SECONDS,
    )
    pass_path = RUN_DIRECTORY / f"{image_name}-pass.json"
    if queried is None:
        pass_record = {
            "pass_telemetry": "unavailable, see the driver log for the reason"
        }
        facts["spacecraft_pass"] = pass_record["pass_telemetry"]
    else:
        pass_record = summarise_pass(queried, at=captured_wall)
        facts["spacecraft_pass"] = pass_record["headline"]
        print(f"[pass] {json.dumps(pass_record['headline'])}", flush=True)
    write_json(pass_path, pass_record)
    return queried, pass_path


def capture_name() -> str:
    """Give each Job a distinct callback identity, including across sequential reruns."""
    prefix = os.getenv("IMAGE_NAME", "conops_capture")
    pod_name = os.getenv("HOSTNAME", "local")
    return f"{prefix}-{pod_name}"


def _run_driver(receiver: CallbackServer) -> None:
    image_name = capture_name()
    capture_callback_url = os.environ["CAPTURE_CALLBACK_URL"]
    downlink_callback_url = os.environ["DOWNLINK_CALLBACK_URL"]

    RUN_DIRECTORY.mkdir(parents=True, exist_ok=True)

    print(f"gateway {GATEWAY}", flush=True)

    ignored: set[Any] = set()
    delivered = partial(_delivered, image_name, ignored, receiver)

    catalog = requested_catalog()
    phase(0, "plan", f"asking the camera when {len(catalog)} targets come into view")
    plan = plan_target(http_json, CAMERA_API, catalog, ACCESS_HORIZON_SECONDS)
    print(
        f"[plan] selected {plan['name']} ({plan['lat']}, {plan['lon']}): window opens in "
        f"{clock(plan['starts_in_s'])} at {plan['start']} and lasts {plan['duration_s']:.0f}s",
        flush=True,
    )

    phase(1, "task", f"one capture_image at {plan['name']}")
    # The camera powers up OFF; idle is what makes it accept imaging work.
    http_json("POST", f"{CAMERA_API}/command", {"command": "idle"})
    http_json(
        "POST",
        f"{CAMERA_API}/command",
        {
            "command": "capture_image",
            "image_name": image_name,
            "target_lon": plan["lon"],
            "target_lat": plan["lat"],
            "callback_url": capture_callback_url,
        },
    )
    tasked_at = time.monotonic()
    # The pass record is queried on WALL clock, so the window has to be stamped on it here
    # -- `tasked_at` is monotonic and everything the camera reports is mission time, and
    # neither can address a sample in VictoriaMetrics. See `pass_telemetry`.
    tasked_wall = time.time()
    print(
        "[task] the camera will slew and expose on its own when the window opens",
        flush=True,
    )

    phase(2, "slew", f"holding until the {plan['name']} window opens")
    capture = watch_slew(
        http_json,
        CAMERA_API,
        delivered,
        opens_in_s=plan["starts_in_s"],
        opens_at=plan["start"],
    )

    phase(3, "capture", "waiting for the frame to reach the callback component")
    if capture is None:
        budget = (
            plan["starts_in_s"] * WAIT_SLACK + plan["duration_s"] + WAIT_MARGIN_SECONDS
        )
        capture = wait_for_capture(
            http_json,
            CAMERA_API,
            delivered,
            deadline_seconds=max(0.0, budget - (time.monotonic() - tasked_at)),
        )
    captured_wall = time.time()
    image_path = save_capture(capture, RUN_DIRECTORY, image_name)
    print(
        f"[capture] saved {image_path} ({capture.get('image_size_bytes')} bytes)",
        flush=True,
    )

    phase(4, "segment", "MobileSAM over the capture")
    segmented_path, facts = segment(
        image_path, RUN_DIRECTORY / f"{image_name}-segmented.jpg"
    )
    facts = {
        "target": plan["name"],
        "target_lat": plan["lat"],
        "target_lon": plan["lon"],
        "acquisition_time": capture.get("request_timestamp"),
        **achieved_pointing(http_json, CAMERA_API, image_name),
        **facts,
    }
    print(f"[segment] saved {segmented_path}: {json.dumps(facts)}", flush=True)

    queried, pass_path = _characterise(image_name, facts, tasked_wall, captured_wall)

    phase(6, "analyse", f"{VLLM_MODEL} over the facts, not the pixels")
    report = analyse(http_json, facts)
    report_path = RUN_DIRECTORY / f"{image_name}-report.txt"
    report_path.write_text(report + "\n")
    print(f"[analyse] {report}", flush=True)

    _downlink_artifacts(
        queried,
        image_name,
        (segmented_path, report_path, pass_path),
        downlink_callback_url,
    )
    print(
        f"phase=done {plan['name']} imaged, segmented, characterised, analysed and downlinked",
        flush=True,
    )


def run_driver() -> None:
    receiver = CallbackServer(expected_image_name=capture_name())
    receiver.start()
    try:
        _run_driver(receiver)
    finally:
        receiver.stop()


def main(argv: list[str]) -> None:
    if len(argv) != 1:
        raise SystemExit("usage: conops_imaging.py")
    try:
        run_driver()
    except ConopsAborted as aborted:
        # A demo that fails should say what it was waiting for on its last line, not print
        # a traceback whose most useful frame is a sleep.
        raise SystemExit(f"conops imaging aborted: {aborted}") from None


if __name__ == "__main__":
    main(sys.argv)
