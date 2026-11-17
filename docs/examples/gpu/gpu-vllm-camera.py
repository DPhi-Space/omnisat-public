"""GPU, vLLM, and camera smoke test run from a tenant PVC."""

import json
import os
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import torch

GATEWAY = "https://api.dphi.space"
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
camera_status, camera_response = post_json(
    f"{GATEWAY}/camera/api/v1/command",
    {
        "command": "capture_image",
        "image_name": "customer-controller-gpu-vllm-camera",
        "target_lon": 12.5,
        "target_lat": 41.9,
        "max_error_deg": 0.1,
    },
    authorization,
)
if camera_status != 200 or camera_response != {"status": "ok"}:
    raise RuntimeError(f"camera command was not accepted: {camera_response}")

result = {
    "gpu": {"device": device_name, "tensor_sum": tensor_sum},
    "vllm": {
        "model": vllm_response.get("model"),
        "reply": vllm_reply,
        "status": vllm_status,
    },
    "camera": {"response": camera_response, "status": camera_status},
}
RESULT_PATH.parent.mkdir(parents=True, exist_ok=True)
RESULT_PATH.write_text(json.dumps(result, indent=2) + "\n")
print(json.dumps(result, sort_keys=True), flush=True)
