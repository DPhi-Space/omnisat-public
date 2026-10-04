"""Behaviour of the CONOPS imaging example's decisions.

Every test here guards a way the demo can fail: offering targets in an order that wastes
the horizon, retrying a refusal that will refuse every target, waiting on a capture that
is never coming, keeping a product whose bytes do not match their catalogue entry, and
letting an optional step cost the Run its downlink. They are exercised through injected
HTTP and clock callables rather than by matching strings in the example source -- a string
match would pass on code that still hangs forever.
"""

import hashlib
import importlib.util
import io
import json
import urllib.parse
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError

import pytest
import yaml

ROOT = Path(__file__).parents[2]
EXAMPLE_DIRECTORY = ROOT / "docs/examples/conops-imaging"
EXAMPLE = EXAMPLE_DIRECTORY / "conops_imaging.py"
CAMERA_API = "https://api.dphi.space/camera/api/v1"
DOWNLINK_API = "https://api.dphi.space/downlink/api/v1"
TELEMETRY_API = "https://api.dphi.space/telemetry/api/v1"
ORBIT_API = "https://api.dphi.space/orbit/api/v1"
VLLM_URL = "https://api.dphi.space/vllm/v1/chat/completions"


def _load_example():
    specification = importlib.util.spec_from_file_location(
        "conops_imaging_example", EXAMPLE
    )
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


conops_imaging = _load_example()


def _quiet(*_args, **_kwargs):
    pass


class FakeClock:
    """A monotonic clock that only advances when the code under test sleeps."""

    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def _refusal(code, detail):
    body = io.BytesIO(json.dumps({"detail": detail}).encode())
    return HTTPError("url", code, "refused", {}, body)


def test_each_job_capture_name_is_unique_to_its_pod(monkeypatch):
    monkeypatch.setenv("IMAGE_NAME", "conops_capture")
    monkeypatch.setenv("HOSTNAME", "run-pod-123")

    assert conops_imaging.capture_name() == "conops_capture-run-pod-123"


def test_a_partial_target_override_fails_instead_of_selecting_another_target(
    monkeypatch,
):
    monkeypatch.setenv("TARGET_LAT", "46.5197")
    monkeypatch.delenv("TARGET_LON", raising=False)

    with pytest.raises(conops_imaging.ConopsAborted, match="must be set together"):
        conops_imaging.requested_catalog()


# ---------------------------------------------------------------------------
# Phase 0
# ---------------------------------------------------------------------------

MISSION_START = datetime(2026, 5, 26, 10, 0, tzinfo=UTC)
PASS_SEARCH_URL = f"{ORBIT_API}/passes/search"

CATALOG = {
    "Pole": (80.0, 0.0),
    "Later": (10.0, 20.0),
    "Soon": (-5.0, 30.0),
}


def _pass(start):
    return {
        "start": start,
        "end": start,
        "max_elevation_deg": 80.0,
        "max_elevation_at": start,
    }


def _passes(body, starts=None):
    """orbit-service's answer to `body`: one first-pass start per target, or no pass."""
    starts = (
        {"Soon": "2026-05-26T10:09:15Z", "Later": "2026-05-26T10:50:00Z"}
        if starts is None
        else starts
    )
    return {
        "from": "2026-05-26T10:00:00Z",
        "to": "2026-05-27T10:00:00Z",
        "min_elevation_deg": body["min_elevation_deg"],
        "targets": [
            {
                "id": target["id"],
                "passes": [_pass(starts[target["id"]])]
                if target["id"] in starts
                else [],
            }
            for target in body["targets"]
        ],
    }


def _gateway(orbit=_passes, refusals=None):
    """orbit-service answers via `orbit`; capture/create refuses the targets in `refusals`."""
    created = []
    searches = []

    def http(method, url, body=None, timeout=None, headers=None, raw=False):
        if url == PASS_SEARCH_URL:
            assert method == "POST"
            searches.append(body)
            if isinstance(orbit, Exception):
                raise orbit
            return orbit(body)
        assert (method, url) == ("POST", f"{CAMERA_API}/capture/create")
        name = headers["Idempotency-Key"].removeprefix("run-1-")
        created.append({"name": name, "body": body, "headers": headers})
        if name in (refusals or {}):
            raise _refusal(422, refusals[name])
        return {"capture_id": f"capture-{name}", "status": "queued"}

    http.searches = searches
    return http, created


def _plan(http, catalog=CATALOG, log=_quiet):
    return conops_imaging.plan_capture(
        http,
        CAMERA_API,
        ORBIT_API,
        catalog,
        image_name="run-1",
        horizon_s=7200.0,
        min_window_s=2.0,
        log=log,
    )


def test_one_pass_search_asks_for_every_target_at_the_imaging_elevation():
    http, _created = _gateway()

    _plan(http)

    # No `from`/`to`: orbit-service searches 24 h from the mission clock's own "now".
    assert http.searches == [
        {
            "targets": [
                {"id": "Pole", "latitude_deg": 80.0, "longitude_deg": 0.0},
                {"id": "Later", "latitude_deg": 10.0, "longitude_deg": 20.0},
                {"id": "Soon", "latitude_deg": -5.0, "longitude_deg": 30.0},
            ],
            "min_elevation_deg": 57,
            "limit_per_target": 1,
        }
    ]


def test_the_catalog_is_offered_soonest_pass_first_and_passless_last():
    logged = []
    http, created = _gateway(refusals={name: "no_qualifying_pass" for name in CATALOG})

    with pytest.raises(conops_imaging.ConopsAborted, match="any of the 3 targets"):
        _plan(http, log=lambda message, **_kwargs: logged.append(message))

    assert [attempt["name"] for attempt in created] == ["Soon", "Later", "Pole"]
    ranked = [line for line in logged if line.startswith("[plan]  ")]
    assert ranked == [
        "[plan]  1. Soon             visible in ~09m15s",
        "[plan]  2. Later            visible in ~50m00s",
        "[plan]  3. Pole             no estimate",
    ]


def test_a_target_without_a_pass_is_skipped_until_one_is_admitted():
    http, created = _gateway(
        refusals={"Soon": "unsatisfiable_geometry", "Later": "no_qualifying_pass"},
    )

    plan = _plan(http)

    assert [attempt["name"] for attempt in created] == ["Soon", "Later", "Pole"]
    assert plan["name"] == "Pole"
    assert plan["capture_id"] == "capture-Pole"
    assert plan["estimated_at"] is None


def test_a_refusal_that_would_refuse_every_target_ends_the_run():
    http, created = _gateway(refusals={"Soon": "admission_closed"})

    with pytest.raises(conops_imaging.ConopsAborted, match="admission_closed"):
        _plan(http)

    # Walking on would only collect the same refusal 75 more times.
    assert [attempt["name"] for attempt in created] == ["Soon"]


def test_the_request_uses_the_one_profile_camera_service_accepts():
    http, created = _gateway()

    plan = _plan(http)

    assert created[0]["headers"] == {"Idempotency-Key": "run-1-Soon"}
    latitude, longitude = CATALOG["Soon"]
    assert created[0]["body"] == {
        "target": {"type": "point", "coordinates": [longitude, latitude]},
        "imaging": {"resolution": "high", "bands": ["PAN"]},
        "timing": {"kind": "asap"},
        "delivery": "offline",
        # orbit-service's `from` -- the mission clock's "now" -- plus the horizon.
        "deadline": {"kind": "expire_at", "expire_at": "2026-05-26T12:00:00Z"},
        "duration_s": 2.0,
    }
    assert plan["mission_time"] == MISSION_START
    assert plan["estimated_at"] == "2026-05-26T10:09:15Z"


def test_a_catalog_larger_than_one_search_is_searched_in_chunks():
    catalog = {f"T{index:03d}": (0.0, float(index)) for index in range(205)}
    http, created = _gateway(
        lambda body: _passes(body, {"T150": "2026-05-26T10:05:00Z"})
    )

    plan = _plan(http, catalog=catalog)

    assert [len(search["targets"]) for search in http.searches] == [100, 100, 5]
    assert [
        target["id"] for search in http.searches for target in search["targets"]
    ] == list(catalog)
    # A pass found in a later chunk still ranks first.
    assert plan["name"] == "T150"
    assert [attempt["name"] for attempt in created] == ["T150"]


@pytest.mark.parametrize(
    "orbit",
    [
        _refusal(403, "missing capability orbit.passes.read"),
        _refusal(503, "mission clock unavailable"),
        lambda body: {"from": "2026-05-26T10:00:00Z"},
        lambda body: _passes(body) | {"targets": _passes(body)["targets"][:1]},
        lambda body: _passes(body) | {"from": "not a time"},
        lambda body: _passes(body) | {"from": "2026-05-26T10:00:00"},
        lambda body: _passes(body, {"Soon": None}),
        lambda body: _passes(body) | {"targets": _passes(body)["targets"][::-1]},
    ],
    ids=[
        "refused",
        "unavailable",
        "no-targets",
        "short",
        "bad-from",
        "naive-from",
        "bad-start",
        "reordered",
    ],
)
def test_without_orbit_service_the_catalog_is_offered_in_its_own_order(orbit):
    http, created = _gateway(orbit, {"Pole": "no_qualifying_pass"})

    plan = _plan(http)

    assert [attempt["name"] for attempt in created] == ["Pole", "Later"]
    # No mission time to add a horizon to: camera-service defaults the deadline itself.
    assert created[0]["body"]["deadline"] == {"kind": "expire_at", "expire_at": None}
    assert plan["mission_time"] is None
    assert plan["estimated_at"] is None


# ---------------------------------------------------------------------------
# Phases 1-2
# ---------------------------------------------------------------------------

WINDOW = {
    "start": "2026-05-26T10:10:00+00:00",
    "end": "2026-05-26T10:10:02+00:00",
    "committed": True,
}
STATUS_URL = f"{CAMERA_API}/capture/status?capture_id=c1"


def _admitted(**overrides):
    return {
        "name": "Rome",
        "lat": 41.9028,
        "lon": 12.4964,
        "capture_id": "c1",
        "mission_time": MISSION_START,
        "planned_at": 0.0,
        "estimated_at": "2026-05-26T10:09:50Z",
    } | overrides


def _status(status, **fields):
    return {
        "capture_id": "c1",
        "status": status,
        "reason_code": None,
        "window": WINDOW if status != "queued" else None,
        "assets": [],
        "activity_state": None,
        "activity_reason": None,
    } | fields


def _camera(statuses, cancel=None):
    """camera-service answering status reads in order, repeating the last one."""
    calls = []

    def http(method, url, body=None, timeout=None, headers=None, raw=False):
        calls.append({"method": method, "url": url, "body": body, "headers": headers})
        if url == f"{CAMERA_API}/capture/cancel":
            if isinstance(cancel, Exception):
                raise cancel
            return {"capture_id": "c1", "status": "committed"}
        assert (method, url) == ("GET", STATUS_URL)
        return statuses.pop(0) if len(statuses) > 1 else statuses[0]

    return http, calls


def _follow(http, clock, plan=None, **options):
    return conops_imaging.follow_capture(
        http,
        CAMERA_API,
        plan or _admitted(),
        sleep=clock.sleep,
        monotonic=clock.monotonic,
        wall=lambda: 1000.0 + clock.now,
        log=options.pop("log", _quiet),
        **options,
    )


def test_a_capture_is_followed_from_queued_to_delivered():
    delivered = _status("delivered", assets=["p1"])
    http, calls = _camera(
        [
            _status("queued"),
            _status("committed"),
            _status("executing"),
            _status("processing"),
            delivered,
        ]
    )
    clock = FakeClock()

    status, exposed_wall = _follow(http, clock)

    assert status == delivered
    # Stamped when `executing` was first seen: the instant phase 5 centres the pass on.
    assert exposed_wall == 1005.0
    assert all(call["url"] == STATUS_URL for call in calls)


@pytest.mark.parametrize("terminal", ["failed", "expired", "cancelled", "rejected"])
def test_a_terminal_failure_ends_the_run_with_the_camera_reason(terminal):
    http, _calls = _camera(
        [
            _status("queued"),
            _status("committed"),
            _status(
                terminal,
                reason_code="activity_window_missed",
                activity_reason="attitude_not_settled",
            ),
        ]
    )

    with pytest.raises(conops_imaging.ConopsAborted) as aborted:
        _follow(http, FakeClock())

    assert f"is {terminal}" in str(aborted.value)
    assert "activity_window_missed" in str(aborted.value)
    assert "attitude_not_settled" in str(aborted.value)


def test_a_capture_that_never_arrives_expires_and_is_cancelled():
    logged = []
    http, calls = _camera(
        [_status("committed")],
        # A failing cancel must not mask the reason the Run gave up.
        cancel=_refusal(409, "preparation has begun; withdrawal is closed"),
    )
    clock = FakeClock()

    with pytest.raises(conops_imaging.ConopsAborted) as aborted:
        _follow(http, clock, log=lambda message, **_kwargs: logged.append(message))

    # Two mission seconds to the end of the window, doubled, plus the margin.
    assert (
        clock.now >= 2 * conops_imaging.WAIT_SLACK + conops_imaging.WAIT_MARGIN_SECONDS
    )
    assert "had not reached executing" in str(aborted.value)
    assert "status=committed" in str(aborted.value)
    cancel = calls[-1]
    assert (cancel["method"], cancel["url"]) == ("POST", f"{CAMERA_API}/capture/cancel")
    assert cancel["body"] == {"capture_id": "c1"}
    assert cancel["headers"] == {"Idempotency-Key": "cancel-c1"}
    assert "withdrawal is closed" in logged[-1]


def test_a_capture_the_manager_rejects_is_left_for_the_next_target():
    http, calls = _camera(
        [
            _status("queued"),
            _status(
                "rejected",
                reason_code="submission_refused",
                activity_reason="no_feasible_interval",
            ),
        ]
    )

    with pytest.raises(conops_imaging.CaptureRejected):
        _follow(http, FakeClock())

    # Rejected is terminal on camera-service; there is nothing left to withdraw.
    assert all(call["url"] == STATUS_URL for call in calls)


def test_a_rejected_target_is_not_offered_again():
    http, created = _gateway()

    plan = conops_imaging.plan_capture(
        http,
        CAMERA_API,
        ORBIT_API,
        CATALOG,
        image_name="run-1",
        horizon_s=7200.0,
        min_window_s=2.0,
        log=_quiet,
        skip={"Soon"},
    )

    assert plan["name"] == "Later"
    assert [attempt["name"] for attempt in created] == ["Later"]


def test_an_unexpected_error_after_admission_still_cancels_the_capture():
    naive_window = WINDOW | {"end": "2026-05-26T10:10:02"}
    http, calls = _camera([_status("committed", window=naive_window)])

    with pytest.raises(TypeError):
        _follow(http, FakeClock())

    assert calls[-1]["url"] == f"{CAMERA_API}/capture/cancel"


def test_a_cancelled_run_withdraws_its_capture_on_the_way_out():
    http, calls = _camera([_status("committed")])

    def terminated(_seconds):
        # What the SIGTERM handler raises while the driver is sleeping between polls.
        raise SystemExit(143)

    with pytest.raises(SystemExit):
        conops_imaging.follow_capture(
            http,
            CAMERA_API,
            _admitted(),
            sleep=terminated,
            monotonic=FakeClock().monotonic,
            log=_quiet,
        )

    assert calls[-1]["url"] == f"{CAMERA_API}/capture/cancel"


def test_without_a_mission_time_the_capture_wait_falls_back_to_the_horizon():
    http, _calls = _camera([_status("committed")])
    clock = FakeClock()

    with pytest.raises(conops_imaging.ConopsAborted):
        _follow(http, clock, plan=_admitted(mission_time=None, estimated_at=None))

    budget = (
        conops_imaging.ACCESS_HORIZON_SECONDS * conops_imaging.WAIT_SLACK
        + conops_imaging.WAIT_MARGIN_SECONDS
    )
    assert budget <= clock.now < budget + conops_imaging.POLL_SECONDS * 2


def test_a_failing_status_read_is_retried_rather_than_ending_the_run():
    responses = [
        HTTPError(STATUS_URL, 503, "Service Unavailable", None, None),
        _status("committed"),
    ]

    def http(method, url, body=None, timeout=None, headers=None, raw=False):
        response = responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    clock = FakeClock()
    status = conops_imaging.wait_for_capture(
        http,
        CAMERA_API,
        "c1",
        reached="committed",
        deadline_seconds=60,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
        log=_quiet,
    )

    assert status["status"] == "committed"
    assert clock.now == conops_imaging.POLL_SECONDS


# ---------------------------------------------------------------------------
# Phase 3
# ---------------------------------------------------------------------------

PNG = b"\x89PNG\r\n\x1a\n" + b"pixels" * 10


def _asset_service(content):
    def http(method, url, body=None, timeout=None, headers=None, raw=False):
        if raw:
            assert url == f"{CAMERA_API}/asset/read?product_id=p1&download=true"
            return content
        assert url == f"{CAMERA_API}/asset/read?product_id=p1"
        return {
            "product_id": "p1",
            "byte_size": len(PNG),
            "checksum": f"sha256:{hashlib.sha256(PNG).hexdigest()}",
            "content_type": "image/png",
            "acquired_at": "2026-05-26T10:10:01+00:00",
            # Not fetchable from a Workload; the bytes come from `download=true`.
            "url": "memory://camera-products/p1",
        }

    return http


def test_a_verified_product_is_saved_under_its_content_type(tmp_path):
    path, metadata = conops_imaging.fetch_product(
        _asset_service(PNG), CAMERA_API, "p1", tmp_path, "run-1"
    )

    assert path == tmp_path / "run-1.png"
    assert path.read_bytes() == PNG
    assert metadata["acquired_at"] == "2026-05-26T10:10:01+00:00"
    assert sorted(tmp_path.iterdir()) == [path]


def test_a_product_that_does_not_match_its_checksum_is_not_kept(tmp_path):
    corrupted = PNG[:-1] + b"!"

    with pytest.raises(conops_imaging.ConopsAborted, match="sha256"):
        conops_imaging.fetch_product(
            _asset_service(corrupted), CAMERA_API, "p1", tmp_path, "run-1"
        )

    assert list(tmp_path.iterdir()) == []


# ---------------------------------------------------------------------------
# Phases 6-7
# ---------------------------------------------------------------------------


def test_a_tenant_that_may_not_downlink_skips_the_downlink_with_the_reason():
    logged = []

    def refusing(method, url, body=None, timeout=None):
        raise _refusal(403, "missing permission: downlink.message.create")

    accepted = conops_imaging.downlink(
        refusing,
        DOWNLINK_API,
        "run-1-report",
        b"report",
        "https://example.invalid",
        log=lambda message, **_kwargs: logged.append(message),
    )

    assert accepted is None
    assert "(403)" in logged[-1]
    assert "downlink.message.create" in logged[-1]


def test_a_failing_downlink_ends_the_run_with_the_reason():
    def failing(method, url, body=None, timeout=None):
        raise _refusal(503, "relay unavailable")

    with pytest.raises(conops_imaging.ConopsAborted) as aborted:
        conops_imaging.downlink(
            failing, DOWNLINK_API, "run-1-report", b"report", "https://example.invalid"
        )

    assert "(503)" in str(aborted.value)
    assert "relay unavailable" in str(aborted.value)


def test_downlink_completion_polls_the_accepted_session_not_the_service_status():
    accepted = {"downlink_id": "d1", "name": "sam_output", "status": "accepted"}
    requested = []
    session_bodies = iter(
        [
            {"downlink_id": "d1", "name": "sam_output", "status": "downlinking"},
            {"downlink_id": "d1", "name": "sam_output", "status": "completed"},
        ]
    )

    def http(method, url, body=None, timeout=None):
        requested.append((method, url))
        if url == f"{DOWNLINK_API}/status":
            # The retired demo polled this and read a top-level `status` the service
            # never returns, so its wait could not terminate. Reintroducing it fails here.
            raise AssertionError(
                "the service-wide downlink view is not a completion signal"
            )
        return next(session_bodies)

    clock = FakeClock()
    session = conops_imaging.wait_for_downlink_completion(
        http, DOWNLINK_API, accepted, sleep=clock.sleep, monotonic=clock.monotonic
    )

    assert session["status"] == "completed"
    assert requested == [
        ("GET", f"{DOWNLINK_API}/session/d1/status"),
        ("GET", f"{DOWNLINK_API}/session/d1/status"),
    ]


def test_downlink_completion_retries_a_transient_status_failure():
    accepted = {"downlink_id": "d1", "name": "sam_output", "status": "accepted"}
    responses = iter(
        [
            HTTPError("status", 503, "Service Unavailable", None, None),
            {"downlink_id": "d1", "name": "sam_output", "status": "completed"},
        ]
    )

    def http(method, url, body=None, timeout=None):
        response = next(responses)
        if isinstance(response, Exception):
            raise response
        return response

    clock = FakeClock()
    session = conops_imaging.wait_for_downlink_completion(
        http,
        DOWNLINK_API,
        accepted,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
        log=_quiet,
    )

    assert session["status"] == "completed"
    assert clock.now == conops_imaging.POLL_SECONDS


def test_a_vllm_failure_still_carries_the_facts_into_the_downlink():
    facts = {"target": "Rome", "mask_count": 12, "largest_mask_coverage": 0.21}

    def failing(method, url, body=None, timeout=None):
        raise HTTPError(url, 403, "Forbidden", None, None)

    report = conops_imaging.analyse(failing, facts, log=_quiet)

    # The frame is already captured by the time this runs, so an unreachable, unauthorised
    # or slow model must cost commentary and nothing else.
    assert "RECOMMENDATION" in report
    assert '"mask_count": 12' in report


def test_the_analysis_prompt_carries_the_facts_and_not_the_image():
    facts = {"target": "Rome", "mask_count": 12}
    sent = {}

    def http(method, url, body=None, timeout=None):
        sent.update(url=url, body=body, timeout=timeout)
        return {"choices": [{"message": {"content": " a short report "}}]}

    report = conops_imaging.analyse(
        http, facts, url=VLLM_URL, model="qwen2.5-0.5b-instruct"
    )

    assert report == "a short report"
    assert sent["url"] == VLLM_URL
    assert sent["body"]["model"] == "qwen2.5-0.5b-instruct"
    prompt = sent["body"]["messages"][0]["content"]
    # The default model is text-only with a 2048-token context: the facts are the prompt.
    assert json.loads(prompt.split("Facts:\n", 1)[1]) == facts


# ---------------------------------------------------------------------------
# Phase 5
# ---------------------------------------------------------------------------


def _matrix(series):
    """A VictoriaMetrics range response, as telemetry-service passes it through."""
    return {
        "status": "success",
        "data": {
            "resultType": "matrix",
            "result": [
                {"metric": {"name": name, "user_type": "global"}, "values": values}
                for name, values in series.items()
            ],
        },
    }


CAMERA_POWER = "obc.subsystem.power.consumption.multiscape200.power_w"

PASS_SERIES = {
    "obc.satellite.pointing.final_target_error_deg": [
        [1000.0, "14.2"],
        [1005.0, "2.7"],
        [1010.0, "0.41"],
        [1070.0, "0.44"],
    ],
    CAMERA_POWER: [[1000.0, "0.0"], [1010.0, "6.5"]],
    "obc.subsystem.telemetry.multiscape200.ce_temperature_c": [
        [1000.0, "21.0"],
        [1010.0, "23.5"],
    ],
    "obc.satellite.attitude.cmd.euler.321.visible_bool": [[1000.0, "0"], [1010.0, "1"]],
    "obc.subsystem.telemetry.aocs.assembly_saturated": [[1000.0, "0"], [1010.0, "0"]],
    "obc.satellite.eps.status.battery_percent": [[1000.0, "81.0"], [1010.0, "79.5"]],
    # The window runs on past the exposure, and the ground track moves fast enough that
    # the LAST sample is a different continent from the one that was imaged.
    "obc.satellite.ground.position.lat": [[1010.0, "45.44"], [1070.0, "12.01"]],
    "obc.satellite.ground.position.lon": [[1010.0, "12.31"], [1070.0, "20.55"]],
}


def test_the_pass_is_queried_on_wall_clock_and_never_on_the_mission_clock():
    """VictoriaMetrics samples are stamped with the JetStream store instant: wall clock.

    camera-service's committed window is in mission seconds, which under simulator
    acceleration is a different axis entirely. A mission timestamp here returns an empty
    matrix rather than an error, so the query is silently wrong; this pins the bounds to
    exactly the wall stamps the driver took.
    """
    requested = []

    def http(method, url, body=None, timeout=None):
        requested.append((method, url))
        return _matrix(PASS_SERIES)

    queried = conops_imaging.pass_telemetry(
        http, TELEMETRY_API, start=1000.0, end=1070.0, log=_quiet
    )

    assert queried is not None
    assert (queried["start"], queried["end"]) == ("1000.000", "1070.000")
    # One selector covers every Measurement, so the phase costs one round trip whatever
    # PASS_MEASUREMENTS grows to.
    assert len(requested) == 1
    method, url = requested[0]
    assert method == "GET"
    assert url.startswith(f"{TELEMETRY_API}/telemetry/metrics/range?")
    parameters = urllib.parse.parse_qs(url.split("?", 1)[1])
    assert parameters["start"] == ["1000.000"] and parameters["end"] == ["1070.000"]
    # telemetry-service injects the tenant scope and returns 400 for a caller-supplied
    # one, so sending it is a query that cannot succeed.
    assert "user_type" not in parameters["query"][0]


def test_the_selector_doubles_its_backslashes_so_promql_can_parse_it():
    """A PromQL double-quoted string processes Go escape sequences before the regex sees it.

    `\\.` is not one of them, so a selector escaped as if the string were raw is a parse
    error: VictoriaMetrics answers 422 and telemetry-service relays it as a 503. This cost
    a cluster round trip to find, because telemetry-service's own query rewriter is string
    manipulation and passes the bad escape straight through. `\\\\.` is the literal that
    yields the `\\.` the regex wants, and both forms were confirmed against the real
    backend.
    """
    captured = {}

    def http(method, url, body=None, timeout=None):
        captured["url"] = url
        return _matrix(PASS_SERIES)

    conops_imaging.pass_telemetry(
        http, TELEMETRY_API, start=1000.0, end=1070.0, log=_quiet
    )

    query = urllib.parse.parse_qs(captured["url"].split("?", 1)[1])["query"][0]
    assert "obc\\\\.satellite\\\\.eps\\\\.status\\\\.battery_percent" in query
    assert "obc\\.satellite\\.eps" not in query.replace("\\\\", "")


def test_the_pass_record_reads_the_capture_off_the_spacecraft():
    record = conops_imaging.summarise_pass(
        {
            "query": "telemetry_value{}",
            "start": "1000.000",
            "end": "1070.000",
            "step": "5s",
            "result": _matrix(PASS_SERIES)["data"]["result"],
        },
        at=1010.0,
    )
    headline = record["headline"]

    assert headline["target_visible_during_pass"] is True
    assert headline["wheels_saturated_during_pass"] is False
    assert "pointing_error_at_capture_deg" not in headline
    assert headline["battery_delta_percent"] == -1.5
    assert headline["peak_camera_power_w"] == 6.5
    assert headline["camera_temperature_at_capture_c"] == 23.5
    # Nearest the capture, not last in the window: 60 s later the spacecraft is over
    # somewhere else entirely.
    assert headline["sub_satellite_point_at_capture"] == [45.44, 12.31]
    # The headline is what phase 6 hands a model with a 2048-token context; the per-series
    # statistics are for the ground, and must not be folded into it.
    assert "series" not in headline
    assert record["series"]["pointing_error_deg"]["samples"] == 4


def test_a_window_the_relay_has_not_reached_yet_is_waited_for_not_reported_short():
    """The window ends after delivery, so when the product lands its tail does not exist yet.

    Nothing about that answer looks partial: it is a 200 with populated series. On the
    cluster, querying 8 s after a capture returned 7 of ~17 points.
    """
    forwarded = {"until": 1020.0}

    def http(method, url, body=None, timeout=None):
        # The relay catches up 30 s of window per poll.
        forwarded["until"] += 30.0
        return _matrix(
            {
                CAMERA_POWER: [
                    # The step lands in the last few seconds of the window -- the part
                    # that does not exist yet when the product arrives.
                    [timestamp, "0.0" if timestamp < 1065.0 else "6.5"]
                    for timestamp in range(1000, int(forwarded["until"]) + 1, 5)
                ]
            }
        )

    clock = FakeClock()
    queried = conops_imaging.pass_telemetry(
        http,
        TELEMETRY_API,
        start=1000.0,
        end=1070.0,
        step_seconds=5.0,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
        log=_quiet,
    )
    record = conops_imaging.summarise_pass(queried, at=1050.0)

    # It waited rather than accepting the truncated answer, so the tail is in the record.
    assert record["series"]["camera_power_w"]["last"] == 6.5
    assert record["series"]["camera_power_w"]["samples"] > 10


def test_the_wait_ends_one_step_short_because_the_last_point_can_never_be_the_end():
    """A range query caps its samples at the window end and lays them on a step grid.

    So the newest sample lands up to a step short of `end` however long the wait, and a
    `newest >= end` test can never pass: on the cluster it burned the whole 180 s deadline
    on a healthy relay and then declared a 1063 s window "never covered" because it was
    7 s short. One step of tolerance is what makes the loop terminate on success.
    """
    calls = []

    def http(method, url, body=None, timeout=None):
        calls.append(url)
        # Complete data, but the last point sits one step inside the window, as VM's does.
        return _matrix(
            {
                "obc.satellite.eps.status.battery_percent": [
                    [timestamp, "80.0"] for timestamp in range(1000, 1066, 5)
                ]
            }
        )

    clock = FakeClock()
    queried = conops_imaging.pass_telemetry(
        http,
        TELEMETRY_API,
        start=1000.0,
        end=1070.0,
        step_seconds=5.0,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
        log=_quiet,
    )

    assert queried is not None
    # One query, no waiting: the data was already complete.
    assert len(calls) == 1
    assert clock.now == 0.0


def test_a_relay_that_never_catches_up_reports_the_pass_as_far_as_it_goes():
    """Waiting forever is the failure this demo was rewritten to remove.

    A short pass is still worth downlinking, and the record carries its own window, so the
    ground can see where the series stop against where the window ends.
    """

    def stuck(method, url, body=None, timeout=None):
        # Stops 65 s inside a 70 s window -- far more than one step of grid alignment.
        return _matrix({"obc.satellite.eps.status.battery_percent": [[1005.0, "80.0"]]})

    clock = FakeClock()
    queried = conops_imaging.pass_telemetry(
        stuck,
        TELEMETRY_API,
        start=1000.0,
        end=1070.0,
        deadline_seconds=60.0,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
        log=_quiet,
    )

    assert queried is not None
    assert clock.now >= 60.0
    assert (
        conops_imaging.summarise_pass(queried, at=1050.0)["series"]["battery_percent"][
            "last"
        ]
        == 80.0
    )


def test_a_tenant_without_telemetry_read_still_downlinks_its_capture():
    logged = []

    def refusing(method, url, body=None, timeout=None):
        raise HTTPError(url, 403, "Forbidden", None, None)

    queried = conops_imaging.pass_telemetry(
        refusing,
        TELEMETRY_API,
        start=1000.0,
        end=1070.0,
        log=lambda m, **_k: logged.append(m),
    )

    # The product is already on disk by now: the pass record is commentary, exactly as the
    # analysis step is.
    assert queried is None
    assert "telemetry.read" in " ".join(logged)


def test_an_unavailable_query_backend_is_not_a_failed_run():
    def unavailable(method, url, body=None, timeout=None):
        raise HTTPError(url, 503, "Service Unavailable", None, None)

    assert (
        conops_imaging.pass_telemetry(
            unavailable, TELEMETRY_API, start=1000.0, end=1070.0, log=_quiet
        )
        is None
    )


def test_an_empty_matrix_is_missing_telemetry_and_not_a_pass_of_zeros():
    """VictoriaMetrics answers 200 with an empty result for a window that holds nothing.

    A relay that is not forwarding, and a window queried on the wrong clock, both look
    exactly like this. Summarising it would put a pass of confident zeros in front of the
    analysis model and down the link.
    """

    def empty(method, url, body=None, timeout=None):
        return _matrix({})

    clock = FakeClock()
    assert (
        conops_imaging.pass_telemetry(
            empty,
            TELEMETRY_API,
            start=1000.0,
            end=1070.0,
            sleep=clock.sleep,
            monotonic=clock.monotonic,
            log=_quiet,
        )
        is None
    )


def test_series_without_samples_are_missing_telemetry_not_a_crash():
    def hollow(method, url, body=None, timeout=None):
        return _matrix({CAMERA_POWER: []})

    clock = FakeClock()
    assert (
        conops_imaging.pass_telemetry(
            hollow,
            TELEMETRY_API,
            start=1000.0,
            end=1070.0,
            sleep=clock.sleep,
            monotonic=clock.monotonic,
            log=_quiet,
        )
        is None
    )


def test_a_long_wait_widens_the_step_rather_than_asking_for_every_point():
    captured = {}

    def http(method, url, body=None, timeout=None):
        captured["url"] = url
        return _matrix(PASS_SERIES)

    clock = FakeClock()
    conops_imaging.pass_telemetry(
        http,
        TELEMETRY_API,
        start=0.0,
        end=4020.0,
        step_seconds=5.0,
        max_points=720,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
        log=_quiet,
    )

    step = urllib.parse.parse_qs(captured["url"].split("?", 1)[1])["step"][0]
    assert step == "6s"


def test_a_non_finite_sample_is_dropped_rather_than_read_as_zero():
    """The relay stores a non-finite value as NaN.

    `float("NaN")` parses, so a naive minimum over the series returns NaN and a naive
    filter on parse failure keeps it. Either way "not tracking yet" is reported as a
    perfect slew.
    """
    record = conops_imaging.summarise_pass(
        {
            "query": "telemetry_value{}",
            "start": "1000.000",
            "end": "1010.000",
            "step": "5s",
            "result": _matrix(
                {
                    "obc.satellite.pointing.final_target_error_deg": [
                        [1000.0, "NaN"],
                        [1005.0, "3.5"],
                        [1010.0, "0.9"],
                    ]
                }
            )["data"]["result"],
        },
        at=1010.0,
    )

    assert record["series"]["pointing_error_deg"] == {
        "first": 3.5,
        "last": 0.9,
        "min": 0.9,
        "max": 3.5,
        "at_capture": 0.9,
        "samples": 2,
    }


# ---------------------------------------------------------------------------
# Drift guards
# ---------------------------------------------------------------------------


def test_public_example_uses_current_gateway_routes():
    assert conops_imaging.CAMERA_API == f"{conops_imaging.GATEWAY}/camera/api/v1"
    assert conops_imaging.TELEMETRY_API == f"{conops_imaging.GATEWAY}/telemetry/api/v1"
    assert conops_imaging.ORBIT_API == f"{conops_imaging.GATEWAY}/orbit/api/v1"
    assert conops_imaging.DOWNLINK_API == f"{conops_imaging.GATEWAY}/downlink/api/v1"
    assert (
        conops_imaging.VLLM_URL == f"{conops_imaging.GATEWAY}/vllm/v1/chat/completions"
    )
    assert "OMNISAT_GATEWAY_CLUSTER_IP" not in EXAMPLE.read_text()


def test_public_manifest_matches_driver_and_build():
    workload = yaml.safe_load((EXAMPLE_DIRECTORY / "workload.yaml").read_text())
    build = yaml.safe_load((EXAMPLE_DIRECTORY / "image-build.yaml").read_text())
    component = workload["spec"]["components"][0]
    environment = {entry["name"]: entry["value"] for entry in component["env"]}

    assert component["mode"] == "job"
    assert component["gpuRequest"] == 1
    # Nothing calls into the Job any more: it polls camera-service instead.
    assert "ports" not in component
    assert "CAPTURE_CALLBACK_URL" not in environment
    assert "DOWNLINK_CALLBACK_URL" in environment
    assert component["image"].endswith(
        f"/{build['image']['repository']}:{build['image']['tag']}"
    )
    assert build["contextPath"] == "conops-imaging"
    assert (EXAMPLE_DIRECTORY / "Dockerfile").is_file()
