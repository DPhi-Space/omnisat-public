import test from 'node:test';
import assert from 'node:assert/strict';
import {EventEmitter, once} from 'node:events';
import {PassThrough} from 'node:stream';
import {connect} from 'node:net';
import {request} from 'node:http';
import {mkdtemp, cp, rm, writeFile, symlink, readFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {setTimeout as delay} from 'node:timers/promises';
import {Worker} from 'node:worker_threads';
import {start, McpWorker, RateLimits, validatePublication} from '../../server.mjs';
import {readConfig, isAllowedHost, isAllowedOrigin} from '../../docs-server-config.mjs';

const defaults = readConfig();
const config = overrides => ({...defaults, port: 0, ...overrides});
const counters = () => ({worker_ready: 0, worker_failed: 0, worker_exit: 0, worker_startup_timeout: 0, worker_deadline: 0, worker_output: 0});
class FakeWorker extends EventEmitter {
  stdout = new PassThrough(); stderr = new PassThrough(); terminated = false;
  constructor(mode = 'ready') {
    super();
    queueMicrotask(() => { if (mode === 'ready') this.emit('message', {type: 'ready'}); if (mode === 'fail') this.emit('message', {type: 'startup-failed'}); if (mode === 'exit') this.emit('exit', 1); });
  }
  postMessage(message) { this.lastRequest = message; this.onRequest?.(message); }
  async terminate() { this.terminated = true; this.emit('exit', 1); }
}
function get(port, route = '/readyz', options = {}) {
  return new Promise((resolve, reject) => {
    const req = request({host: '127.0.0.1', port, path: route, agent: false, ...options, headers: {Host: defaults.publicHost, ...options.headers}}, res => {
      const chunks = []; res.on('data', chunk => chunks.push(chunk)); res.on('error', reject);
      res.on('end', () => resolve({status: res.statusCode, headers: res.headers, body: Buffer.concat(chunks).toString()}));
    });
    req.on('error', reject); req.end(options.body);
  });
}
async function app(t, overrides = {}, factory) {
  const logs = [];
  const instance = await start({config: config({mcpEnabled: false, ...overrides}), workerFactory: factory, log: line => logs.push(line)});
  t.after(() => instance.close());
  return {...instance, port: instance.server.address().port, logs};
}

test('production authorities and malformed startup settings', () => {
  assert(isAllowedHost(defaults.publicHost, defaults));
  for (const host of ['127.0.0.1', 'untrusted.example', `${defaults.publicHost}:80`]) assert(!isAllowedHost(host, defaults));
  assert(isAllowedOrigin(undefined, defaults));
  for (const origin of ['null', 'http://omnisat.dphispace.com', `${defaults.publicOrigin}/`, 'https://untrusted.example']) assert(!isAllowedOrigin(origin, defaults));
  for (const [name, value] of [['PORT', '-1'], ['PORT', '65536'], ['DOCS_PUBLIC_HOST', '-bad.example'], ['DOCS_MCP_RATE', '0'], ['DOCS_MCP_ENABLED', 'yes'], ['DOCS_HEALTH_CONNECTION_RESERVE', '64']]) {
    const previous = process.env[name]; process.env[name] = value;
    try { assert.throws(readConfig, undefined, name); } finally { if (previous === undefined) delete process.env[name]; else process.env[name] = previous; }
  }
});

test('peer table is bounded, expires idle entries and separates aggregate and peer budgets', () => {
  const limits = new RateLimits(config({peerLimit: 2})); const now = Date.now();
  assert.deepEqual(limits.admit('mcp', 'a', now), {});
  assert.deepEqual(limits.admit('mcp', 'b', now), {});
  assert(limits.admit('mcp', 'c', now).capacity); assert.equal(limits.peers.size, 2);
  assert.deepEqual(limits.admit('mcp', 'c', now + defaults.peerIdle + 1), {}); assert.equal(limits.peers.size, 1);
  const peer = new RateLimits(config({mcpBurst: 100, peerMcpBurst: 1}));
  assert.deepEqual(peer.admit('mcp', 'a', now), {}); assert(peer.admit('mcp', 'a', now).retry); assert.deepEqual(peer.admit('mcp', 'b', now), {});
  const aggregate = new RateLimits(config({mcpBurst: 1, peerMcpBurst: 100}));
  assert.deepEqual(aggregate.admit('mcp', 'a', now), {}); assert(aggregate.admit('mcp', 'b', now).retry);
  assert.deepEqual(aggregate.admit('static', 'b', now), {});
});

test('worker deadline cancels four requests and bounds restart frequency', async t => {
  t.mock.timers.enable({apis: ['setTimeout', 'Date'], now: 100_000});
  const workers = [], events = counters();
  const bridge = new McpWorker('unused', config({mcpTimeout: 100}), events, () => { const worker = new FakeWorker(); workers.push(worker); return worker; });
  t.after(() => bridge.stop());
  await bridge.start(true);
  const pending = Array.from({length: 4}, () => bridge.request({method: 'POST'}));
  t.mock.timers.tick(100);
  assert((await Promise.all(pending)).every(value => value.type === 'unavailable'));
  assert(workers[0].terminated); assert(!bridge.ready); assert.equal(events.worker_deadline, 1);
  workers[0].emit('message', {type: 'ready'}); assert(!bridge.ready);
  t.mock.timers.tick(9899); assert.equal(workers.length, 1);
  t.mock.timers.tick(1); await Promise.resolve(); assert.equal(workers.length, 2); assert(bridge.ready);
  bridge.stop(); t.mock.timers.tick(20_000); assert.equal(workers.length, 2);
});

test('startup timeout, startup failure and immediate exit settle and terminate', async t => {
  t.mock.timers.enable({apis: ['setTimeout', 'Date'], now: 100_000});
  for (const mode of ['hang', 'fail', 'exit']) {
    const worker = new FakeWorker(mode), events = counters();
    const bridge = new McpWorker('unused', config({mcpTimeout: 100}), events, () => worker);
    const pending = assert.rejects(bridge.start(true), /initialization failed/);
    await Promise.resolve(); t.mock.timers.tick(100); await pending;
    assert(worker.terminated); assert(!bridge.ready); if (mode === 'hang') assert.equal(events.worker_startup_timeout, 1);
    bridge.stop();
  }
});

test('disabled MCP still validates publication exports and safe real paths', async () => {
  const dir = await mkdtemp(path.join(tmpdir(), 'docs-validation-'));
  try {
    await cp('build', dir, {recursive: true}); await validatePublication(dir);
    const index = JSON.parse(await readFile(path.join(dir, 'agent-content/index.json')));
    const exported = path.join(dir, 'agent-content', index.documents[0].path);
    await rm(exported); await assert.rejects(start({config: config({mcpEnabled: false}), buildDir: dir, log() {}}));
    await symlink(path.resolve('package.json'), exported); await assert.rejects(validatePublication(dir));
    await rm(exported); await writeFile(exported, ''); await assert.rejects(validatePublication(dir));
    await writeFile(path.join(dir, 'agent-content/status.json'), '{}'); await assert.rejects(validatePublication(dir));
  } finally { await rm(dir, {recursive: true, force: true}); }
});

test('production Host/CORS and forwarded headers never establish trust or a new rate budget', async t => {
  const instance = await app(t, {staticBurst: 100, peerStaticBurst: 1});
  assert.equal((await get(instance.port, '/readyz', {headers: {Host: 'untrusted.example', 'X-Forwarded-Host': defaults.publicHost}})).status, 421);
  assert.equal((await get(instance.port, '/readyz', {headers: {Origin: 'https://untrusted.example'}})).status, 403);
  const allowed = await get(instance.port, '/readyz', {headers: {Origin: defaults.publicOrigin}});
  assert.equal(allowed.status, 200); assert.equal(allowed.headers['access-control-allow-origin'], defaults.publicOrigin); assert(!allowed.headers['access-control-allow-credentials']);
  assert.equal((await get(instance.port, '/favicon.ico', {headers: {'X-Forwarded-For': '198.51.100.1'}})).status, 200);
  const limited = await get(instance.port, '/favicon.ico', {headers: {'X-Forwarded-For': '198.51.100.2'}});
  assert.equal(limited.status, 429); assert(limited.headers['retry-after']);
  assert.equal((await get(instance.port)).status, 200); assert.equal((await get(instance.port, '/mcp')).status, 503);
});

test('slow headers, oversized headers and malformed framing close within deadline', async t => {
  const instance = await app(t, {headersTimeout: 100, bodyTimeout: 200});
  for (const [wire, expected] of [['GET /readyz HTTP/1.1\r\nHost: ', /408/], [`GET / HTTP/1.1\r\nHost: ${defaults.publicHost}\r\nX-Large: ${'x'.repeat(17 * 1024)}\r\n\r\n`, /431/], ['POST /mcp HTTP/1.1\r\nHost: x\r\nContent-Length: 1\r\nContent-Length: 2\r\n\r\n', /400/]]) {
    const socket = connect(instance.port, '127.0.0.1'); let output = ''; socket.on('data', data => {output += data;});
    socket.write(wire); await once(socket, 'close'); assert.match(output, expected);
  }
});

test('worker crash cancels pending requests while static pages and readiness remain responsive', async t => {
  let worker;
  const instance = await app(t, {mcpEnabled: true}, () => (worker = new FakeWorker()));
  const pending = get(instance.port, '/mcp', {method: 'POST', body: '{}'});
  while (!worker.lastRequest) await delay(5);
  worker.emit('error', Error('SECRET_EXCEPTION_CANARY'));
  assert.equal((await pending).status, 503); assert.equal((await get(instance.port)).status, 503);
  assert.equal((await get(instance.port, '/docs/getting-started')).status, 200);
  assert(!instance.logs.join('').includes('SECRET_EXCEPTION_CANARY'));
});

test('oversized responses preserve RPC identity; slow uploads receive 408; Expect rejects before continue', async t => {
  const instance = await app(t, {mcpEnabled: true, bodyTimeout: 150, headersTimeout: 100, mcpRequestBody: 100}, () => {
    const worker = new FakeWorker(); worker.onRequest = ({id}) => worker.emit('message', {type: 'response-too-large', id}); return worker;
  });
  const result = await get(instance.port, '/mcp', {method: 'POST', body: JSON.stringify({jsonrpc: '2.0', id: 'request-7', method: 'tools/call'})});
  assert.equal(JSON.parse(result.body).id, 'request-7'); assert.match(result.body, /specific document section/);
  const slow = connect(instance.port, '127.0.0.1'); let output = ''; slow.on('data', data => {output += data;});
  slow.write(`POST /mcp HTTP/1.1\r\nHost: ${defaults.publicHost}\r\nContent-Length: 10\r\n\r\nx`);
  await once(slow, 'close'); assert.match(output, /408/);
  const expecting = connect(instance.port, '127.0.0.1'); let rejection = ''; expecting.on('data', data => {rejection += data;});
  expecting.write(`POST /mcp HTTP/1.1\r\nHost: ${defaults.publicHost}\r\nExpect: 100-continue\r\nContent-Length: 101\r\n\r\n`);
  await once(expecting, 'close'); assert.match(rejection, /413/); assert(!rejection.includes('100 Continue'));
});

test('ordinary connection exhaustion leaves the health reserve usable', async t => {
  const instance = await app(t, {maxConnections: 8, healthReserve: 4, staticConcurrency: 4, mcpConcurrency: 4, mcpEnabled: true}, () => new FakeWorker());
  const sockets = [];
  t.after(() => { for (const socket of sockets) socket.destroy(); });
  for (let i = 0; i < 4; i++) {
    const socket = connect(instance.port, '127.0.0.1'); sockets.push(socket); await once(socket, 'connect');
    socket.write(`POST /mcp HTTP/1.1\r\nHost: ${defaults.publicHost}\r\nContent-Length: 100\r\n\r\nx`);
  }
  await delay(30);
  assert.equal((await get(instance.port)).status, 200);
  assert.equal((await get(instance.port, '/favicon.ico')).status, 503);
  for (const socket of sockets) socket.destroy();
});

test('worker stdout, stderr, exception and request canaries never appear in summaries', async t => {
  t.mock.timers.enable({apis: ['setInterval']});
  let worker;
  const instance = await app(t, {mcpEnabled: true}, () => (worker = new FakeWorker()));
  worker.stdout.write('SECRET_STDOUT_CANARY'); worker.stderr.write('SECRET_STDERR_CANARY');
  const pending = get(instance.port, '/mcp?SECRET_URL_CANARY', {method: 'POST', body: '{"query":"SECRET_QUERY_CANARY"}'});
  while (!worker.lastRequest) await delay(5);
  worker.emit('error', Error('SECRET_EXCEPTION_CANARY')); await pending;
  t.mock.timers.tick(60_000);
  assert(instance.logs.some(line => line.includes('operational_summary')));
  assert(!/SECRET_|query|exception/i.test(instance.logs.join('')));
});

test('slow readers lose their static capacity at the absolute write deadline', async t => {
  const dir = await mkdtemp(path.join(tmpdir(), 'docs-slow-reader-'));
  await cp('build', dir, {recursive: true}); await writeFile(path.join(dir, 'large.bin'), Buffer.alloc(8 * 1024 * 1024));
  const instance = await start({config: config({mcpEnabled: false, staticConcurrency: 1, responseTimeout: 100}), buildDir: dir, log() {}});
  const socket = connect(instance.server.address().port, '127.0.0.1');
  try {
    await once(socket, 'connect'); socket.pause();
    socket.write(`GET /large.bin HTTP/1.1\r\nHost: ${defaults.publicHost}\r\n\r\n`);
    await delay(300);
    assert.equal((await get(instance.server.address().port, '/favicon.ico')).status, 200);
  } finally { socket.destroy(); await instance.close(); await rm(dir, {recursive: true, force: true}); }
});

test('real worker thread hangs and crashes cannot block static serving or cancellation', async t => {
  for (const scenario of ['hang', 'crash']) {
    const instance = await app(t, {mcpEnabled: true, mcpTimeout: 300}, options => new Worker(new URL('./fixtures/fault-worker.mjs', import.meta.url), {...options, workerData: {...options.workerData, scenario}}));
    const pending = Array.from({length: 4}, () => get(instance.port, '/mcp', {method: 'POST', body: '{"query":"SECRET_BODY_CANARY"}'}));
    const started = performance.now();
    assert.equal((await get(instance.port, '/docs/getting-started')).status, 200);
    assert(performance.now() - started < 2000);
    const result = await Promise.all(pending); assert(result.every(response => response.status === 503));
    assert.equal((await get(instance.port)).status, 503);
    assert(!instance.logs.join('').includes('SECRET_'));
    await instance.close();
  }
});

test('real upstream response-size enforcement keeps section retrieval error bounded', async t => {
  const instance = await app(t, {mcpEnabled: true, mcpResponse: 512});
  const result = await get(instance.port, '/mcp', {method: 'POST', headers: {'Content-Type': 'application/json', Accept: 'application/json, text/event-stream'}, body: JSON.stringify({jsonrpc: '2.0', id: 42, method: 'tools/call', params: {name: 'docs_fetch', arguments: {url: '/docs/examples/conops-imaging/reference/application'}}})});
  assert.equal(result.status, 200); assert.equal(JSON.parse(result.body).id, 42); assert.match(result.body, /specific document section/); assert(Buffer.byteLength(result.body) <= 512);
});
