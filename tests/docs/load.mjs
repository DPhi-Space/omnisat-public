import assert from 'node:assert/strict';
import {request} from 'node:http';
import {setTimeout as delay} from 'node:timers/promises';

const endpoint = new URL(process.argv[2]);
const duration = 600;
const stats = {durationSeconds: duration, configuration: 'production-defaults', statuses: {}, health: [], static: [], mcp: [], errors: 0, recoveryChecks: 0};
function sample(kind, route, body) {
  const began = performance.now();
  return new Promise((resolve, reject) => {
    const req = request(new URL(route, endpoint), {method: body ? 'POST' : 'GET', agent: false, headers: {Host: 'omnisat.dphispace.com', ...(body ? {'Content-Type': 'application/json', Accept: 'application/json, text/event-stream'} : {})}}, res => {
      const chunks = [];
      if (kind === 'mcp' && res.statusCode === 200) res.on('data', chunk => chunks.push(chunk)); else res.resume();
      res.on('end', () => {
        const elapsed = performance.now() - began;
        stats[kind].push(elapsed); stats.statuses[`${kind}:${res.statusCode}`] = (stats.statuses[`${kind}:${res.statusCode}`] || 0) + 1;
        try {
          if (kind !== 'mcp') { assert.equal(res.statusCode, 200); assert(elapsed < 2000, `${kind} exceeded two seconds`); }
          else {
            assert([200, 429, 503].includes(res.statusCode));
            if (res.statusCode === 200) { const rpc = JSON.parse(Buffer.concat(chunks)); assert(rpc.result && !rpc.result.isError && !rpc.error, 'MCP returned a tool error'); }
          }
          resolve(res.statusCode);
        } catch (error) { reject(error); }
      });
      res.on('error', reject);
    });
    req.setTimeout(15000, () => req.destroy(Error('request deadline')));
    req.on('error', reject); req.end(body);
  });
}
const started = performance.now();
try {
  for (let second = 0; second < duration; second++) {
    const overloaded = second >= 120 && second < 480 && Math.floor((second - 120) / 60) % 2 === 0;
    const body = JSON.stringify({jsonrpc: '2.0', id: second, method: 'tools/call', params: {name: second % 2 ? 'docs_search' : 'docs_fetch', arguments: second % 2 ? {query: 'storage imaging CLI', limit: 20} : {url: '/docs/examples/conops-imaging/reference/application'}}});
    const result = await Promise.all([sample('health', '/readyz'), sample('static', '/docs/getting-started'), ...Array.from({length: overloaded ? 16 : 1}, () => sample('mcp', '/mcp', body))]);
    if (second === 119 || second === 239 || second === 359 || second === 479 || second === 599) { assert.equal(result[2], 200, 'MCP failed to recover'); stats.recoveryChecks++; }
    if (second % 60 === 59) process.stderr.write(`Mixed-load progress: ${second + 1}/600 seconds\n`);
    await delay(Math.max(0, started + (second + 1) * 1000 - performance.now()));
  }
  assert((stats.statuses['mcp:429'] || 0) + (stats.statuses['mcp:503'] || 0) > 0, 'Overload must exercise explicit rejection');
  for (const kind of ['health', 'static', 'mcp']) {
    const values = stats[kind].sort((a, b) => a - b);
    stats[kind] = {count: values.length, maxMs: Math.round(values.at(-1)), p95Ms: Math.round(values[Math.floor(values.length * 0.95)])};
  }
  stats.elapsedSeconds = Math.round((performance.now() - started) / 1000);
  console.log(JSON.stringify(stats, null, 2));
} catch (error) { stats.errors++; console.log(JSON.stringify({failed: true, category: 'load_acceptance', statuses: stats.statuses})); process.exitCode = 1; }
