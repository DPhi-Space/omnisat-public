"""Behaviour of the CONOPS imaging example's decisions.

Every test here guards a way the demo has actually failed: polling the wrong endpoint for
completion, letting a camera hiccup strand a delivered frame, waiting on a window that was
never coming, and letting an optional analysis step cost the Run its downlink. They are
exercised through injected HTTP and clock callables rather than by matching strings in the
example source -- a string match would pass on code that still hangs forever.
"""

import importlib.util
import json
import urllib.parse
import urllib.request
from functools import partial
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
VLLM_URL = "https://api.dphi.space/vllm/v1/chat/completions"


def _load_example():
    specification = importlib.util.spec_from_file_location(
        "conops_imaging_example", EXAMPLE
    )
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


conops_imaging = _load_example()


def test_the_job_callback_receiver_delivers_http_payloads_in_process():
    receiver = conops_imaging.CallbackServer(port=0)
    receiver.start()
    try:
        payload = {
            "image_name": "conops_capture",
            "image_content_base64": "aGk=",
            "image_content_type": "image/jpeg",
        }
        request = urllib.request.Request(
            f"{receiver.url}/webhook/image",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request) as response:
            assert response.status == 200

        assert receiver.poll() == payload
    finally:
        receiver.stop()


def test_the_job_ignores_a_callback_for_another_capture():
    receiver = conops_imaging.CallbackServer(
        port=0, expected_image_name="conops_capture"
    )
    receiver.start()
    try:
        for payload in (
            {"image_name": "another-run", "image_content_base64": "Zm9yZWlnbg=="},
            {"image_name": "conops_capture", "image_content_base64": "aGk="},
        ):
            request = urllib.request.Request(
                f"{receiver.url}/webhook/image",
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request):
                pass

        logged = []
        capture = conops_imaging.wait_for_capture(
            lambda *_args, **_kwargs: pytest.fail("camera status is not needed"),
            CAMERA_API,
            partial(
                conops_imaging._delivered,
                "conops_capture",
                set(),
                receiver,
                log=lambda message, **_kwargs: logged.append(message),
            ),
            deadline_seconds=1,
            log=lambda message, **_kwargs: logged.append(message),
        )

        assert capture["image_name"] == "conops_capture"
        assert not logged
    finally:
        receiver.stop()


def test_the_job_listens_before_running_the_imaging_workflow(monkeypatch):
    events = []

    class FakeReceiver:
        def __init__(self, **_kwargs):
            pass

        def start(self):
            events.append("listening")

        def stop(self):
            events.append("stopped")

    monkeypatch.setattr(conops_imaging, "CallbackServer", FakeReceiver)
    monkeypatch.setattr(
        conops_imaging,
        "_run_driver",
        lambda receiver: events.append("workflow"),
    )

    conops_imaging.run_driver()

    assert events == ["listening", "workflow", "stopped"]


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


class FakeClock:
    """A monotonic clock that only advances when the code under test sleeps."""

    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def _access_response(windows, now="2026-05-26T10:00:00Z"):
    return {
        "now": now,
        "min_elevation_deg": 30.0,
        "horizon_s": 21600.0,
        "windows": windows,
    }


def _window(starts_in_s, duration_s):
    return [
        {
            "start": "2026-05-26T10:09:30Z",
            "end": "2026-05-26T10:13:15Z",
            "starts_in_s": starts_in_s,
            "duration_s": duration_s,
        }
    ]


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
        log=lambda *_args, **_kwargs: None,
    )

    assert session["status"] == "completed"
    assert clock.now == conops_imaging.POLL_SECONDS


def test_a_failing_camera_status_read_does_not_strand_a_delivered_capture():
    capture = {"image_name": "venice", "image_content_base64": "aGk="}
    deliveries = iter([None, capture])
    requested = []

    def http(method, url, body=None, timeout=None):
        requested.append((method, url))
        raise HTTPError(url, 500, "Internal Server Error", None, None)

    clock = FakeClock()
    delivered = conops_imaging.wait_for_capture(
        http,
        CAMERA_API,
        lambda: next(deliveries),
        deadline_seconds=600,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
        log=lambda *_args, **_kwargs: None,
    )

    assert delivered == capture
    # Progress reporting only, and camera-service's own read rather than the deprecated
    # telemetry snapshot. It was consulted once, while nothing had been delivered yet.
    assert requested == [("GET", f"{CAMERA_API}/status")]


def test_a_capture_that_never_arrives_expires_instead_of_hanging():
    def http(method, url, body=None, timeout=None):
        return {"state": "idle", "captured_images_count": 0}

    clock = FakeClock()
    try:
        conops_imaging.wait_for_capture(
            http,
            CAMERA_API,
            lambda: None,
            deadline_seconds=60,
            poll_seconds=5,
            sleep=clock.sleep,
            monotonic=clock.monotonic,
            log=lambda *_args, **_kwargs: None,
        )
    except conops_imaging.ConopsAborted as aborted:
        message = str(aborted)
    else:
        raise AssertionError(
            "an unbounded wait is exactly the bug this demo was rewritten for"
        )

    assert clock.now >= 60
    # What it waited for, how long, and what it last saw -- the retired demo said nothing.
    assert "no capture" in message
    assert "state=idle" in message


def test_target_selection_takes_the_soonest_window_it_can_slew_into():
    catalog = {
        "Athens": (37.9838, 23.7275),
        "Rome": (41.9028, 12.4964),
        "Lima": (-12.0464, -77.04),
    }
    sent = {}

    def http(method, url, body=None, timeout=None):
        sent["method"], sent["url"], sent["body"] = method, url, body
        return _access_response(
            {
                "Athens": _window(555.0, 90.0),
                "Rome": _window(570.0, 225.0),
                "Lima": _window(4000.0, 225.0),
                "Nowhere": [],
            }
        )

    plan = conops_imaging.plan_target(
        http,
        CAMERA_API,
        catalog,
        21600.0,
        min_window_s=120.0,
        log=lambda *_a, **_k: None,
    )

    assert (sent["method"], sent["url"]) == ("POST", f"{CAMERA_API}/access")
    assert sent["body"]["horizon_s"] == 21600.0
    assert len(sent["body"]["targets"]) == 3
    # Athens is sooner, but 90 s is not a window the camera can slew into and expose in:
    # it commands the slew only once the target is already in view.
    assert plan["name"] == "Rome"
    assert (plan["lat"], plan["lon"]) == (41.9028, 12.4964)
    assert plan["starts_in_s"] == 570.0


def test_an_empty_plan_fails_fast_rather_than_waiting_for_a_pass_that_is_not_coming():
    catalog = {"Rome": (41.9028, 12.4964), "Lima": (-12.0464, -77.0428)}

    def http(method, url, body=None, timeout=None):
        return _access_response({"Rome": [], "Lima": []})

    try:
        conops_imaging.plan_target(
            http, CAMERA_API, catalog, 21600.0, log=lambda *_a, **_k: None
        )
    except conops_imaging.ConopsAborted as aborted:
        message = str(aborted)
    else:
        raise AssertionError(
            "no window means no capture; tasking anyway is how this hung"
        )

    assert "2-target catalog" in message
    assert "6h00m00s" in message


def test_a_vllm_failure_still_carries_the_facts_into_the_downlink():
    facts = {"target": "Rome", "mask_count": 12, "largest_mask_coverage": 0.21}

    def failing(method, url, body=None, timeout=None):
        raise HTTPError(url, 403, "Forbidden", None, None)

    report = conops_imaging.analyse(failing, facts, log=lambda *_a, **_k: None)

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
    assert '"mask_count": 12' in prompt
    # The default model is text-only with a 2048-token context; base64 pixels would blow
    # through it and it could not read them anyway.
    assert "image_content_base64" not in prompt


def test_the_slew_countdown_is_read_off_the_mission_clock_not_the_wall_clock():
    """The simulator's clock runs at an operator-chosen multiple of real time.

    `starts_in_s` is a MISSION duration, so counting it down in wall seconds misreports the
    wait by exactly that multiple -- at 2x it claims half an hour left as the shutter fires.
    Here the mission clock advances 20 s per 5 s slept (4x) and the line must follow it.
    """
    mission = {"t": 0.0}
    reported = []

    def http(method, url, body=None, timeout=None):
        mission["t"] += 20.0
        second = int(mission["t"])
        return {
            "observed_at": f"2026-05-26T10:{second // 60:02d}:{second % 60:02d}Z",
            "pointing_error_deg": 1.0,
            "current_image_task": {
                "name": "Guam",
                "max_permitted_pointing_error_deg": 0.1,
            },
        }

    clock = FakeClock()
    conops_imaging.watch_slew(
        http,
        CAMERA_API,
        lambda: {"image_name": "x"} if mission["t"] >= 60 else None,
        opens_in_s=600.0,
        opens_at="2026-05-26T10:10:00Z",
        poll_seconds=5.0,
        sleep=clock.sleep,
        log=lambda message, **_: reported.append(message),
        monotonic=clock.monotonic,
    )

    # 600 mission-seconds minus the 20 already elapsed: the mission clock, not 600 - 5.
    assert "09m40s" in reported[0]
    # Wall time spent is a fraction of the mission duration, so the phase must not have
    # counted down in wall seconds -- that would still be reporting ~09m55s here.
    assert "09m20s" in reported[1]


def test_an_open_window_stops_counting_down_instead_of_going_negative():
    """Past the predicted opening the exposure and the Sentinel-2 fetch are what remain."""
    reported = []

    def http(method, url, body=None, timeout=None):
        return {
            "observed_at": "2026-05-26T10:11:00Z",
            "pointing_error_deg": 0.05,
            "current_image_task": {
                "name": "Guam",
                "max_permitted_pointing_error_deg": 0.1,
            },
        }

    clock = FakeClock()
    delivered = {"n": 0}

    def deliver():
        delivered["n"] += 1
        return {"image_name": "x"} if delivered["n"] > 2 else None

    conops_imaging.watch_slew(
        http,
        CAMERA_API,
        deliver,
        opens_in_s=600.0,
        opens_at="2026-05-26T10:10:00Z",
        poll_seconds=5.0,
        sleep=clock.sleep,
        log=lambda message, **_: reported.append(message),
        monotonic=clock.monotonic,
    )

    assert reported and all("window OPEN" in line for line in reported)
    assert not any("-" in line.split("|")[0] for line in reported)


def test_mission_remaining_declines_to_guess_without_a_clock():
    """No `observed_at` (an older camera-service) falls back rather than crashing."""
    assert conops_imaging._mission_remaining({}, "2026-05-26T10:10:00Z") is None
    assert (
        conops_imaging._mission_remaining({"observed_at": "2026-05-26T10:00:00Z"}, None)
        is None
    )
    assert (
        conops_imaging._mission_remaining(
            {"observed_at": "not-a-time"}, "2026-05-26T10:10:00Z"
        )
        is None
    )
    assert (
        conops_imaging._mission_remaining(
            {"observed_at": "2026-05-26T10:00:00Z"}, "2026-05-26T10:10:00Z"
        )
        == 600.0
    )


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


PASS_SERIES = {
    "obc.subsystem.telemetry.dphicam.pointing_error_deg": [
        [1000.0, "14.2"],
        [1005.0, "2.7"],
        [1010.0, "0.41"],
        [1070.0, "0.44"],
    ],
    "obc.subsystem.telemetry.dphicam.captured_images_count": [
        [1000.0, "7"],
        [1010.0, "8"],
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

    Every other wait in this driver is in mission seconds, which under simulator
    acceleration is a different axis entirely. A mission timestamp here returns an empty
    matrix rather than an error, so the query is silently wrong; this pins the bounds to
    exactly the wall stamps the driver took.
    """
    requested = []

    def http(method, url, body=None, timeout=None):
        requested.append((method, url))
        return _matrix(PASS_SERIES)

    queried = conops_imaging.pass_telemetry(
        http, TELEMETRY_API, start=1000.0, end=1070.0, log=lambda *_a, **_k: None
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
        http, TELEMETRY_API, start=1000.0, end=1070.0, log=lambda *_a, **_k: None
    )

    query = urllib.parse.parse_qs(captured["url"].split("?", 1)[1])["query"][0]
    assert "obc\\\\.satellite\\\\.eps\\\\.status\\\\.battery_percent" in query
    assert "obc\\.satellite\\.eps" not in query.replace("\\\\", "")


def test_the_pass_record_reads_the_capture_off_the_spacecraft_not_off_the_camera():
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
    assert headline["pointing_error_at_capture_deg"] == 0.41
    assert headline["peak_pointing_error_deg"] == 14.2
    assert headline["battery_delta_percent"] == -1.5
    # Nearest the capture, not last in the window: 60 s later the spacecraft is over
    # somewhere else entirely.
    assert headline["sub_satellite_point_at_capture"] == [45.44, 12.31]
    # The headline is what phase 6 hands a model with a 2048-token context; the per-series
    # statistics are for the ground, and must not be folded into it.
    assert "series" not in headline
    assert record["series"]["pointing_error_deg"]["samples"] == 4


def test_a_window_the_relay_has_not_reached_yet_is_waited_for_not_reported_short():
    """The window ends after the capture, so at capture time its tail does not exist yet.

    That tail is where the exposure is. On the cluster, querying 8 s after the frame landed
    returned 7 of ~17 points, ending before the imager's `captured_images_count` stepped --
    so `exposures_during_pass` read 0 for a capture that had demonstrably happened. Nothing
    about that answer looks partial: it is a 200 with ten populated series.
    """
    forwarded = {"until": 1020.0}

    def http(method, url, body=None, timeout=None):
        # The relay catches up 30 s of window per poll.
        forwarded["until"] += 30.0
        return _matrix(
            {
                "obc.subsystem.telemetry.dphicam.captured_images_count": [
                    # The step lands in the last few seconds of the window -- the part
                    # that does not exist yet when the frame arrives.
                    [timestamp, "10" if timestamp < 1065.0 else "11"]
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
        log=lambda *_a, **_k: None,
    )
    record = conops_imaging.summarise_pass(queried, at=1050.0)

    # It waited rather than accepting the truncated answer, so the tail of the window --
    # where the exposure is -- is in the record.
    assert record["series"]["captured_images_count"]["last"] == 11
    assert record["series"]["captured_images_count"]["samples"] > 10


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
        log=lambda *_a, **_k: None,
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
        log=lambda *_a, **_k: None,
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

    # `telemetry.read` is not a default Tenant capability, so this is the ordinary case on
    # a Tenant provisioned for the earlier version of this example. The frame is already on
    # disk by now: the pass record is commentary, exactly as the analysis step is.
    assert queried is None
    assert "telemetry.read" in " ".join(logged)


def test_an_unavailable_query_backend_is_not_a_failed_run():
    def unavailable(method, url, body=None, timeout=None):
        raise HTTPError(url, 503, "Service Unavailable", None, None)

    assert (
        conops_imaging.pass_telemetry(
            unavailable,
            TELEMETRY_API,
            start=1000.0,
            end=1070.0,
            log=lambda *_a, **_k: None,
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
            log=lambda *_a, **_k: None,
        )
        is None
    )


def test_a_long_wait_widens_the_step_rather_than_asking_for_every_point():
    captured = {}

    def http(method, url, body=None, timeout=None):
        captured["url"] = url
        return _matrix(PASS_SERIES)

    # The worst first window observed across a simulated day was about 67 minutes.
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
        log=lambda *_a, **_k: None,
    )

    step = urllib.parse.parse_qs(captured["url"].split("?", 1)[1])["step"][0]
    assert step == "6s"


def test_a_non_finite_sample_is_dropped_rather_than_read_as_zero():
    """camera-service omits a non-finite pointing error; the relay stores one as NaN.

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
                    "obc.subsystem.telemetry.dphicam.pointing_error_deg": [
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


def test_public_example_uses_current_gateway_routes():
    assert conops_imaging.CAMERA_API == f"{conops_imaging.GATEWAY}/camera/api/v1"
    assert conops_imaging.TELEMETRY_API == f"{conops_imaging.GATEWAY}/telemetry/api/v1"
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
    assert component["ports"] == [{"name": "http", "port": 8080}]
    assert environment["CAPTURE_CALLBACK_URL"].endswith(":8080/webhook/image")
    assert component["image"].endswith(
        f"/{build['image']['repository']}:{build['image']['tag']}"
    )
    assert build["contextPath"] == "conops-imaging"
    assert (EXAMPLE_DIRECTORY / "Dockerfile").is_file()
