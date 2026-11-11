import http from 'node:http';
import {createReadStream} from 'node:fs';
import {realpath, stat, readFile} from 'node:fs/promises';
import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';
import {pipeline} from 'node:stream/promises';
import path from 'node:path';
import {Worker} from 'node:worker_threads';
import {isAllowedHost, isAllowedOrigin, readConfig} from './docs-server-config.mjs';

const types = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.json': 'application/json', '.py': 'text/plain; charset=utf-8', '.md': 'text/markdown; charset=utf-8', '.webmanifest': 'application/manifest+json', '.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif', '.ico': 'image/x-icon', '.woff': 'font/woff', '.woff2': 'font/woff2', '.ttf': 'font/ttf', '.txt': 'text/plain; charset=utf-8'};

function listen(server, port, host) { return new Promise((resolve, reject) => { server.once('error', reject); server.listen(port, host, () => { server.off('error', reject); resolve(); }); }); }
async function response(res, status, headers = {}, body = '') {
  if (res.destroyed) return;
  res.beginWrite?.();
  await new Promise(resolve => {
    res.once('finish', resolve); res.once('close', resolve);
    res.writeHead(status, headers); res.end(body);
  });
}
function cors(req, config, headers = {}) {
  return req.headers.origin && isAllowedOrigin(req.headers.origin, config) ? {...headers, 'Access-Control-Allow-Origin': req.headers.origin, Vary: 'Origin', 'Access-Control-Allow-Methods': 'POST, OPTIONS', 'Access-Control-Allow-Headers': 'Content-Type, Accept, MCP-Protocol-Version, MCP-Session-Id'} : headers;
}
function mcpTooLarge(body) {
  let id = null;
  try { const request = JSON.parse(body); if (typeof request.id === 'string' || typeof request.id === 'number') id = request.id; } catch {}
  return JSON.stringify({jsonrpc: '2.0', id, error: {code: -32001, message: 'MCP response exceeds the service limit; retrieve a specific document section instead.'}});
}

export class TokenBucket {
  constructor(rate, burst, now = Date.now()) { this.rate = rate; this.burst = burst; this.tokens = burst; this.updated = now; }
  consume(now) { this.tokens = Math.min(this.burst, this.tokens + (Math.max(0, now - this.updated) / 1000) * this.rate); this.updated = Math.max(now, this.updated); if (this.tokens >= 1) { this.tokens--; return 0; } return Math.max(1, Math.ceil((1 - this.tokens) / this.rate)); }
}
export class RateLimits {
  constructor(config) { this.config = config; this.aggregate = {mcp: new TokenBucket(config.mcpRate, config.mcpBurst), static: new TokenBucket(config.staticRate, config.staticBurst)}; this.peers = new Map(); }
  admit(kind, peer, now = Date.now()) {
    for (const [key, value] of this.peers) if (now - value.last > this.config.peerIdle) this.peers.delete(key);
    let entry = this.peers.get(peer);
    if (!entry) { if (this.peers.size >= this.config.peerLimit) return {capacity: true}; entry = {last: now, mcp: new TokenBucket(this.config.peerMcpRate, this.config.peerMcpBurst, now), static: new TokenBucket(this.config.peerStaticRate, this.config.peerStaticBurst, now)}; this.peers.set(peer, entry); }
    entry.last = now;
    const retry = Math.max(this.aggregate[kind].consume(now), entry[kind].consume(now));
    return retry ? {retry} : {};
  }
}

export class McpWorker {
  constructor(privateRoot, config, events, factory = options => new Worker(new URL('./mcp-worker.mjs', import.meta.url), options), state = () => {}) { this.privateRoot = privateRoot; this.config = config; this.events = events; this.factory = factory; this.state = state; this.worker = undefined; this.ready = false; this.pending = new Map(); this.sequence = 0; this.lastStart = 0; this.restartTimer = undefined; this.stopped = false; }
  async start(required = false) {
    if (this.stopped) return false;
    if (this.worker) return this.ready;
    this.lastStart = Date.now();
    const initialized = await new Promise(resolve => {
      const worker = this.worker = this.factory({workerData: {privateRoot: this.privateRoot, responseMaximum: this.config.mcpResponse, timeout: this.config.mcpTimeout, startupTimeout: this.config.mcpTimeout}, stdout: true, stderr: true});
      let settled = false;
      const finish = value => { if (settled) return; settled = true; clearTimeout(timer); resolve(value); };
      const timer = setTimeout(() => { this.fail(worker, 'startup_timeout'); finish(false); }, this.config.mcpTimeout); timer.unref();
      worker.stdout.on('data', () => this.events.worker_output++); worker.stderr.on('data', () => this.events.worker_output++);
      worker.on('message', message => {
        if (this.worker !== worker || this.stopped) return;
        if (message.type === 'ready') { this.ready = true; this.events.worker_ready++; this.state('ready'); finish(true); return; }
        if (message.type === 'startup-failed') { this.events.worker_failed++; finish(false); this.fail(worker, 'exit'); return; }
        if (message.type === 'deadline') { this.fail(worker, 'deadline'); return; }
        const pending = this.pending.get(message.id); if (!pending) return;
        this.pending.delete(message.id); clearTimeout(pending.timer); pending.resolve(message);
      });
      worker.on('error', () => { this.events.worker_failed++; finish(false); this.fail(worker, 'exit'); });
      worker.on('exit', () => { finish(false); if (this.worker === worker) this.fail(worker, 'exit'); });
    });
    if (!initialized && required) throw new Error('MCP worker initialization failed');
    return initialized;
  }
  fail(worker, category) {
    if (!worker || this.worker !== worker) return;
    this.worker = undefined; this.ready = false;
    for (const [, pending] of this.pending) { clearTimeout(pending.timer); pending.resolve({type: 'unavailable'}); }
    this.pending.clear(); this.events[`worker_${category}`]++;
    this.state(category);
    worker.terminate().catch(() => {});
    if (this.stopped || this.restartTimer) return;
    const wait = Math.max(0, 10_000 - (Date.now() - this.lastStart));
    this.restartTimer = setTimeout(() => { this.restartTimer = undefined; this.start().catch(() => {}); }, wait); this.restartTimer.unref();
  }
  request(request) {
    if (!this.ready || !this.worker) return Promise.resolve({type: 'unavailable'});
    const id = ++this.sequence;
    return new Promise(resolve => {
      const timer = setTimeout(() => { if (!this.pending.delete(id)) return; resolve({type: 'unavailable'}); this.fail(this.worker, 'deadline'); }, this.config.mcpTimeout); timer.unref();
      this.pending.set(id, {resolve, timer});
      try { this.worker.postMessage({id, ...request}); } catch { this.fail(this.worker, 'exit'); }
    });
  }
  stop() {
    this.stopped = true; clearTimeout(this.restartTimer);
    const worker = this.worker; this.worker = undefined; this.ready = false;
    for (const [, pending] of this.pending) { clearTimeout(pending.timer); pending.resolve({type: 'unavailable'}); }
    this.pending.clear(); worker?.terminate().catch(() => {});
  }
}

async function readBody(req, maximum, timeout) {
  const chunks = []; let size = 0;
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => { req.pause(); reject(Object.assign(new Error('timeout'), {code: 'TIMEOUT'})); }, timeout); timer.unref();
    req.on('data', chunk => { size += chunk.length; if (size > maximum) { clearTimeout(timer); req.pause(); reject(Object.assign(new Error('too large'), {code: 'TOO_LARGE'})); } else chunks.push(chunk); });
    req.on('end', () => { clearTimeout(timer); resolve(Buffer.concat(chunks)); });
    req.on('aborted', () => { clearTimeout(timer); reject(Object.assign(new Error('aborted'), {code: 'ABORTED'})); });
    req.on('error', error => { clearTimeout(timer); reject(error); });
  });
}
async function staticFile(root, privateRoot, pathname) {
  const target = path.resolve(root, '.' + pathname); let file;
  if (target.startsWith(root + path.sep) && target !== privateRoot && !target.startsWith(privateRoot + path.sep)) {
    for (const candidate of [target, target + '.html', path.join(target, 'index.html')]) {
      let resolved; try { resolved = await realpath(candidate); } catch (error) { if (['ENOENT', 'ENOTDIR'].includes(error.code)) continue; throw error; }
      if (!resolved.startsWith(root + path.sep) || resolved === privateRoot || resolved.startsWith(privateRoot + path.sep)) continue;
      const info = await stat(resolved); if (info.isFile()) { file = {path: resolved, size: info.size}; break; }
    }
  }
  if (file) return {status: 200, file};
  const fallback = await realpath(path.join(root, '404.html'));
  if (!fallback.startsWith(root + path.sep) || fallback.startsWith(privateRoot + path.sep)) throw new Error('Invalid 404 page');
  return {status: 404, file: {path: fallback, size: (await stat(fallback)).size}};
}

export async function validatePublication(root) {
  async function safeFile(relative) {
    assert(typeof relative === 'string' && relative && !path.isAbsolute(relative) && !relative.includes('\\') && !relative.split('/').some(part => !part || part === '.' || part === '..'));
    const resolved = await realpath(path.join(root, relative));
    assert(resolved.startsWith(root + path.sep) && !resolved.startsWith(path.join(root, 'mcp') + path.sep));
    assert((await stat(resolved)).isFile());
    return resolved;
  }
  const json = async relative => JSON.parse(await readFile(await safeFile(relative), 'utf8'));
  await safeFile('404.html');
  const index = await json('agent-content/index.json');
  const status = await json('agent-content/status.json');
  assert.equal(index.version, 1); assert.equal(status.schemaVersion, 1);
  assert(/^[a-f0-9]{40}$/.test(index.documentationRevision));
  assert(/^[a-f0-9]{40}$/.test(status.supportedCliRevision));
  assert.equal(index.documentationRevision, status.documentationRevision);
  assert(['verified', 'unverified'].includes(status.publicationVerification));
  assert.equal(index.publicationVerification, status.publicationVerification);
  assert.equal(index.statusPath, '/agent-content/status.json');
  assert(Array.isArray(index.documents) && index.documents.length > 0);
  const ids = new Set(), routes = new Set(), paths = new Set();
  for (const entry of index.documents) {
    assert(typeof entry.title === 'string' && entry.title.trim());
    assert(typeof entry.id === 'string' && !ids.has(entry.id)); ids.add(entry.id);
    assert(typeof entry.websitePath === 'string' && entry.websitePath.startsWith('/docs/') && !/[?#%]/.test(entry.websitePath));
    assert(!routes.has(entry.websitePath)); routes.add(entry.websitePath);
    assert.equal(entry.path, `pages/${entry.id}.md`);
    assert(!paths.has(entry.path)); paths.add(entry.path);
    assert((await readFile(await safeFile(`agent-content/${entry.path}`), 'utf8')).trim());
    await safeFile(entry.websitePath.slice(1).replace(/\/$/, '') + '.html');
  }
}

export async function start({config = readConfig(), buildDir = process.env.DOCS_BUILD_DIR || 'build', workerFactory, log = line => console.log(line)} = {}) {
  const root = await realpath(buildDir); const privateRoot = path.join(root, 'mcp');
  await validatePublication(root);
  const events = Object.seal({requests: 0, rejected_host: 0, rejected_origin: 0, rejected_rate: 0, rejected_capacity: 0, rejected_body: 0, worker_ready: 0, worker_failed: 0, worker_exit: 0, worker_startup_timeout: 0, worker_deadline: 0, worker_output: 0});
  const mcp = new McpWorker(privateRoot, config, events, workerFactory, category => log(JSON.stringify({event: 'worker_state', category})));
  try { if (config.mcpEnabled) await mcp.start(true); } catch (error) { mcp.stop(); throw error; }
  const limits = new RateLimits(config); let draining = false; let mcpActive = 0; let staticActive = 0;
  const ordinary = new Set(), sockets = new Set();
  const handle = async (req, res, expectContinue = false) => {
    events.requests++;
    clearTimeout(req.socket.headerDeadline);
    req.socket.headerDeadline = undefined;
    req.socket.activeRequests = (req.socket.activeRequests || 0) + 1;
    let writeTimer, completed = false;
    const finished = () => {
      if (completed) return; completed = true; clearTimeout(writeTimer);
      req.socket.activeRequests--;
    };
    res.once('finish', finished); res.once('close', finished);
    res.beginWrite = () => { if (!writeTimer) { writeTimer = setTimeout(() => res.destroy(), config.responseTimeout); writeTimer.unref(); } };
    try {
      const hosts = req.rawHeaders.filter((value, index) => index % 2 === 0 && value.toLowerCase() === 'host');
      const origins = req.rawHeaders.filter((value, index) => index % 2 === 0 && value.toLowerCase() === 'origin');
      if (hosts.length !== 1 || origins.length > 1) { await response(res, 400, {Connection: 'close'}); return; }
      if (!isAllowedHost(req.headers.host, config)) { events.rejected_host++; await response(res, 421, {Connection: 'close'}); return; }
      if (!isAllowedOrigin(req.headers.origin, config)) { events.rejected_origin++; await response(res, 403, {Connection: 'close'}); return; }
      let pathname; try { const raw = req.url.split('?')[0]; if (!raw.startsWith('/') || raw.startsWith('//')) throw Error(); pathname = decodeURIComponent(raw); if (pathname.includes('\\') || pathname.includes('\0') || pathname.split('/').some(part => part === '..' || part === '.')) throw Error(); } catch { await response(res, 400, cors(req, config, {Connection: 'close'})); return; }
      const isMcp = pathname === '/mcp' || pathname === '/mcp/';
      if (pathname === '/healthz' || pathname === '/readyz') { if (!['GET', 'HEAD'].includes(req.method)) { await response(res, 405, cors(req, config, {Allow: 'GET, HEAD'})); return; } const ready = !draining && (!config.mcpEnabled || mcp.ready); await response(res, ready ? 200 : 503, cors(req, config, {'Content-Type': 'text/plain; charset=utf-8', 'Content-Length': 2}), req.method === 'HEAD' ? '' : 'ok'); return; }
      if (!ordinary.has(req.socket)) {
        if (ordinary.size >= config.maxConnections - config.healthReserve) { events.rejected_capacity++; server.closeIdleConnections(); await response(res, 503, cors(req, config, {Connection: 'close', 'Retry-After': '1'})); return; }
        ordinary.add(req.socket);
      }
      if (isMcp && (!config.mcpEnabled || draining || !mcp.ready)) { events.rejected_capacity++; await response(res, 503, cors(req, config, {Connection: 'close', 'Retry-After': '1'})); return; }
      const admission = limits.admit(isMcp ? 'mcp' : 'static', req.socket.remoteAddress || 'unknown');
      if (admission.capacity) { events.rejected_capacity++; await response(res, 503, cors(req, config, {Connection: 'close', 'Retry-After': '1'})); return; }
      if (admission.retry) { events.rejected_rate++; await response(res, 429, cors(req, config, {Connection: 'close', 'Retry-After': String(admission.retry)})); return; }
      if (isMcp) {
        if (!config.mcpEnabled || draining || !mcp.ready || mcpActive >= config.mcpConcurrency) { events.rejected_capacity++; await response(res, 503, cors(req, config, {Connection: 'close', 'Retry-After': '1'})); return; }
        const declared = Number(req.headers['content-length']); if (Number.isFinite(declared) && declared > config.mcpRequestBody) { events.rejected_body++; req.pause(); await response(res, 413, cors(req, config, {Connection: 'close'})); return; }
        mcpActive++;
        try {
          if (!['GET', 'POST', 'OPTIONS'].includes(req.method)) { await response(res, 405, cors(req, config, {Allow: 'GET, POST, OPTIONS', Connection: 'close'})); return; }
          if (expectContinue) res.writeContinue();
          const body = await readBody(req, config.mcpRequestBody, config.bodyTimeout); const headers = {};
          for (const name of ['content-type', 'accept', 'mcp-protocol-version', 'mcp-session-id', 'last-event-id']) if (req.headers[name]) headers[name] = req.headers[name];
          const result = await mcp.request({method: req.method, headers, body});
          if (result.type === 'response-too-large') {
            const error = mcpTooLarge(body);
            if (Buffer.byteLength(error) > config.mcpResponse) await response(res, 413, cors(req, config));
            else await response(res, 200, cors(req, config, {'Content-Type': 'application/json'}), error);
          }
          else if (result.type === 'response') await response(res, result.status, cors(req, config, result.headers), result.body);
          else await response(res, 503, cors(req, config, {'Retry-After': '1'}));
        } catch (error) { if (!res.headersSent && error.code === 'TOO_LARGE') { events.rejected_body++; await response(res, 413, cors(req, config, {Connection: 'close'})); } else if (!res.headersSent) await response(res, error.code === 'TIMEOUT' ? 408 : 400, cors(req, config, {Connection: 'close'})); } finally { mcpActive--; }
        return;
      }
      if (!['GET', 'HEAD'].includes(req.method)) { await response(res, 405, cors(req, config, {Allow: 'GET, HEAD', Connection: 'close'})); return; }
      if (staticActive >= config.staticConcurrency) { events.rejected_capacity++; await response(res, 503, cors(req, config, {'Retry-After': '1'})); return; }
      staticActive++;
      try {
        if (['/', '/docs', '/docs/'].includes(pathname)) { await response(res, 302, cors(req, config, {Location: pathname === '/' ? '/docs' : '/docs/getting-started'})); return; }
        const result = await staticFile(root, privateRoot, pathname); if (result.file.size > config.staticResponse) { await response(res, 503, cors(req, config, {'Retry-After': '1'})); return; }
        res.beginWrite();
        res.writeHead(result.status, cors(req, config, {'Content-Type': types[path.extname(result.file.path)] || 'application/octet-stream', 'Content-Length': result.file.size, 'X-Content-Type-Options': 'nosniff'}));
        if (req.method === 'HEAD') await new Promise(resolve => { res.once('finish', resolve); res.once('close', resolve); res.end(); }); else await pipeline(createReadStream(result.file.path), res);
      } finally { staticActive--; }
    } catch { if (!res.headersSent) await response(res, 500, {Connection: 'close'}); else res.destroy(); }
  };
  const server = http.createServer({maxHeaderSize: config.requestHeaders}, handle);
  server.on('checkContinue', (req, res) => handle(req, res, true));
  server.on('connection', socket => {
    sockets.add(socket);
    const arm = () => { socket.headerDeadline = setTimeout(() => { if (!socket.activeRequests) socket.end('HTTP/1.1 408 Request Timeout\r\nConnection: close\r\nContent-Length: 0\r\n\r\n'); }, config.headersTimeout); socket.headerDeadline.unref(); };
    arm();
    socket.on('data', () => { if (!socket.activeRequests && !socket.headerDeadline) arm(); });
    socket.on('close', () => { clearTimeout(socket.headerDeadline); ordinary.delete(socket); sockets.delete(socket); });
  });
  server.headersTimeout = config.headersTimeout; server.requestTimeout = config.bodyTimeout; server.keepAliveTimeout = config.keepAliveTimeout; server.maxConnections = config.maxConnections;
  server.on('clientError', (error, socket) => socket.end(`HTTP/1.1 ${error.code === 'HPE_HEADER_OVERFLOW' ? '431 Request Header Fields Too Large' : '400 Bad Request'}\r\nConnection: close\r\n\r\n`));
  const summary = setInterval(() => { log(JSON.stringify({event: 'operational_summary', ...events})); for (const key of Object.keys(events)) events[key] = 0; }, 60_000); summary.unref();
  try { await listen(server, config.port, '0.0.0.0'); } catch (error) { clearInterval(summary); mcp.stop(); throw error; }
  log(JSON.stringify({event: 'ready', mcp: config.mcpEnabled ? 'enabled' : 'disabled', port: server.address().port}));
  let closing;
  function close() {
    if (closing) return closing;
    draining = true; mcp.stop(); clearInterval(summary);
    closing = new Promise(resolve => {
      const deadline = setTimeout(() => { for (const socket of sockets) socket.destroy(); }, config.shutdownTimeout); deadline.unref();
      server.close(() => { clearTimeout(deadline); resolve(); }); server.closeIdleConnections();
    });
    return closing;
  }
  return {server, mcp, close, events};
}
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  start().then(app => { const shutdown = () => { app.close().catch(() => { process.exitCode = 1; }); }; process.once('SIGTERM', shutdown); process.once('SIGINT', shutdown); }).catch(() => { console.error(JSON.stringify({event: 'startup_failed', category: 'configuration_or_artifact'})); process.exitCode = 1; });
}
