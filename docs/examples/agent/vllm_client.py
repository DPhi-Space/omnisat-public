"""Shared clients and model validation for vLLM's OpenAI-compatible API."""

import os

from openai import OpenAI

VLLM_API_KEY = os.environ.get("VLLM_API_KEY")
VLLM_AGENT_BASE_URL = os.environ.get("VLLM_AGENT_BASE_URL", "http://localhost:8008/v1")
VLLM_EMBEDDING_BASE_URL = os.environ.get(
    "VLLM_EMBEDDING_BASE_URL", "http://localhost:8009/v1"
)
VLLM_AGENT_MODEL = os.environ.get("VLLM_AGENT_MODEL", "Qwen/Qwen3.5-9B")
VLLM_EMBEDDING_MODEL = os.environ.get(
    "VLLM_EMBEDDING_MODEL", "nomic-ai/nomic-embed-text-v2-moe"
)


def create_client(base_url: str) -> OpenAI:
    if not VLLM_API_KEY:
        raise RuntimeError("VLLM_API_KEY must be set")
    return OpenAI(base_url=base_url, api_key=VLLM_API_KEY)


def require_model(client: OpenAI, model: str, base_url: str) -> None:
    """Fail early when the configured vLLM server is not serving the model."""
    try:
        available_models = {item.id for item in client.models.list().data}
    except Exception as exc:
        raise RuntimeError(f"Could not connect to vLLM at {base_url}: {exc}") from exc

    if model not in available_models:
        available = ", ".join(sorted(available_models)) or "none"
        raise RuntimeError(
            f"vLLM at {base_url} is not serving {model!r}. "
            f"Available models: {available}. Start the stack with "
            "`docker compose up`; its model init service downloads missing models."
        )
