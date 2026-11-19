#!/usr/bin/env bash
# Launch the CLI using its saved public sign-in.
set -euo pipefail
run_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ ! -x "$run_root/.venv/bin/omnicloud-cli" ]]; then
  printf 'Run setup first: bash %q\n' "$run_root/scripts/setup.sh" >&2
  exit 1
fi
exec "$run_root/.venv/bin/omnicloud-cli" "$@"
