#!/usr/bin/env bash
set -euo pipefail
image=${1:?usage: test-docs-container.sh IMAGE}
container=$(docker run -d --read-only --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp:rw,noexec,nosuid,size=64m -p 127.0.0.1::8080 "$image")
trap 'docker rm -f "$container" >/dev/null' EXIT
port=$(docker port "$container" 8080/tcp | sed 's/.*://')
origin="http://127.0.0.1:$port"
for attempt in {1..30}; do
  if curl -fsS "$origin/" >/dev/null; then break; fi
  sleep 1
done
for path in / /docs/getting-started /docs/concepts/capabilities /favicon.ico /favicon-16x16.png /favicon-32x32.png /favicon-48x48.png /apple-touch-icon.png /site.webmanifest /android-chrome-192x192.png /android-chrome-512x512.png; do
  curl -fsS "$origin$path" >/dev/null
done
for path in /docs /docs/; do
  headers=$(curl -sS -D - -o /dev/null "$origin$path")
  [[ "$headers" == *'302'* && "$headers" == *'Location: /docs/getting-started'* ]]
done
body=$(mktemp)
trap 'rm -f "$body"; docker rm -f "$container" >/dev/null' EXIT
[[ $(curl -sS -o "$body" -w '%{http_code}' "$origin/does-not-exist") == 404 ]]
grep -q 'Page Not Found' "$body"
html=$(curl -fsS "$origin/docs/getting-started")
[[ "$html" == *'rel="canonical" href="https://omnisat.dphispace.com/docs/getting-started"'* ]]
asset=$(printf '%s' "$html" | python3 -c 'import sys,re; print(re.search(r"src=\"(/assets/[^\"]+\.js)\"",sys.stdin.read())[1])')
curl -fsS "$origin$asset" >/dev/null
[[ $(curl -sS -o /dev/null -w '%{http_code}' "$origin/assets/missing.js") == 404 ]]
echo 'Container routes, assets, canonical URL, redirects and 404 passed.'
