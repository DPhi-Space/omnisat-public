#!/usr/bin/env bash
set -euo pipefail
image=${1:?usage: test-docs-container.sh IMAGE}
mode=${2:-smoke}
[[ "$mode" == smoke || "$mode" == load ]]
evidence=${DOCS_EVIDENCE_DIR:-$(mktemp -d /tmp/docs-evidence.XXXXXX)}
mkdir -p "$evidence"
network="omnisat-docs-local-test-$$"
container=''
sample_pid=''
cleanup() {
  if [[ -n "$sample_pid" ]]; then kill "$sample_pid" 2>/dev/null || true; fi
  if [[ -n "$container" ]]; then docker rm -f "$container" >/dev/null; fi
  docker network rm "$network" >/dev/null
}
docker network create --internal "$network" >/dev/null
trap cleanup EXIT
[[ $(docker network inspect --format '{{.Internal}}' "$network") == true ]]
test_env=()
if [[ "$mode" == smoke ]]; then
  test_env=(-e DOCS_MCP_RATE=1000 -e DOCS_MCP_BURST=1000 -e DOCS_PEER_MCP_RATE=1000 -e DOCS_PEER_MCP_BURST=1000
    -e DOCS_STATIC_RATE=1000 -e DOCS_STATIC_BURST=1000 -e DOCS_PEER_STATIC_RATE=1000 -e DOCS_PEER_STATIC_BURST=1000)
fi
container=$(docker run -d --network "$network" --network-alias docs-under-test --read-only --cap-drop ALL \
  --security-opt no-new-privileges --cpus 1 --memory 256m --memory-swap 256m \
  --pids-limit 128 --tmpfs /tmp:rw,noexec,nosuid,size=64m \
  "${test_env[@]}" \
  "$image")
ready=false
for attempt in {1..30}; do
  if docker exec "$container" node -e 'require("node:http").get("http://127.0.0.1:8080/readyz", {headers:{Host:"omnisat.dphispace.com"}}, r => {r.resume(); process.exitCode=r.statusCode===200?0:1;}).on("error",()=>process.exitCode=1)'; then ready=true; break; fi
  if [[ $(docker inspect -f '{{.State.Running}}' "$container") != true ]]; then docker logs "$container"; exit 1; fi
  sleep 1
done
if [[ "$ready" != true ]]; then docker logs "$container"; exit 1; fi
docker stats --format '{{json .}}' "$container" > "$evidence/samples.jsonl" &
sample_pid=$!
repo=$(pwd)
mounts=(--mount "type=bind,src=$repo/tests/docs,dst=/site/tests/docs,readonly"
  --mount "type=bind,src=$repo/publication-manifest.json,dst=/site/publication-manifest.json,readonly")
while IFS= read -r source; do
  mounts+=(--mount "type=bind,src=$repo/$source,dst=/site/$source,readonly")
done < <(node -e 'for (const ref of require("./publication-manifest.json").generatedReferences) console.log(ref.source)')
if [[ "$mode" == smoke ]]; then
  docker run --rm --network "$network" --read-only --cap-drop ALL \
    --security-opt no-new-privileges --cpus 1 --memory 256m --memory-swap 256m \
    -e DOCS_TEST_HOST=omnisat.dphispace.com \
    "${mounts[@]}" "$image" node tests/docs/http.mjs http://docs-under-test:8080
else
  docker run --rm --network "$network" --read-only --cap-drop ALL \
    --security-opt no-new-privileges --cpus 1 --memory 256m --memory-swap 256m \
    "${mounts[@]}" "$image" node tests/docs/load.mjs http://docs-under-test:8080 | tee "$evidence/load.json"
fi
[[ $(docker inspect -f '{{len .NetworkSettings.Networks}}' "$container") == 1 ]]
docker network inspect --format '{"internal":{{.Internal}}}' "$network" > "$evidence/network.json"
docker image inspect --format '{"imageId":"{{.Id}}","architecture":"{{.Architecture}}"}' "$image" > "$evidence/image.json"
docker exec "$container" node -e 'console.log(JSON.stringify({configuration:Object.fromEntries(Object.entries(process.env).filter(([key])=>key.startsWith("DOCS_")))}))' > "$evidence/configuration.json"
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
    if (fs.existsSync(metric)) { const peak=Number(fs.readFileSync(metric, "utf8").trim()); console.log("Peak cgroup memory bytes: " + peak); if(peak>=256*1024*1024) throw Error("Memory limit reached"); break; }
}
' | tee "$evidence/runtime.txt"
docker stats --no-stream --format 'Memory: {{.MemUsage}}; CPU: {{.CPUPerc}}' "$container" | tee "$evidence/resources.txt"
docker exec "$container" node -e 'const fs=require("node:fs");for(const file of ["/sys/fs/cgroup/cpu.stat","/sys/fs/cgroup/memory.events"]){if(fs.existsSync(file))console.log(file+"\n"+fs.readFileSync(file,"utf8"))}' > "$evidence/cgroup.txt"
docker image inspect --format 'Tested image: {{.Id}}' "$image"
docker stop --time 10 "$container" >/dev/null
[[ $(docker inspect -f '{{.State.ExitCode}}' "$container") == 0 ]]
[[ $(docker inspect -f '{{.State.OOMKilled}}' "$container") == false ]]
[[ $(docker inspect -f '{{.RestartCount}}' "$container") == 0 ]]
git rev-parse HEAD > "$evidence/source-revision.txt"
git status --porcelain > "$evidence/source-state.txt"
echo "Evidence: $evidence"
echo 'Restricted local container, isolated network, resource limits, and graceful shutdown passed.'
