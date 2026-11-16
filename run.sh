#!/usr/bin/env bash
# Launch the saved login; compatible with the Bash shipped with macOS.
set -euo pipefail
run_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ ! -x "$run_root/.venv/bin/omnicloud-cli" || ! -f "$run_root/config/client.local.json" ]]; then
  printf 'Run setup first: bash %q\n' "$run_root/scripts/setup.sh" >&2
  exit 1
fi
exec "$run_root/.venv/bin/omnicloud-cli" --config "$run_root/config/client.local.json" "$@"
