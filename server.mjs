import http from 'node:http';
import {createReadStream} from 'node:fs';
import {realpath, stat} from 'node:fs/promises';
import {pipeline} from 'node:stream/promises';
import path from 'node:path';
import {createNodeHandler, readArtifactBundle} from 'docusaurus-plugin-mcp-server/adapters/node';

const types = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8', '.json': 'application/json',
  '.md': 'text/markdown; charset=utf-8', '.webmanifest': 'application/manifest+json',
  '.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg', '.gif': 'image/gif', '.ico': 'image/x-icon', '.webp': 'image/webp',
  '.woff': 'font/woff', '.woff2': 'font/woff2', '.ttf': 'font/ttf', '.txt': 'text/plain; charset=utf-8',
};

function listen(server, port, host) {
  return new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(port, host, () => {server.off('error', reject); resolve();});
  });
}

async function start() {
  const root = await realpath(process.env.DOCS_BUILD_DIR || 'build');
  const privateRoot = path.join(root, 'mcp');
  const artifacts = await readArtifactBundle(privateRoot);
  const mcp = createNodeHandler({artifacts});
  // Initialize the actual handler, including its search provider, before public binding.
  const warm = http.createServer(mcp);
  await listen(warm, 0, '127.0.0.1');
  try {
    const response = await fetch(`http://127.0.0.1:${warm.address().port}/mcp`, {
      signal: AbortSignal.timeout(15000),
    });
    if (!response.ok || !(await response.json()).initialized) throw Error('MCP initialization failed');
  } finally {
    warm.closeAllConnections();
    await new Promise(resolve => warm.close(resolve));
  }
  let draining = false;
  const server = http.createServer(async (req, res) => {
    try {
      // Validate before WHATWG URL normalization can erase dot segments.
      let pathname;
      try {
        const raw = req.url.split('?')[0];
        if (!raw.startsWith('/') || raw.startsWith('//')) throw Error('Invalid request target');
        pathname = decodeURIComponent(raw);
        if (pathname.includes('\\') || pathname.includes('\0') || pathname.split('/').some(p => p === '..' || p === '.')) {
          throw Error('Invalid path');
        }
      } catch {
        res.writeHead(400); res.end(); return;
      }
      if (pathname === '/mcp' || pathname === '/mcp/') return await mcp(req, res);
      if (!['GET', 'HEAD'].includes(req.method)) {
        res.writeHead(405, {Allow: 'GET, HEAD'}); res.end(); return;
      }
      if (pathname === '/healthz' || pathname === '/readyz') {
        res.writeHead(draining ? 503 : 200, {'Content-Type': 'text/plain; charset=utf-8', 'Content-Length': 2});
        res.end(req.method === 'HEAD' ? undefined : 'ok'); return;
      }
      if (pathname === '/') {
        res.writeHead(204, {'Cache-Control': 'no-store'});
        res.end(); return;
      }
      if (pathname === '/docs/') {
        res.writeHead(308, {Location: '/docs'});
        res.end(); return;
      }
      const target = path.resolve(root, '.' + pathname);
      let file;
      if (target.startsWith(root + path.sep) && target !== privateRoot && !target.startsWith(privateRoot + path.sep)) {
        for (const candidate of [target, target + '.html', path.join(target, 'index.html')]) {
          let resolved;
          try {resolved = await realpath(candidate);} catch (error) {
            if (['ENOENT', 'ENOTDIR'].includes(error.code)) continue;
            throw error;
          }
          if (!resolved.startsWith(root + path.sep) || resolved === privateRoot || resolved.startsWith(privateRoot + path.sep)) continue;
          const info = await stat(resolved);
          if (info.isFile()) {file = {path: resolved, size: info.size}; break;}
        }
      }
      const status = file ? 200 : 404;
      if (!file) {
        const fallback = await realpath(path.join(root, '404.html'));
        if (!fallback.startsWith(root + path.sep) || fallback.startsWith(privateRoot + path.sep)) throw Error('Invalid 404 page');
        file = {path: fallback, size: (await stat(fallback)).size};
      }
      res.writeHead(status, {
        'Content-Type': types[path.extname(file.path)] || 'application/octet-stream',
        'Content-Length': file.size,
        'X-Content-Type-Options': 'nosniff',
      });
      if (req.method === 'HEAD') res.end();
      else await pipeline(createReadStream(file.path), res);
    } catch (error) {
      if (!res.headersSent) {res.writeHead(500); res.end('Internal server error');}
      else res.destroy();
      if (error.code !== 'ERR_STREAM_PREMATURE_CLOSE') console.error('Documentation request failed');
    }
  });
  server.requestTimeout = 30000;
  server.headersTimeout = 15000;
  server.keepAliveTimeout = 5000;
  server.maxConnections = 64;
  await listen(server, Number(process.env.PORT || 8080), '0.0.0.0');
  console.log(JSON.stringify({event: 'ready', port: server.address().port}));
  function shutdown() {
    if (draining) return;
    draining = true;
    const deadline = setTimeout(() => {server.closeAllConnections(); process.exit(1);}, 10000);
    deadline.unref();
    server.close(() => clearTimeout(deadline));
    server.closeIdleConnections();
  }
  process.on('SIGTERM', shutdown);
  process.on('SIGINT', shutdown);
}

start().catch(error => {
  console.error(`Documentation startup failed: ${error.message}`);
  process.exitCode = 1;
});
