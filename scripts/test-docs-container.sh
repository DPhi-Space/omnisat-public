#!/usr/bin/env bash
set -euo pipefail
image=${1:?usage: test-docs-container.sh IMAGE}
network="omnisat-docs-local-test-$$"
container=''
cleanup() {
  if [[ -n "$container" ]]; then docker rm -f "$container" >/dev/null; fi
  docker network rm "$network" >/dev/null
}
docker network create --internal "$network" >/dev/null
trap cleanup EXIT
container=$(docker run -d --network "$network" --network-alias docs-under-test --read-only --cap-drop ALL \
  --security-opt no-new-privileges --cpus 1 --memory 256m --memory-swap 256m \
  --pids-limit 128 --tmpfs /tmp:rw,noexec,nosuid,size=64m \
  -e DOCS_LOCAL_TEST_MODE=true -e DOCS_MCP_RATE=1000 -e DOCS_MCP_BURST=1000 -e DOCS_PEER_MCP_RATE=1000 -e DOCS_PEER_MCP_BURST=1000 \
  -e DOCS_STATIC_RATE=1000 -e DOCS_STATIC_BURST=1000 -e DOCS_PEER_STATIC_RATE=1000 -e DOCS_PEER_STATIC_BURST=1000 \
  "$image")
ready=false
for attempt in {1..30}; do
  if docker exec "$container" node -e 'fetch("http://127.0.0.1:8080/readyz").then(r => process.exit(r.ok ? 0 : 1)).catch(() => process.exit(1))'; then ready=true; break; fi
  if [[ $(docker inspect -f '{{.State.Running}}' "$container") != true ]]; then docker logs "$container"; exit 1; fi
  sleep 1
done
if [[ "$ready" != true ]]; then docker logs "$container"; exit 1; fi
repo=$(pwd)
mounts=(--mount "type=bind,src=$repo/tests/docs,dst=/site/tests/docs,readonly"
  --mount "type=bind,src=$repo/publication-manifest.json,dst=/site/publication-manifest.json,readonly")
while IFS= read -r source; do
  mounts+=(--mount "type=bind,src=$repo/$source,dst=/site/$source,readonly")
done < <(node -e 'for (const ref of require("./publication-manifest.json").generatedReferences) console.log(ref.source)')
docker run --rm --network "$network" --read-only --cap-drop ALL \
  --security-opt no-new-privileges --cpus 1 --memory 256m --memory-swap 256m \
  "${mounts[@]}" "$image" node tests/docs/http.mjs http://docs-under-test:8080
[[ $(docker exec "$container" id -u) == 101 ]]
[[ $(docker inspect -f '{{.HostConfig.ReadonlyRootfs}}' "$container") == true ]]
docker exec "$container" node -e '
const fs = require("node:fs");
for (const name of ["@docusaurus/core", "@docusaurus/preset-classic", "@docusaurus/types", "webpack", "@mdx-js/mdx"]) {
  if (fs.existsSync("/site/node_modules/" + name)) throw Error("Build package remains: " + name);
  try { require.resolve(name); throw Error("Build tooling remains: " + name); }
  catch (error) { if (error.code !== "MODULE_NOT_FOUND") throw error; }
}
for (const input of ["/site/docs", "/site/scripts", "/site/tests", "/site/.git", "/usr/bin/python3"]) {
  if (fs.existsSync(input)) throw Error("Unexpected runtime input: " + input);
}
try { fs.writeFileSync("/site/write-test", "bad"); throw Error("Root filesystem is writable"); }
catch (error) { if (!["EROFS", "EACCES"].includes(error.code)) throw error; }
for (const metric of ["/sys/fs/cgroup/memory.peak", "/sys/fs/cgroup/memory/memory.max_usage_in_bytes"]) {
  if (fs.existsSync(metric)) { console.log("Peak cgroup memory bytes: " + fs.readFileSync(metric, "utf8").trim()); break; }
}
const net = require("node:net");
const socket = net.connect({host: "1.1.1.1", port: 443});
socket.setTimeout(1000);
socket.on("connect", () => { console.error("Unexpected outbound network access"); process.exit(1); });
socket.on("timeout", () => socket.destroy());
socket.on("error", () => socket.destroy());
'
docker stats --no-stream --format 'Memory: {{.MemUsage}}; CPU: {{.CPUPerc}}' "$container"
docker image inspect --format 'Tested image: {{.Id}}' "$image"
docker stop --time 10 "$container" >/dev/null
[[ $(docker inspect -f '{{.State.ExitCode}}' "$container") == 0 ]]
[[ $(docker inspect -f '{{.State.OOMKilled}}' "$container") == false ]]
echo 'Restricted local container, isolated network, resource limits, and graceful shutdown passed.'
