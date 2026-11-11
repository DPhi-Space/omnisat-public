import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {once} from 'node:events';
import {request as httpRequest} from 'node:http';
import {readFile} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';

// External container tests connect through their network alias while validating
// exactly the production authority. Native fetch may overwrite a supplied Host.
async function fetch(input, options = {}) {
  if (!process.env.DOCS_TEST_HOST) return globalThis.fetch(input, options);
  const url = new URL(input);
  return new Promise((resolve, reject) => {
    const request = httpRequest(url, {method: options.method || 'GET', headers: {Host: process.env.DOCS_TEST_HOST, ...options.headers}, signal: options.signal}, incoming => {
      const chunks = [];
      incoming.on('data', chunk => chunks.push(chunk)); incoming.on('error', reject);
      incoming.on('end', async () => {
        if ([301, 302, 303, 307, 308].includes(incoming.statusCode) && options.redirect !== 'manual') {
          try { resolve(await fetch(new URL(incoming.headers.location, url), {...options, redirect: 'manual'})); } catch (error) { reject(error); }
          return;
        }
        resolve(new Response([204, 205, 304].includes(incoming.statusCode) || options.method === 'HEAD' ? null : Buffer.concat(chunks), {status: incoming.statusCode, headers: incoming.headers}));
      });
    });
    request.on('error', reject); request.end(options.body);
  });
}

export async function rpc(origin, method, params = {}, protocolVersion = '2025-03-26') {
  const response = await fetch(`${origin}/mcp`, {
    method: 'POST', signal: AbortSignal.timeout(15000),
    headers: {'Content-Type': 'application/json', Accept: 'application/json, text/event-stream', 'MCP-Protocol-Version': protocolVersion},
    body: JSON.stringify({jsonrpc: '2.0', id: 1, method, params}),
  });
  assert.equal(response.status, 200, `${method}: ${await response.clone().text()}`);
  return response.json();
}

function rawRequest(origin, pathname, headers) {
  return new Promise((resolve, reject) => {
    const url = new URL(pathname, origin);
    const request = httpRequest(url, {agent: false, headers: {...(process.env.DOCS_TEST_HOST ? {Host: process.env.DOCS_TEST_HOST} : {}), ...headers}}, response => { response.resume(); response.on('end', () => resolve(response)); });
    request.on('error', reject); request.end();
  });
}

export async function launch(buildDir = 'build', overrides = {}) {
  const child = spawn(process.execPath, ['server.mjs'], {
    // Loopback is an explicit test-only authority mode. Production never learns
    // trusted hosts from proxy headers or the socket peer.
    env: {...process.env, PORT: '0', DOCS_BUILD_DIR: buildDir, DOCS_LOCAL_TEST_MODE: 'true', DOCS_MCP_RATE: '1000', DOCS_MCP_BURST: '1000', DOCS_PEER_MCP_RATE: '1000', DOCS_PEER_MCP_BURST: '1000', DOCS_STATIC_RATE: '1000', DOCS_STATIC_BURST: '1000', DOCS_PEER_STATIC_RATE: '1000', DOCS_PEER_STATIC_BURST: '1000', ...overrides}, stdio: ['ignore', 'pipe', 'pipe'],
  });
  let logs = '';
  child.stderr.on('data', data => {logs += data;});
  const origin = await new Promise((resolve, reject) => {
    const timer = setTimeout(() => {child.kill(); reject(Error(`Startup timeout: ${logs}`));}, 20000);
    child.once('exit', code => {clearTimeout(timer); reject(Error(`Startup exited ${code}: ${logs}`));});
    let output = '';
    child.stdout.on('data', data => {
      output += data;
      for (const line of output.split('\n')) {
        try {
          const event = JSON.parse(line);
          if (event.event === 'ready') {clearTimeout(timer); resolve(`http://127.0.0.1:${event.port}`);}
        } catch {}
      }
    });
  });
  return {origin, async stop() {
    const exit = once(child, 'exit'); child.kill('SIGTERM');
    const timer = setTimeout(() => child.kill('SIGKILL'), 11000);
    const [code] = await exit; clearTimeout(timer); assert.equal(code, 0, 'Graceful shutdown');
  }};
}

export async function acceptance(origin) {
  const manifest = JSON.parse(await readFile('publication-manifest.json'));
  const status = await (await fetch(`${origin}/mcp`)).json();
  assert.equal(status.initialized, true);
  assert.equal(status.docCount, manifest.documents.length);
  assert.equal(status.skillCount, 0);
  assert.equal(status.searchProvider, 'local');
  assert.equal((await rawRequest(origin, '/readyz', {Host: 'untrusted.example'})).statusCode, 421);
  assert.equal((await fetch(`${origin}/readyz`, {headers: {Origin: 'https://untrusted.example'}})).status, 403);
  const cors = await fetch(`${origin}/mcp`, {headers: {Origin: 'https://omnisat.dphispace.com', 'X-Forwarded-Host': 'untrusted.example', 'X-Forwarded-For': '198.51.100.7'}});
  assert.equal(cors.status, 200);
  assert.equal(cors.headers.get('access-control-allow-origin'), 'https://omnisat.dphispace.com');
  for (const route of ['/healthz', '/readyz', '/docs/getting-started', '/favicon.ico', '/favicon-16x16.png', '/favicon-32x32.png', '/favicon-48x48.png', '/apple-touch-icon.png', '/site.webmanifest', '/android-chrome-192x192.png', '/android-chrome-512x512.png']) {
    const get = await fetch(origin + route), head = await fetch(origin + route, {method: 'HEAD'});
    assert.equal(get.status, 200, route); assert.equal(head.status, 200, route);
    assert.equal(await head.text(), '');
  }
  assert.match((await fetch(`${origin}/site.webmanifest`)).headers.get('content-type'), /application\/manifest\+json/);
  const html = await (await fetch(`${origin}/docs/getting-started`)).text();
  assert(html.includes('rel="canonical" href="https://omnisat.dphispace.com/docs/getting-started"'));
  const assets = [...html.matchAll(/(?:src|href)="(\/assets\/[^"?]+\.(?:js|css))"/g)].map(match => match[1]);
  assert(assets.some(asset => asset.endsWith('.js')) && assets.some(asset => asset.endsWith('.css')));
  for (const asset of new Set(assets)) assert.equal((await fetch(origin + asset)).status, 200, asset);
  for (const [route, target] of [['/', '/docs'], ['/docs', '/docs/getting-started'], ['/docs/', '/docs/getting-started']]) {
    const response = await fetch(origin + route, {redirect: 'manual'});
    assert.equal(response.status, 302); assert.equal(response.headers.get('location'), target);
  }
  for (const route of ['/mcp/bundle.json', '/mcp/docs.json', '/mcp/search-index.json', '/mcp%2fbundle.json', '//mcp/bundle.json', '/does-not-exist', '/assets/missing.js', '/credentials.json', '/certificate.pem', '/archive.zip', '/operator-input.json', '/unrelated.py', '/mobile_sam.pt']) {
    const response = await fetch(origin + route);
    assert([400, 404].includes(response.status), `Private or missing route ${route}: ${response.status}`);
  }
  assert.match(await (await fetch(`${origin}/does-not-exist`)).text(), /Page Not Found/);
  assert.equal((await fetch(`${origin}/readyz`, {method: 'POST'})).status, 405);
  assert.equal((await fetch(`${origin}/mcp`, {method: 'PUT'})).status, 405);
  assert.equal((await fetch(`${origin}/mcp`, {method: 'OPTIONS'})).status, 204);
  for (const version of ['2025-03-26', '2025-06-18', '2025-11-25']) {
    const initialized = await rpc(origin, 'initialize', {protocolVersion: version, capabilities: {}, clientInfo: {name: 'acceptance', version: '1'}}, version);
    assert.equal(initialized.result.protocolVersion, version);
    const listed = await rpc(origin, 'tools/list', {}, version);
    assert.deepEqual(listed.result.tools.map(t => t.name).sort(), ['docs_fetch', 'docs_search']);
    for (const tool of listed.result.tools) assert.equal(tool.annotations.readOnlyHint, true);
    for (const [name, args] of [['docs_search', {query: 'storage'}], ['docs_fetch', {url: '/docs/concepts/storage'}], ['docs_fetch', {url: '/docs/concepts/storage#safe-deletion'}]]) {
      const result = await rpc(origin, 'tools/call', {name, arguments: args}, version);
      assert(result.result && !result.result.isError && !result.error);
    }
  }
  // Replacement baseline: the original feasibility query list was unavailable.
  for (const [query, expected] of [
    ['install CLI connect', '/docs/getting-started'],
    ['CLI commands reference', '/docs/reference/omnicloud-cli'],
    ['camera capability imaging', '/docs/guides/imaging'],
    ['imaging capture', '/docs/examples/conops-imaging'],
    ['storage volume', '/docs/concepts/storage'],
    ['image build', '/docs/guides/image-builds-storage'],
  ]) {
    const result = await rpc(origin, 'tools/call', {name: 'docs_search', arguments: {query, limit: 3}});
    const text = result.result.content.filter(c => c.type === 'text').map(c => c.text).join('\n');
    const routes = [...text.matchAll(/^\s+URL: (\S+)/gm)].map(m => new URL(m[1]).pathname);
    assert(routes.includes(expected), `${query}: ${routes}`);
    console.log(`Search baseline: ${query}: rank ${routes.indexOf(expected) + 1}`);
  }
  const init = await rpc(origin, 'initialize', {protocolVersion: '2025-03-26', capabilities: {}, clientInfo: {name: 'local-acceptance', version: '1'}});
  assert(init.result?.capabilities?.tools);
  const tools = await rpc(origin, 'tools/list');
  assert.deepEqual(tools.result.tools.map(t => t.name).sort(), ['docs_fetch', 'docs_search']);
  const call = async (name, args) => rpc(origin, 'tools/call', {name, arguments: args});
  const index = await (await fetch(`${origin}/agent-content/index.json`)).json();
  const publication = await (await fetch(`${origin}/agent-content/status.json`)).json();
  assert.equal(index.documentationRevision, publication.documentationRevision);
  assert.equal(index.publicationVerification, publication.publicationVerification);
  const statusMarkdown = await (await fetch(`${origin}/agent-content/pages/documentation-status.md`)).text();
  const statusMcp = await call('docs_fetch', {url: '/docs/documentation-status'});
  const statusHtml = await (await fetch(`${origin}/docs/documentation-status`)).text();
  const decodeHtml = text => text.replace(/<[^>]+>/g, '').replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>');
  const recordFrom = text => {
    const start = text.indexOf('{');
    const end = text.lastIndexOf('}');
    return JSON.parse(text.slice(start, end + 1));
  };
  assert.deepEqual(recordFrom(statusMarkdown), publication);
  assert.deepEqual(recordFrom(statusMcp.result.content.map(c => c.text || '').join('\n')), publication);
  const statusCode = statusHtml.match(/<pre[^>]*>[\s\S]*?<\/pre>/)[0];
  assert.deepEqual(recordFrom(decodeHtml(statusCode)), publication);
  for (const name of ['check_cli_compatibility.py', 'current_guidance.py']) assert.equal((await fetch(`${origin}/agent-content/${name}`)).status, 200);

  assert.deepEqual(new Set(index.documents.map(d => d.id)), new Set(manifest.documents));
  for (const entry of index.documents) {
    assert.equal((await fetch(origin + entry.websitePath)).status, 200, entry.websitePath);
    const markdown = await fetch(`${origin}/agent-content/${entry.path}`);
    assert.equal(markdown.status, 200); assert.match(markdown.headers.get('content-type'), /text\/markdown/);
  }
  for (const [query, expected] of [['imaging capture', '/docs/examples/conops-imaging'], ['GPU', '/docs/guides/ai-gpu'], ['storage volume', '/docs/concepts/storage'], ['image build', '/docs/reference/build-manifest']]) {
    const result = await call('docs_search', {query, limit: 5});
    assert(!result.error && !result.result.isError);
    assert(JSON.stringify(result.result).includes(expected), `Search relevance: ${query}`);
  }
  const approvedRoutes = new Set(index.documents.map(entry => entry.websitePath.replace(/\/$/, '')));
  for (const query of ['simulator truth GSM independent SoftSat', 'named mounts', 'sentinel', 'camera']) {
    const result = await call('docs_search', {query, limit: 20});
    const text = result.result.content.filter(item => item.type === 'text').map(item => item.text).join('\n');
    for (const match of text.matchAll(/^\s+URL: (\S+)/gm)) {
      const url = new URL(match[1]);
      assert.equal(url.origin, 'https://omnisat.dphispace.com');
      assert(approvedRoutes.has(url.pathname.replace(/\/$/, '')), `Unapproved search result: ${url}`);
    }
  }
  const discovered = await call('docs_search', {query: 'imaging capture', limit: 3});
  const searchText = discovered.result.content.map(c => c.text || '').join('\n');
  const workflowUrl = [...searchText.matchAll(/^\s+URL: (\S+)/gm)].map(m => m[1]).find(url => new URL(url).pathname === '/docs/examples/conops-imaging');
  assert(workflowUrl, 'CONOPS discovered through search');
  const workflow = await call('docs_fetch', {url: workflowUrl});
  const workflowText = workflow.result.content.map(c => c.text || '').join('\n');
  const linked = [...workflowText.matchAll(/\]\(([^)]+)\)/g)].map(m => new URL(m[1], workflowUrl));
  for (const target of linked) {
    if (target.origin !== 'https://omnisat.dphispace.com') continue;
    const response = await fetch(origin + target.pathname, {headers: {Accept: 'text/markdown'}});
    assert.equal(response.status, 200, target.href);
    assert.match(response.headers.get('content-type'), /text\/html/);
    if (target.hash) assert((await response.text()).includes(`id="${target.hash.slice(1)}"`), target.href);
  }
  for (const ref of manifest.generatedReferences) {
    const route = index.documents.find(d => d.id === ref.document).websitePath;
    assert(linked.some(url => url.pathname === route), `Source not discoverable: ${route}`);
  }
  for (const phrase of ['f706ad9c4eb7f219c00d9050e46328518ffb65d2', '6dbb90523a35330fedd7f1d3dfc66f995213d81b29a5ca8108dbcdd4e37d6c2f', 'do not guarantee capture', 'does not establish physical image acquisition', 'storage downlink', 'cancels the capture request']) assert(workflowText.includes(phrase), phrase);
  for (const ref of manifest.generatedReferences) {
    const entry = index.documents.find(d => d.id === ref.document);
    assert.equal(entry.sourcePath, ref.source);
    const result = await call('docs_fetch', {url: linked.find(url => url.pathname === entry.websitePath).href});
    assert(!result.error && !result.result.isError, ref.document);
    const exported = await (await fetch(`${origin}/agent-content/${entry.path}`)).text();
    for (const match of exported.matchAll(/\]\(([^)]+)\)/g)) {
      const target = new URL(match[1], `https://omnisat.dphispace.com${entry.websitePath}`);
      if (target.origin !== 'https://omnisat.dphispace.com') continue;
      const response = await fetch(origin + target.pathname);
      assert.equal(response.status, 200, target.href);
      if (target.hash) assert((await response.text()).includes(`id="${target.hash.slice(1)}"`), target.href);
    }
    const source = await readFile(ref.source, 'utf8');
    const text = result.result.content.filter(item => item.type === 'text').map(item => item.text).join('\n');
    const blocks = [...text.matchAll(/^(`{3,})[^\n]*\n([\s\S]*?)^\1\s*$/gm)];
    const expected = source.replace(/\r\n/g, '\n');
    assert(blocks.some(match => match[2] === expected || match[2] === expected + '\n'), `Complete fetched source differs: ${ref.source}`);
  }
  const whole = await call('docs_fetch', {url: '/docs/concepts/storage'});
  for (const url of ['/docs/concepts/storage/', '/docs/concepts/storage.md', 'https://omnisat.dphispace.com/docs/concepts/storage']) {
    assert.deepEqual((await call('docs_fetch', {url})).result, whole.result, `Fetch alias: ${url}`);
  }
  const section = await call('docs_fetch', {url: '/docs/concepts/storage#safe-deletion'});
  assert(JSON.stringify(section).includes('Deletion is permanent'));
  assert(JSON.stringify(section).length < JSON.stringify(whole).length);
  for (const url of ['/docs/adr/ground-orbital-telemetry', '/docs/examples/workloads/storage', '/docs/sentinel', '/scripts/setup_client.py', '/docs/unknown', '/docs/concepts/storage#missing-section', 'https://example.com/docs/concepts/storage', '../publication-manifest.json', 'file:///etc/passwd', '/%2e%2e/package.json']) {
    const result = await call('docs_fetch', {url});
    const message = result.result?.content?.[0]?.text || '';
    assert(result.error || result.result?.isError || message.startsWith('Page not found:') || (url.endsWith('#missing-section') && message.startsWith('> No section #missing-section on this page; showing the whole page.')), `Fetch boundary: ${url}`);
  }
  for (const args of [{query: ''}, {query: 'GPU', limit: 0}, {query: 'GPU', limit: -1}, {query: 'GPU', limit: 1.5}, {query: 'x'.repeat(501)}, {query: 'GPU', limit: 21}, {query: 1}]) {
    const result = await call('docs_search', args);
    assert(result.error || result.result.isError, 'Invalid search arguments');
  }
  for (const args of [{url: ''}, {url: 1}]) {
    const result = await call('docs_fetch', args);
    assert(result.error || result.result.isError, 'Invalid fetch arguments');
  }
  const whitespace = await call('docs_search', {query: '   '});
  assert.match(JSON.stringify(whitespace.result), /No matching documents found/);
  const unknown = await call('unknown_tool', {});
  assert(unknown.error || unknown.result?.isError);
  const malformed = await fetch(`${origin}/mcp`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{'});
  assert.equal(malformed.status, 400);
  const oversized = await fetch(`${origin}/mcp`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: 'x'.repeat(1024 * 1024 + 1)});
  assert.equal(oversized.status, 413);
  const chunkedStatus = await new Promise((resolve, reject) => {
    const request = httpRequest(new URL('/mcp', origin), {method: 'POST', headers: {...(process.env.DOCS_TEST_HOST ? {Host: process.env.DOCS_TEST_HOST} : {}), 'Content-Type': 'application/json', 'Transfer-Encoding': 'chunked'}}, response => {
      response.resume(); response.on('end', () => resolve(response.statusCode));
    });
    request.on('error', reject);
    request.end(Buffer.alloc(1024 * 1024 + 1, 120));
  });
  assert.equal(chunkedStatus, 413, 'Chunked overflow returns an explicit response');
  const saturated = await Promise.all(Array.from({length: 16}, async (_, i) => {
    if (i % 2) return (await fetch(`${origin}/docs/getting-started`)).status;
    return (await fetch(`${origin}/mcp`, {method: 'POST', headers: {'Content-Type': 'application/json', Accept: 'application/json, text/event-stream'}, body: JSON.stringify({jsonrpc: '2.0', id: i, method: 'tools/call', params: {name: 'docs_search', arguments: {query: 'imaging'}}})})).status;
  }));
  assert(saturated.filter(status => status === 503).length > 0, 'MCP capacity rejects excess work');
  assert.equal(saturated.filter((status, index) => index % 2 && status === 200).length, 8, 'Static pages remain available during MCP saturation');
  assert((await call('docs_search', {query: 'imaging'})).result, 'MCP recovers after saturation');
  console.log('Website, Markdown, MCP search/fetch, invalid input, boundaries, and concurrency passed.');
}

async function hardening() {
  const invalid = spawn(process.execPath, ['server.mjs'], {env: {...process.env, DOCS_MAX_MCP_REQUEST_BYTES: '0'}, stdio: ['ignore', 'ignore', 'pipe']});
  let invalidError = ''; invalid.stderr.on('data', data => {invalidError += data;});
  const [invalidCode] = await once(invalid, 'exit');
  assert.equal(invalidCode, 1); assert.match(invalidError, /"event":"startup_failed","category":"configuration_or_artifact"/);
  const disabled = await launch('build', {DOCS_MCP_ENABLED: 'false'});
  try {
    assert.equal((await fetch(`${disabled.origin}/readyz`)).status, 200);
    assert.equal((await fetch(`${disabled.origin}/mcp`)).status, 503);
    assert.equal((await fetch(`${disabled.origin}/docs/getting-started`)).status, 200);
  } finally { await disabled.stop(); }
  const limited = await launch('build', {DOCS_MCP_ENABLED: 'false', DOCS_STATIC_RATE: '1', DOCS_STATIC_BURST: '1', DOCS_PEER_STATIC_RATE: '1', DOCS_PEER_STATIC_BURST: '1'});
  try {
    assert.equal((await rawRequest(limited.origin, '/docs/getting-started')).statusCode, 200);
    const exhausted = await rawRequest(limited.origin, '/docs/getting-started');
    assert.equal(exhausted.statusCode, 429); assert.match(exhausted.headers['retry-after'], /^[1-9]/);
    assert.equal((await fetch(`${limited.origin}/healthz`)).status, 200, 'health probes retain capacity');
  } finally { await limited.stop(); }
  console.log('Host/origin, disablement, forwarding-header, rate-limit, and health-reserve checks passed.');
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const server = process.argv[2] ? null : await launch();
  try {await acceptance(process.argv[2] || server.origin); if (!process.argv[2]) await hardening();} finally {await server?.stop();}
}
