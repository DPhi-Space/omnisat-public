"""Behaviour of the CONOPS imaging example's decisions.

Every test here guards a way the demo can fail: offering targets in an order that wastes
the horizon, retrying a refusal that will refuse every target, waiting on a capture that
is never coming, keeping a product whose bytes do not match their catalogue entry, and
letting an optional step cost the Run its downlink. They are exercised through injected
HTTP and clock callables rather than by matching strings in the example source -- a string
match would pass on code that still hangs forever.
"""

import base64
import hashlib
import importlib.util
import io
import json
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
    assert plan["duration_s"] == 2.0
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

    status = _follow(http, clock)

    assert status == delivered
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


def test_phase_7_sends_the_capture_segmentation_description_and_pass(
    tmp_path, monkeypatch
):
    image = tmp_path / "capture.png"
    segmented = tmp_path / "segmented.png"
    report = tmp_path / "report.txt"
    record = tmp_path / "pass.json"
    image.write_bytes(b"\x89PNG-capture")
    segmented.write_bytes(b"\x89PNG-segmented")
    report.write_text("a river delta\n")
    record.write_text('{"target": "Rome"}\n')
    posted = []

    def fake_downlink(_http, _api, name, content, webhook_url, **_options):
        posted.append((name, content, webhook_url))
        return {"downlink_id": name, "status": "accepted"}

    def fake_wait(_http, _api, accepted, **_options):
        return {"downlink_id": accepted["downlink_id"], "status": "completed"}

    monkeypatch.setattr(conops_imaging, "downlink", fake_downlink)
    monkeypatch.setattr(conops_imaging, "wait_for_downlink_completion", fake_wait)

    delivered = conops_imaging._downlink_artifacts(
        "conops_capture-pod",
        (image, segmented, report, record),
        "https://results.example/webhook",
    )

    assert delivered is True
    assert posted == [
        (
            "conops_capture-pod-capture",
            b"\x89PNG-capture",
            "https://results.example/webhook",
        ),
        (
            "conops_capture-pod-segmented",
            b"\x89PNG-segmented",
            "https://results.example/webhook",
        ),
        (
            "conops_capture-pod-report",
            b"a river delta\n",
            "https://results.example/webhook",
        ),
        (
            "conops_capture-pod-pass",
            b'{"target": "Rome"}\n',
            "https://results.example/webhook",
        ),
    ]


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


def test_a_vllm_failure_still_produces_a_report(tmp_path):
    image = tmp_path / "capture.png"
    image.write_bytes(b"png-bytes")

    def failing(method, url, body=None, timeout=None):
        raise HTTPError(url, 403, "Forbidden", None, None)

    report = conops_imaging.analyse(failing, image, "Rome", log=_quiet)

    # The frame is already captured by the time this runs, so an unreachable, unauthorised
    # or slow model must cost the description and nothing else.
    assert "Rome" in report
    assert "RECOMMENDATION" not in report


def test_the_analysis_prompt_sends_the_image_and_the_target_name(tmp_path):
    image = tmp_path / "capture.png"
    image.write_bytes(b"png-bytes")
    sent = {}

    def http(method, url, body=None, timeout=None):
        sent.update(url=url, body=body, timeout=timeout)
        return {"choices": [{"message": {"content": " a short description "}}]}

    report = conops_imaging.analyse(
        http, image, "Rome", url=VLLM_URL, model="qwen2.5-vl-3b-instruct"
    )

    assert report == "a short description"
    assert sent["url"] == VLLM_URL
    assert sent["timeout"] == conops_imaging.VLLM_TIMEOUT_SECONDS
    assert sent["body"]["model"] == "qwen2.5-vl-3b-instruct"
    content = sent["body"]["messages"][0]["content"]
    assert content[0] == {
        "type": "text",
        "text": (
            "The target location is Rome. Describe this image in at most five sentences."
        ),
    }
    assert content[1]["type"] == "image_url"
    encoded = content[1]["image_url"]["url"].removeprefix("data:image/png;base64,")
    assert base64.b64decode(encoded) == b"png-bytes"
    assert "mask_count" not in json.dumps(sent["body"])
    assert "RECOMMENDATION" not in json.dumps(sent["body"])


# ---------------------------------------------------------------------------
# Phase 5
# ---------------------------------------------------------------------------


def test_the_pass_record_is_the_target_and_the_capture_window(tmp_path, monkeypatch):
    monkeypatch.setattr(conops_imaging, "RUN_DIRECTORY", tmp_path)
    plan = _admitted(duration_s=2.0)
    status = _status("delivered", assets=["p1"])

    path = conops_imaging.characterise("capture-1", plan, status)

    assert json.loads(path.read_text()) == {
        "target": "Rome",
        "coordinates": {"latitude_deg": 41.9028, "longitude_deg": 12.4964},
        "start": "2026-05-26T10:10:00+00:00",
        "end": "2026-05-26T10:10:02+00:00",
        "duration_s": 2.0,
    }
    assert path.name == "capture-1-pass.json"


def test_a_delivered_capture_without_a_window_is_not_recorded(tmp_path, monkeypatch):
    monkeypatch.setattr(conops_imaging, "RUN_DIRECTORY", tmp_path)

    with pytest.raises(conops_imaging.ConopsAborted, match="without a window"):
        conops_imaging.characterise(
            "capture-1", _admitted(duration_s=2.0), _status("delivered", window=None)
        )

    assert list(tmp_path.iterdir()) == []


# ---------------------------------------------------------------------------
# Drift guards
# ---------------------------------------------------------------------------


def test_public_example_uses_current_gateway_routes():
    assert conops_imaging.CAMERA_API == f"{conops_imaging.GATEWAY}/camera/api/v1"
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
