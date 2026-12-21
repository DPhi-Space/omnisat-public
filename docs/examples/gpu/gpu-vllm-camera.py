"""GPU, vLLM, and camera smoke test run from a tenant PVC."""

import json
import os
import time
import uuid
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import torch

GATEWAY = "https://api.dphi.space"
CAMERA_API = f"{GATEWAY}/camera/api/v1"
RESULT_PATH = Path("/data/results/gpu-vllm-camera.json")


def post_json(url, body, headers=None, timeout=30):
    request = Request(
        url,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    with urlopen(request, timeout=timeout) as response:
        return response.status, json.load(response)


def get_access_token():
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
    with urlopen(request, timeout=30) as response:
        return json.load(response)["access_token"]


print("phase=gpu-check", flush=True)
if not torch.cuda.is_available() or torch.cuda.device_count() != 1:
    raise RuntimeError("GPU verification failed: expected one CUDA device")

device_name = torch.cuda.get_device_name(0)
tensor_sum = torch.ones((2, 2), device="cuda").sum().item()
print(f"GPU verification passed: {device_name}; tensor_sum={tensor_sum}", flush=True)

print("phase=token-fetch", flush=True)
access_token = get_access_token()
authorization = {"Authorization": f"Bearer {access_token}"}
print("phase=token-fetch-complete", flush=True)

print("phase=vllm-chat", flush=True)
vllm_status, vllm_response = post_json(
    f"{GATEWAY}/vllm/v1/chat/completions",
    {
        "model": "qwen2.5-vl-3b-instruct",
        "messages": [
            {
                "role": "user",
                "content": "Reply with a short GPU smoke-test acknowledgement.",
            }
        ],
        "max_tokens": 32,
        "temperature": 0,
    },
    authorization,
    timeout=90,
)
if vllm_status != 200:
    raise RuntimeError(f"vLLM chat failed with status {vllm_status}")

vllm_reply = vllm_response["choices"][0]["message"]["content"].strip()
if not vllm_reply:
    raise RuntimeError("vLLM chat returned an empty reply")
print(f"vLLM reply: {vllm_reply}", flush=True)

print("phase=camera-request", flush=True)
# Smoke-test Capture Request admission only; full delivery is covered by the imaging examples.
idempotency_key = f"gpu-vllm-camera-{uuid.uuid4()}"
camera_status, camera_response = post_json(
    f"{CAMERA_API}/capture/create",
    {
        "target": {"type": "point", "coordinates": [12.5, 41.9]},
        "imaging": {"resolution": "high", "bands": ["PAN"]},
        "timing": {"kind": "asap"},
        "delivery": "offline",
        "deadline": {"kind": "expire_at"},
    },
    {**authorization, "Idempotency-Key": idempotency_key},
)
if camera_status != 202:
    raise RuntimeError(f"camera create was not accepted: {camera_response}")
capture_id = camera_response["capture_id"]
print(f"camera capture_id={capture_id} status={camera_response['status']}", flush=True)

# Scheduling can commit the request before the create response arrives.
if camera_response["status"] not in {"queued", "committed"}:
    raise RuntimeError(f"Capture {capture_id} cannot be withdrawn in state {camera_response['status']}")
cancel_status, cancel_response = post_json(
    f"{CAMERA_API}/capture/cancel",
    {"capture_id": capture_id},
    {**authorization, "Idempotency-Key": f"cancel-{idempotency_key}"},
)
print(
    f"camera cancel status={cancel_status} response={cancel_response}",
    flush=True,
)

if cancel_status != 202 or cancel_response.get("capture_id") != capture_id:
    raise RuntimeError(f"Withdrawal was not accepted for {capture_id}")

# A pending withdrawal can still be refused once preparation starts.
request = Request(f"{CAMERA_API}/capture/status?capture_id={capture_id}", headers=authorization)
for _ in range(15):
    with urlopen(request, timeout=5) as response:
        current = json.load(response)
    if current["capture_id"] != capture_id or current.get("cancellation_status") == "refused":
        raise RuntimeError(f"Withdrawal unconfirmed for {capture_id}")
    if current["status"] == "cancelled":
        print(f"camera capture_id={capture_id} cancelled", flush=True)
        break
    if current["status"] not in {"queued", "committed"}:
        raise RuntimeError(f"Capture {capture_id} advanced to {current['status']}")
    time.sleep(1)
else:
    raise RuntimeError(f"Withdrawal pending for {capture_id}. Check status before retrying.")

result = {
    "gpu": {"device": device_name, "tensor_sum": tensor_sum},
    "vllm": {
        "model": vllm_response.get("model"),
        "reply": vllm_reply,
        "status": vllm_status,
    },
    "camera": {
        "create_status": camera_status,
        "create_response": camera_response,
        "cancel_status": cancel_status,
        "cancel_response": cancel_response,
    },
}
RESULT_PATH.parent.mkdir(parents=True, exist_ok=True)
RESULT_PATH.write_text(json.dumps(result, indent=2) + "\n")
print(json.dumps(result, sort_keys=True), flush=True)
