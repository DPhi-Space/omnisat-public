import http from 'node:http';
import {createReadStream} from 'node:fs';
import {realpath, stat} from 'node:fs/promises';
import {pipeline} from 'node:stream/promises';
import path from 'node:path';
import {Worker} from 'node:worker_threads';
import {isAllowedHost, isAllowedOrigin, readConfig} from './docs-server-config.mjs';

const types = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.json': 'application/json', '.py': 'text/plain; charset=utf-8', '.md': 'text/markdown; charset=utf-8', '.webmanifest': 'application/manifest+json', '.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif', '.ico': 'image/x-icon', '.woff': 'font/woff', '.woff2': 'font/woff2', '.ttf': 'font/ttf', '.txt': 'text/plain; charset=utf-8'};

function listen(server, port, host) { return new Promise((resolve, reject) => { server.once('error', reject); server.listen(port, host, () => { server.off('error', reject); resolve(); }); }); }
function response(res, status, headers = {}, body = '') { res.writeHead(status, headers); res.end(body); }
function cors(req, config, headers = {}) {
  return req.headers.origin && isAllowedOrigin(req.headers.origin, config) ? {...headers, 'Access-Control-Allow-Origin': req.headers.origin, Vary: 'Origin', 'Access-Control-Allow-Methods': 'POST, OPTIONS', 'Access-Control-Allow-Headers': 'Content-Type, Accept, MCP-Protocol-Version, MCP-Session-Id'} : headers;
}
function mcpTooLarge() { return JSON.stringify({jsonrpc: '2.0', id: null, error: {code: -32001, message: 'MCP response exceeds the service limit; retrieve a specific document section instead.'}}); }

class TokenBucket {
  constructor(rate, burst) { this.rate = rate; this.burst = burst; this.tokens = burst; this.updated = Date.now(); }
  consume(now) { this.tokens = Math.min(this.burst, this.tokens + ((now - this.updated) / 1000) * this.rate); this.updated = now; if (this.tokens >= 1) { this.tokens--; return 0; } return Math.max(1, Math.ceil((1 - this.tokens) / this.rate)); }
}
class RateLimits {
  constructor(config) { this.config = config; this.aggregate = {mcp: new TokenBucket(config.mcpRate, config.mcpBurst), static: new TokenBucket(config.staticRate, config.staticBurst)}; this.peers = new Map(); }
  admit(kind, peer) {
    const now = Date.now();
    for (const [key, value] of this.peers) if (now - value.last > this.config.peerIdle) this.peers.delete(key);
    let entry = this.peers.get(peer);
    if (!entry) { if (this.peers.size >= this.config.peerLimit) return {capacity: true}; entry = {last: now, mcp: new TokenBucket(this.config.peerMcpRate, this.config.peerMcpBurst), static: new TokenBucket(this.config.peerStaticRate, this.config.peerStaticBurst)}; this.peers.set(peer, entry); }
    entry.last = now;
    const retry = Math.max(this.aggregate[kind].consume(now), entry[kind].consume(now));
    return retry ? {retry} : {};
  }
}

class McpWorker {
  constructor(privateRoot, config, events) { this.privateRoot = privateRoot; this.config = config; this.events = events; this.worker = undefined; this.ready = false; this.pending = new Map(); this.sequence = 0; this.lastStart = 0; this.restartTimer = undefined; this.stopped = false; }
  async start(required = false) {
    if (this.stopped) return false;
    if (this.worker) return this.ready;
    this.lastStart = Date.now();
    const initialized = await new Promise(resolve => {
      const worker = this.worker = new Worker(new URL('./mcp-worker.mjs', import.meta.url), {workerData: {privateRoot: this.privateRoot, responseMaximum: this.config.mcpResponse, timeout: this.config.mcpTimeout, startupTimeout: this.config.mcpTimeout}, stdout: true, stderr: true});
      const finish = value => { clearTimeout(timer); resolve(value); };
      const timer = setTimeout(() => { this.fail(worker, 'startup_timeout'); finish(false); }, this.config.mcpTimeout); timer.unref();
      worker.stdout.on('data', () => this.events.worker_output++); worker.stderr.on('data', () => this.events.worker_output++);
      worker.on('message', message => {
        if (message.type === 'ready') { this.ready = true; this.events.worker_ready++; finish(true); return; }
        if (message.type === 'startup-failed') { this.events.worker_failed++; finish(false); return; }
        const pending = this.pending.get(message.id); if (!pending) return;
        this.pending.delete(message.id); clearTimeout(pending.timer); pending.resolve(message);
      });
      worker.on('error', () => this.events.worker_failed++);
      worker.on('exit', () => { if (this.worker === worker) this.fail(worker, 'exit'); });
    });
    if (!initialized && required) throw new Error('MCP worker initialization failed');
    return initialized;
  }
  fail(worker, category) {
    if (!worker || this.worker !== worker) return;
    this.worker = undefined; this.ready = false;
    for (const [, pending] of this.pending) { clearTimeout(pending.timer); pending.resolve({type: 'unavailable'}); }
    this.pending.clear(); this.events[`worker_${category}`]++;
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
      this.pending.set(id, {resolve, timer}); this.worker.postMessage({id, ...request});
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
    const timer = setTimeout(() => { req.destroy(); reject(Object.assign(new Error('timeout'), {code: 'TIMEOUT'})); }, timeout); timer.unref();
    req.on('data', chunk => { size += chunk.length; if (size > maximum) { clearTimeout(timer); req.destroy(); reject(Object.assign(new Error('too large'), {code: 'TOO_LARGE'})); } else chunks.push(chunk); });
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

async function start() {
  const config = readConfig();
  const root = await realpath(process.env.DOCS_BUILD_DIR || 'build'); const privateRoot = path.join(root, 'mcp');
  if (!(await stat(path.join(root, '404.html'))).isFile()) throw new Error('Invalid publication');
  const events = Object.seal({requests: 0, rejected_host: 0, rejected_origin: 0, rejected_rate: 0, rejected_capacity: 0, rejected_body: 0, worker_ready: 0, worker_failed: 0, worker_exit: 0, worker_deadline: 0, worker_output: 0});
  const mcp = new McpWorker(privateRoot, config, events); if (config.mcpEnabled) await mcp.start(true);
  const limits = new RateLimits(config); let draining = false; let mcpActive = 0; let staticActive = 0;
  const server = http.createServer({maxHeaderSize: config.requestHeaders}, async (req, res) => {
    events.requests++;
    try {
      res.setTimeout(config.responseTimeout, () => res.destroy());
      if (!isAllowedHost(req.headers.host, config)) { events.rejected_host++; response(res, 421); return; }
      if (!isAllowedOrigin(req.headers.origin, config)) { events.rejected_origin++; response(res, 403); return; }
      let pathname; try { const raw = req.url.split('?')[0]; if (!raw.startsWith('/') || raw.startsWith('//')) throw Error(); pathname = decodeURIComponent(raw); if (pathname.includes('\\') || pathname.includes('\0') || pathname.split('/').some(part => part === '..' || part === '.')) throw Error(); } catch { response(res, 400, cors(req, config)); return; }
      const isMcp = pathname === '/mcp' || pathname === '/mcp/';
      if (pathname === '/healthz' || pathname === '/readyz') { if (!['GET', 'HEAD'].includes(req.method)) { response(res, 405, cors(req, config, {Allow: 'GET, HEAD'})); return; } const ready = !draining && (!config.mcpEnabled || mcp.ready); response(res, ready ? 200 : 503, cors(req, config, {'Content-Type': 'text/plain; charset=utf-8', 'Content-Length': 2}), req.method === 'HEAD' ? '' : 'ok'); return; }
      const admission = limits.admit(isMcp ? 'mcp' : 'static', req.socket.remoteAddress || 'unknown');
      if (admission.capacity) { events.rejected_capacity++; response(res, 503, cors(req, config, {'Retry-After': '1'})); return; }
      if (admission.retry) { events.rejected_rate++; response(res, 429, cors(req, config, {'Retry-After': String(admission.retry)})); return; }
      if (isMcp) {
        if (!config.mcpEnabled || draining || !mcp.ready || mcpActive >= config.mcpConcurrency) { events.rejected_capacity++; response(res, 503, cors(req, config, {'Retry-After': '1'})); return; }
        const declared = Number(req.headers['content-length']); if (Number.isFinite(declared) && declared > config.mcpRequestBody) { events.rejected_body++; response(res, 413, cors(req, config)); req.destroy(); return; }
        mcpActive++;
        try {
          const body = await readBody(req, config.mcpRequestBody, config.bodyTimeout); const headers = {};
          for (const name of ['content-type', 'accept', 'mcp-protocol-version', 'mcp-session-id', 'last-event-id']) if (req.headers[name]) headers[name] = req.headers[name];
          const result = await mcp.request({method: req.method, headers, body});
          if (result.type === 'response-too-large') response(res, 200, cors(req, config, {'Content-Type': 'application/json'}), mcpTooLarge());
          else if (result.type === 'response') response(res, result.status, cors(req, config, result.headers), result.body);
          else response(res, 503, cors(req, config, {'Retry-After': '1'}));
        } catch (error) { if (!res.headersSent && error.code === 'TOO_LARGE') { events.rejected_body++; response(res, 413, cors(req, config)); } else if (!res.headersSent) response(res, 400, cors(req, config)); } finally { mcpActive--; }
        return;
      }
      if (!['GET', 'HEAD'].includes(req.method)) { response(res, 405, cors(req, config, {Allow: 'GET, HEAD'})); return; }
      if (staticActive >= config.staticConcurrency) { events.rejected_capacity++; response(res, 503, cors(req, config, {'Retry-After': '1'})); return; }
      staticActive++;
      try {
        if (['/', '/docs', '/docs/'].includes(pathname)) { response(res, 302, cors(req, config, {Location: pathname === '/' ? '/docs' : '/docs/getting-started'})); return; }
        const result = await staticFile(root, privateRoot, pathname); if (result.file.size > config.staticResponse) { response(res, 503, cors(req, config, {'Retry-After': '1'})); return; }
        const timer = setTimeout(() => res.destroy(), config.responseTimeout); timer.unref();
        res.writeHead(result.status, cors(req, config, {'Content-Type': types[path.extname(result.file.path)] || 'application/octet-stream', 'Content-Length': result.file.size, 'X-Content-Type-Options': 'nosniff'}));
        if (req.method === 'HEAD') res.end(); else await pipeline(createReadStream(result.file.path), res); clearTimeout(timer);
      } finally { staticActive--; }
    } catch { if (!res.headersSent) response(res, 500); else res.destroy(); }
  });
  server.headersTimeout = config.headersTimeout; server.requestTimeout = config.bodyTimeout; server.keepAliveTimeout = config.keepAliveTimeout; server.maxConnections = config.maxConnections;
  server.on('clientError', (error, socket) => socket.end(`HTTP/1.1 ${error.code === 'HPE_HEADER_OVERFLOW' ? '431 Request Header Fields Too Large' : '400 Bad Request'}\r\nConnection: close\r\n\r\n`));
  const summary = setInterval(() => { console.log(JSON.stringify({event: 'operational_summary', ...events})); for (const key of Object.keys(events)) events[key] = 0; }, 60_000); summary.unref();
  await listen(server, Number(process.env.PORT || 8080), '0.0.0.0'); console.log(JSON.stringify({event: 'ready', mcp: config.mcpEnabled ? 'enabled' : 'disabled', port: server.address().port}));
  function shutdown() { if (draining) return; draining = true; mcp.stop(); clearInterval(summary); const deadline = setTimeout(() => { server.closeAllConnections(); process.exit(1); }, config.shutdownTimeout); deadline.unref(); server.close(() => { clearTimeout(deadline); process.exitCode = 0; }); server.closeIdleConnections(); }
  process.on('SIGTERM', shutdown); process.on('SIGINT', shutdown);
}
start().catch(() => { console.error(JSON.stringify({event: 'startup_failed', category: 'configuration_or_artifact'})); process.exitCode = 1; });
