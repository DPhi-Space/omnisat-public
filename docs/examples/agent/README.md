# Tool-calling data agent

**Status: advanced local example; OmniCloud workload validation pending.**

This example shows an AI agent using two tools:

1. Search an embedded PostgreSQL schema for relevant tables.
2. Run one bounded, read-only `SELECT` query and use the result in its answer.

The included dataset contains ten synthetic spacecraft observations. It has no
personal or operational mission data. The SQL tool rejects write operations,
sets a five-second statement timeout, returns at most 100 rows, and truncates
large output before sending it back to the model.

## Requirements

- Docker Compose with an NVIDIA GPU available to Docker.
- [`uv`](https://docs.astral.sh/uv/).
- Enough disk space for the configured language and embedding models.
- Acceptance of each model's license before download.

The example pins the vLLM container by digest. Model identifiers remain
configurable because their availability and license approval vary by
environment. The default embedding model must run without
`--trust-remote-code`; choose another approved model if it does not.

## Run locally

Create local configuration and generate random credentials:

```bash
cp .env.example .env
python - <<'PY'
from pathlib import Path
import secrets

path = Path(".env")
text = path.read_text()
text = text.replace("DB_PASSWORD=", f"DB_PASSWORD={secrets.token_urlsafe(24)}", 1)
text = text.replace("VLLM_API_KEY=", f"VLLM_API_KEY={secrets.token_urlsafe(24)}", 1)
path.write_text(text)
PY
```

Install dependencies and start PostgreSQL plus the two model servers:

```bash
uv sync --frozen
docker compose up --detach --wait
```

Load the synthetic data, create schema embeddings, and run the agent:

```bash
set -a
. ./.env
set +a
uv run python resources/inject_csv_into_db.py
uv run python embedding_generator.py
uv run python main.py
```

The importer replaces only the example's `spacecraft_observations` table. Stop
and remove the local services and database when finished:

```bash
docker compose down --volumes
```

## OmniCloud workload preview

`workload.yaml` preserves the original multi-component deployment shape for
future validation. It is not a supported pilot workflow yet. It requires a
prepared virtual environment and approved offline model cache in tenant storage,
one GPU, and a single-tenant test environment. PostgreSQL uses trust
authentication only inside that isolated tenant because customer manifests do
not currently accept user-defined Secret references.

Do not submit `workload.yaml` until the platform operator approves its images,
models, storage footprint, and single-tenant security assumptions.
