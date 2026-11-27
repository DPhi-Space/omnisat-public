"""Select a visible target, request a capture, and fetch its verified Product."""

import hashlib
import json
import mimetypes
import os
import signal
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

GATEWAY = "https://api.dphi.space"

CAMERA_API = os.getenv("CAMERA_API_URL", f"{GATEWAY}/camera/api/v1")

# orbit-service predicts passes over ground points from the mission clock; a Tenant needs
# `orbit.passes.read`. Phase 0 asks it only which target to ASK camera-service for first --
# camera-service picks the pass itself either way, and refuses what it cannot image.
ORBIT_API = os.getenv("ORBIT_API_URL", f"{GATEWAY}/orbit/api/v1")

RUN_DIRECTORY = Path(os.getenv("CONOPS_RUN_DIRECTORY", "/data/results/imaging"))

POLL_SECONDS = float(os.getenv("POLL_SECONDS", "5"))
REQUEST_TIMEOUT_SECONDS = 30

# How far ahead, in mission seconds, a capture may be scheduled. camera-service never
# searches more than two hours ahead, so a larger value only lengthens the deadline.
ACCESS_HORIZON_SECONDS = float(os.getenv("ACCESS_HORIZON_SECONDS", "7200"))

# The capture's `duration_s`: how long the camera images (line time). The reserved pointing
# window is longer: camera-service adds ~2 s pointing/command margin (plus any band stagger).
# High-resolution caps at 5 s; MultiScape200 passes at the 30 deg off-nadir limit last about
# 90 s at most, so a value near that is refused as `unsatisfiable_geometry` for every target.
MIN_WINDOW_SECONDS = float(os.getenv("MIN_WINDOW_SECONDS", "2"))

# satellite-manager commits an admitted capture to its window within seconds; this only
# bounds a scheduler that never answers.
COMMIT_DEADLINE_SECONDS = 300.0

# The delivery deadline is `mission seconds until the committed window ends x WAIT_SLACK +
# WAIT_MARGIN_SECONDS`, and it is spent in WALL seconds. The two are not the same clock: the
# simulator can run mission time faster than real time, which only ever makes the window
# arrive early, but a slower-than-real-time clock would make a tight budget expire before a
# window that is still coming. The slack is what covers that, and the margin is what covers
# the readout and product processing after it.
WAIT_SLACK = float(os.getenv("WAIT_SLACK", "2.0"))
WAIT_MARGIN_SECONDS = float(os.getenv("WAIT_MARGIN_SECONDS", "900"))

RANKED_TARGETS_LOGGED = 8

# A capture's status only moves forward through these; the rest are terminal failures.
CAPTURE_PROGRESS = ("queued", "committed", "executing", "processing", "delivered")
CAPTURE_FAILED = ("failed", "expired", "cancelled", "rejected")
# The 422 reasons that mean "not this target, not within the horizon". Every other refusal
# (admission closed, stale observation, ...) would refuse the next target too.
NO_PASS_REASONS = ("no_qualifying_pass", "unsatisfiable_geometry")

# camera-service's 30 deg off-nadir imaging limit, expressed as the elevation orbit-service
# searches by at the ~540 km orbit. Measured: camera-service's committed windows started
# within 1 s of orbit-service's >=57 deg edge.
MIN_ELEVATION_DEG = 57
# The most targets one orbit-service pass search accepts.
ORBIT_TARGETS_PER_REQUEST = 100

_token = {"value": None, "expires_at": 0.0}


class ConopsAborted(RuntimeError):
    """This Run cannot proceed, and says why rather than continuing to wait."""


class CaptureRejected(ConopsAborted):
    """satellite-manager could not schedule the capture; another target may still fit."""


# ---------------------------------------------------------------------------
# The tasking catalog
# ---------------------------------------------------------------------------

# Well-spread land targets, drawn from Softsat's demo imaging catalog. The size and the
# spread are the point: with this many candidates some target is almost always inside the
# two-hour horizon, and the demo never has to be started at a particular moment. The remote
# entries are not decoration -- they cover the Pacific, where a continents-only catalog
# leaves gaps hours long.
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
    # Additional land and island targets fill gaps between the original cities.
    "Fairbanks": (64.84, -147.72),
    "Whitehorse": (60.72, -135.05),
    "Yellowknife": (62.45, -114.38),
    "Winnipeg": (49.90, -97.14),
    "Denver": (39.74, -104.99),
    "Phoenix": (33.45, -112.07),
    "Houston": (29.76, -95.37),
    "Miami": (25.76, -80.19),
    "Havana": (23.11, -82.37),
    "San Juan": (18.47, -66.11),
    "Quito": (-0.18, -78.47),
    "La Paz": (-16.50, -68.15),
    "Fortaleza": (-3.73, -38.53),
    "Belem": (-1.46, -48.49),
    "Porto Alegre": (-30.03, -51.23),
    "Punta Arenas": (-53.16, -70.91),
    "Stanley": (-51.70, -57.85),
    "Rikitea": (-23.12, -134.97),
    "Hanga Roa": (-27.15, -109.43),
    "Apia": (-13.83, -171.75),
    "Nukualofa": (-21.14, -175.20),
    "Rarotonga": (-21.23, -159.78),
    "Tarawa": (1.45, 173.03),
    "Majuro": (7.09, 171.38),
    "Palikir": (6.92, 158.16),
    "Koror": (7.34, 134.48),
    "Honiara": (-9.43, 159.95),
    "Port Vila": (-17.73, 168.32),
    "Alice Springs": (-23.70, 133.88),
    "Cairns": (-16.92, 145.77),
    "Hobart": (-42.88, 147.33),
    "Antananarivo": (-18.88, 47.51),
    "Port Louis": (-20.16, 57.50),
    "Victoria Seychelles": (-4.62, 55.45),
    "Male": (4.18, 73.51),
    "Muscat": (23.59, 58.41),
    "Ulaanbaatar": (47.92, 106.92),
    "Urumqi": (43.83, 87.62),
    "Lhasa": (29.65, 91.12),
    "Novosibirsk": (55.01, 82.94),
    "Irkutsk": (52.29, 104.28),
    "Yakutsk": (62.03, 129.73),
    "Vladivostok": (43.12, 131.89),
    "Petropavlovsk": (53.04, 158.65),
    "Magadan": (59.56, 150.80),
    "Tromso": (69.65, 18.96),
    "Longyearbyen": (78.22, 15.65),
    "Tasiilaq": (65.61, -37.64),
}


def requested_catalog() -> Any:
    """The catalog to plan over: the whole thing, or the one target the env pins."""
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
# Phase 0: order the catalog, and let camera-service choose
# ---------------------------------------------------------------------------


def first_passes(http: Any, orbit_api: str, catalog: Any, *, log: Any = print) -> Any:
    """Mission "now" and the mission seconds until each target's first pass, or None.

    One orbit-service search per ORBIT_TARGETS_PER_REQUEST targets. Without `from` and
    `to`, orbit-service searches the next 24 hours from the mission clock's "now", and
    answers that "now" as `from`. A target with no pass in those 24 hours maps to None.
    """
    names = list(catalog)
    mission_time = None
    estimates = {}
    try:
        for offset in range(0, len(names), ORBIT_TARGETS_PER_REQUEST):
            chunk = names[offset : offset + ORBIT_TARGETS_PER_REQUEST]
            answer = http(
                "POST",
                f"{orbit_api}/passes/search",
                {
                    "targets": [
                        {
                            "id": name,
                            "latitude_deg": catalog[name][0],
                            "longitude_deg": catalog[name][1],
                        }
                        for name in chunk
                    ],
                    "min_elevation_deg": MIN_ELEVATION_DEG,
                    "limit_per_target": 1,
                },
            )
            if mission_time is None:
                mission_time = _aware(answer["from"])
            for name, target in zip(chunk, answer["targets"], strict=True):
                if target["id"] != name:
                    raise ValueError(f"expected {name!r}, got {target['id']!r}")
                passes = target["passes"]
                estimates[name] = (
                    (_aware(passes[0]["start"]) - mission_time).total_seconds()
                    if passes
                    else None
                )
    except HTTPError as error:
        detail = error_detail(error)
        if error.code == 403:
            detail = (
                f"{detail} -- grant the Tenant `orbit.passes.read` to order the catalog"
            )
        log(
            f"[plan] orbit-service refused the pass search ({error.code}): {detail}",
            flush=True,
        )
    except (OSError, ValueError, LookupError, TypeError) as error:
        log(f"[plan] no passes from orbit-service ({error!r})", flush=True)
    else:
        return mission_time, estimates
    return None


def _aware(text: str) -> datetime:
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        raise ValueError(f"{text!r} has no timezone")
    return moment


def plan_capture(
    http: Any,
    camera_api: str,
    orbit_api: str,
    catalog: Any,
    **options: Any,
) -> Any:
    """Phase 0: offer camera-service the catalog soonest pass first, until one is admitted.

    orbit-service only orders the attempts. camera-service picks the pass itself and
    answers 422 for a target it cannot image within the deadline -- so a wrong or missing
    prediction costs a few refused requests, never a wrong capture. Without orbit-service
    the catalog is offered in its own order and camera-service defaults the deadline to
    two hours of its mission time.
    """
    image_name = options["image_name"]
    horizon_s = options.get("horizon_s", ACCESS_HORIZON_SECONDS)
    min_window_s = options.get("min_window_s", MIN_WINDOW_SECONDS)
    monotonic = options.get("monotonic", time.monotonic)
    log = options.get("log", print)
    skip = options.get("skip", ())
    passes = first_passes(http, orbit_api, catalog, log=log)
    planned_at = monotonic()
    if passes is None:
        log("[plan] offering the catalog in its own order", flush=True)
        mission_time = None
        estimates = dict.fromkeys(catalog)
    else:
        mission_time, estimates = passes
        log(
            f"[plan] orbit-service passes from mission time {_iso(mission_time)}, "
            f"horizon {clock(horizon_s)}, {len(catalog)} targets",
            flush=True,
        )
    ranked = sorted(
        catalog, key=lambda name: (estimates[name] is None, estimates[name] or 0.0)
    )
    for rank, name in enumerate(ranked[:RANKED_TARGETS_LOGGED], start=1):
        estimate = estimates[name]
        log(
            f"[plan] {rank:>2}. {name:<16} "
            + ("no estimate" if estimate is None else f"visible in ~{clock(estimate)}"),
            flush=True,
        )
    expire_at = (
        None if mission_time is None else mission_time + timedelta(seconds=horizon_s)
    )
    for name in ranked:
        if name in skip:
            continue
        latitude, longitude = catalog[name]
        try:
            created = http(
                "POST",
                f"{camera_api}/capture/create",
                {
                    "target": {"type": "point", "coordinates": [longitude, latitude]},
                    # The only profile camera-service accepts today.
                    "imaging": {"resolution": "high", "bands": ["PAN"]},
                    "timing": {"kind": "asap"},
                    "delivery": "offline",
                    "deadline": {
                        "kind": "expire_at",
                        "expire_at": None if expire_at is None else _iso(expire_at),
                    },
                    "duration_s": min_window_s,
                },
                headers={"Idempotency-Key": f"{image_name}-{name}"},
            )
        except HTTPError as error:
            detail = error_detail(error)
            if error.code == 422 and detail in NO_PASS_REASONS:
                log(f"[plan] {name}: {detail}", flush=True)
                continue
            raise ConopsAborted(
                f"camera-service refused the capture of {name} ({error.code}): {detail}"
            ) from None
        estimate = estimates[name]
        return {
            "name": name,
            "lat": latitude,
            "lon": longitude,
            "capture_id": created["capture_id"],
            "duration_s": min_window_s,
            "mission_time": mission_time,
            "planned_at": planned_at,
            "estimated_at": (
                None
                if estimate is None
                else _iso(mission_time + timedelta(seconds=estimate))
            ),
        }
    raise ConopsAborted(
        f"camera-service found no pass for any of the {len(catalog)} targets within "
        f"{clock(horizon_s)}. Widen the catalog, or check the scenario TLE."
    )


# ---------------------------------------------------------------------------
# Phases 1-2: the bounded waits on camera-service
# ---------------------------------------------------------------------------


def follow_capture(http: Any, camera_api: str, plan: Any, **options: Any) -> Any:
    """Phases 1-2: wait for the commit, then for delivery. Returns the delivered status.

    Any abort before delivery withdraws the capture, so a Run that gave up does not leave
    the spacecraft imaging for nobody.
    """
    monotonic = options.get("monotonic", time.monotonic)
    log = options.get("log", print)
    capture_id = plan["capture_id"]
    try:
        phase(1, "commit", f"capture {capture_id} of {plan['name']}")
        committed = wait_for_capture(
            http,
            camera_api,
            capture_id,
            reached="committed",
            deadline_seconds=COMMIT_DEADLINE_SECONDS,
            **options,
        )
        window = committed.get("window") or {}
        log(
            f"[commit] window {window.get('start')} -> {window.get('end')}; "
            f"orbit-service predicted the first pass at {plan['estimated_at'] or 'unknown'}",
            flush=True,
        )
        phase(2, "capture", "waiting for the exposure and the product")
        if plan["mission_time"] is None or not window:
            # camera-service never commits a pass beyond its own horizon.
            until_end = ACCESS_HORIZON_SECONDS
        else:
            end = datetime.fromisoformat(window["end"])
            until_end = max(0.0, (end - plan["mission_time"]).total_seconds())
        deadline = until_end * WAIT_SLACK + WAIT_MARGIN_SECONDS
        deadline -= monotonic() - plan["planned_at"]
        started = monotonic()
        wait_for_capture(
            http,
            camera_api,
            capture_id,
            reached="executing",
            deadline_seconds=deadline,
            **options,
        )
        delivered = wait_for_capture(
            http,
            camera_api,
            capture_id,
            reached="delivered",
            deadline_seconds=deadline - (monotonic() - started),
            **options,
        )
    except CaptureRejected:
        raise
    except BaseException:
        cancel_capture(http, camera_api, capture_id, log=log)
        raise
    return delivered


def wait_for_capture(
    http: Any,
    camera_api: str,
    capture_id: str,
    **options: Any,
) -> Any:
    """Poll the capture's status until it has `reached` a stage, and return that status.

    A terminal failure ends the Run with camera-service's reason. A failing status read is
    logged and retried; it decides nothing. A capture that
    is never coming has to end the Run rather than be waited on.
    """
    reached = CAPTURE_PROGRESS[CAPTURE_PROGRESS.index(options["reached"]) :]
    deadline_seconds = options["deadline_seconds"]
    poll_seconds = options.get("poll_seconds", POLL_SECONDS)
    sleep = options.get("sleep", time.sleep)
    log = options.get("log", print)
    monotonic = options.get("monotonic", time.monotonic)
    url = f"{camera_api}/capture/status?{urlencode({'capture_id': capture_id})}"
    started = monotonic()
    last_seen = "nothing yet"
    while True:
        try:
            status = http("GET", url)
        except HTTPError as error:
            if error.code not in {429, 500, 502, 503, 504}:
                raise
            log(f"[capture] status unavailable: {error}", flush=True)
        except OSError as error:
            log(f"[capture] status unavailable: {error}", flush=True)
        else:
            seen = (
                f"status={status.get('status')} "
                f"activity_state={status.get('activity_state')}"
            )
            if seen != last_seen:
                log(f"[capture] {seen}", flush=True)
                last_seen = seen
            if status.get("status") in reached:
                return status
            if status.get("status") in CAPTURE_FAILED:
                failure = (
                    CaptureRejected if status["status"] == "rejected" else ConopsAborted
                )
                raise failure(
                    f"capture {capture_id} is {status['status']}: "
                    f"reason_code={status.get('reason_code')} "
                    f"activity_reason={status.get('activity_reason')}"
                )
        waited = monotonic() - started
        if waited >= deadline_seconds:
            raise ConopsAborted(
                f"capture {capture_id} had not reached {reached[0]} after {clock(waited)} "
                f"(budget {clock(deadline_seconds)}); camera-service last reported "
                f"{last_seen}"
            )
        sleep(poll_seconds)


def cancel_capture(
    http: Any, camera_api: str, capture_id: str, *, log: Any = print
) -> None:
    """Best effort, and never raises: the abort that led here is the error to report."""
    try:
        response = http(
            "POST",
            f"{camera_api}/capture/cancel",
            {"capture_id": capture_id},
            headers={"Idempotency-Key": f"cancel-{capture_id}"},
        )
        log(f"[cancel] {response}", flush=True)
    except OSError as error:
        log(
            f"[cancel] capture {capture_id} was not cancelled: {error_detail(error) or error}",
            flush=True,
        )


def error_detail(error: Any) -> Any:
    """The `detail` an HTTPError carries, or its reason when there is no JSON body."""
    try:
        return json.loads(error.read())["detail"]
    except (ValueError, KeyError, OSError, AttributeError, TypeError):
        return getattr(error, "reason", "") or ""


def clock(seconds: float) -> str:
    """Seconds as `07m18s` / `2h04m18s`, for lines a human reads while waiting."""
    seconds = round(seconds)
    sign = "-" if seconds < 0 else ""
    hours, remainder = divmod(abs(seconds), 3600)
    minutes, whole_seconds = divmod(remainder, 60)
    if hours:
        return f"{sign}{hours}h{minutes:02d}m{whole_seconds:02d}s"
    return f"{sign}{minutes:02d}m{whole_seconds:02d}s"


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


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
    method: str,
    url: str,
    body: Any = None,
    timeout: float = REQUEST_TIMEOUT_SECONDS,
    *,
    headers: Any = None,
    raw: bool = False,
) -> Any:
    """One authenticated request, JSON unless `raw`. This is the callable every phase is given."""
    request = Request(
        url,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {access_token()}",
            **(headers or {}),
        },
        method=method,
    )
    with urlopen(request, timeout=timeout) as response:
        return response.read() if raw else json.load(response)


# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------


def write_file(path: Path, content: bytes) -> None:
    """Publish a durable artifact, visible only once it is complete."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.partial")
    partial.write_bytes(content)
    partial.replace(path)


def fetch_product(
    http: Any, camera_api: str, product_id: str, directory: Path, image_name: str
) -> Any:
    """Phase 3: fetch the product, verify it against its metadata, and save it.

    The metadata `url` (often `memory://…`) is not fetchable from a Workload; the bytes
    come from the same endpoint with `download=true`. Products are 16-bit TIFF
    (`image/tiff`). Returns `(path, metadata)`.
    """
    url = f"{camera_api}/asset/read?{urlencode({'product_id': product_id})}"
    metadata = http("GET", url)
    content = http("GET", f"{url}&download=true", raw=True)
    checksum = f"sha256:{hashlib.sha256(content).hexdigest()}"
    if len(content) != metadata["byte_size"] or checksum != metadata["checksum"]:
        raise ConopsAborted(
            f"product {product_id} arrived as {len(content)} bytes {checksum}, but "
            f"camera-service catalogued {metadata['byte_size']} bytes {metadata['checksum']}"
        )
    # Prefer .tif for image/tiff; guess_extension can return .tiff depending on Python.
    content_type = metadata["content_type"]
    if content_type == "image/tiff":
        suffix = ".tif"
    else:
        suffix = mimetypes.guess_extension(content_type) or ".bin"
    path = directory / f"{image_name}{suffix}"
    write_file(path, content)
    return path, metadata


def phase(number: int, name: str, detail: str = "") -> None:
    print(f"phase={name} ({number}/6) {detail}".rstrip(), flush=True)


def capture_name() -> str:
    """Give each Job's artifacts and capture requests a distinct name, across reruns too."""
    prefix = os.getenv("IMAGE_NAME", "imaging_capture")
    pod_name = os.getenv("HOSTNAME", "local")
    return f"{prefix}-{pod_name}"


def run_driver() -> None:
    RUN_DIRECTORY.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + float(os.getenv("CAPTURE_TIMEOUT_SECONDS", "86400"))
    active = None

    def http(method, url, *args, **kwargs):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ConopsAborted("capture execution deadline expired")
        kwargs["timeout"] = min(REQUEST_TIMEOUT_SECONDS, remaining)
        return http_json(method, url, *args, **kwargs)

    def predict(method, url, *args, **kwargs):
        if not url.startswith(ORBIT_API):
            return http(method, url, *args, **kwargs)
        try:
            answer = http(method, url, *args, **kwargs)
        except OSError as error:
            write_file(
                RUN_DIRECTORY / "access-plan.json",
                json.dumps(
                    {"fallback": "catalog order", "reason": str(error)}
                ).encode(),
            )
            raise
        write_file(RUN_DIRECTORY / "access-plan.json", json.dumps(answer).encode())
        return answer

    catalog = requested_catalog()
    skipped = set()
    try:
        while True:
            plan = plan_capture(
                predict,
                CAMERA_API,
                ORBIT_API,
                catalog,
                image_name=capture_name(),
                skip=skipped,
            )
            active = plan["capture_id"]
            if plan["mission_time"] is not None and plan["estimated_at"] is not None:
                seconds = max(
                    0,
                    (
                        _aware(plan["estimated_at"]) - plan["mission_time"]
                    ).total_seconds(),
                )
                print(
                    f"[wait-estimate] target={plan['name']} predicted_pass={plan['estimated_at']} expected_wait=~{clock(seconds)} mission-time; scheduling and product processing add time; simulation clock speed affects wall-clock wait",
                    flush=True,
                )
            else:
                print(
                    "[wait-estimate] prediction unavailable; capture deadline is two mission-hours by default; wall-clock timeout is configured separately",
                    flush=True,
                )
            print(f"capture_id={active} target={plan['name']}", flush=True)
            try:
                status = wait_for_capture(
                    http,
                    CAMERA_API,
                    active,
                    reached="delivered",
                    deadline_seconds=deadline - time.monotonic(),
                )
                break
            except CaptureRejected:
                cancel_capture(http_json, CAMERA_API, active)
                active = None
                skipped.add(plan["name"])
        active = None
        if not status.get("assets"):
            raise ConopsAborted("delivered capture has no Product")
        path, metadata = fetch_product(
            http, CAMERA_API, status["assets"][0], RUN_DIRECTORY, "capture"
        )
        write_file(
            RUN_DIRECTORY / "capture.json",
            json.dumps(
                {"target": plan["name"], "capture": status, "product": metadata},
                indent=2,
            ).encode(),
        )
        print(
            f"phase=done image={path} metadata={RUN_DIRECTORY / 'capture.json'}",
            flush=True,
        )
    finally:
        if active is not None:
            cancel_capture(http_json, CAMERA_API, active)


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        run_driver()
    except (ConopsAborted, OSError) as error:
        raise SystemExit(f"imaging failed: {error}") from None


if __name__ == "__main__":
    main()
