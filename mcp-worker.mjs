import http from 'node:http';
import {parentPort, workerData} from 'node:worker_threads';
import {createNodeHandler, readArtifactBundle} from 'docusaurus-plugin-mcp-server/adapters/node';

function listen(server, port, host) { return new Promise((resolve, reject) => { server.once('error', reject); server.listen(port, host, () => { server.off('error', reject); resolve(); }); }); }
async function boundedBody(response, maximum) {
  if (!response.body) return Buffer.alloc(0);
  const chunks = []; let size = 0;
  for await (const chunk of response.body) { size += chunk.length; if (size > maximum) return null; chunks.push(chunk); }
  return Buffer.concat(chunks);
}
function responseHeaders(headers) {
  const result = {};
  for (const name of ['content-type', 'mcp-session-id']) { const value = headers.get(name); if (value) result[name] = value; }
  return result;
}
async function start() {
  const artifacts = await readArtifactBundle(workerData.privateRoot);
  const handler = createNodeHandler({artifacts});
  const server = http.createServer((req, res) => Promise.resolve(handler(req, res)).catch(() => { if (!res.headersSent) { res.writeHead(500); res.end(); } else res.destroy(); }));
  await listen(server, 0, '127.0.0.1');
  const endpoint = `http://127.0.0.1:${server.address().port}/mcp`;
  const warm = await fetch(endpoint, {signal: AbortSignal.timeout(workerData.startupTimeout)});
  if (!warm.ok || !(await warm.json()).initialized) throw new Error('initialization failed');
  parentPort.postMessage({type: 'ready'});
  parentPort.on('message', async ({id, method, headers, body}) => {
    try {
      const upstream = await fetch(endpoint, {method, headers, body: body?.length ? body : undefined, signal: AbortSignal.timeout(workerData.timeout)});
      const contentLength = Number(upstream.headers.get('content-length'));
      if (Number.isFinite(contentLength) && contentLength > workerData.responseMaximum) { await upstream.body?.cancel(); parentPort.postMessage({type: 'response-too-large', id}); return; }
      const output = await boundedBody(upstream, workerData.responseMaximum);
      if (!output) { parentPort.postMessage({type: 'response-too-large', id}); return; }
      parentPort.postMessage({type: 'response', id, status: upstream.status, headers: responseHeaders(upstream.headers), body: output});
    } catch (error) { parentPort.postMessage({type: ['TimeoutError', 'AbortError'].includes(error.name) ? 'deadline' : 'unavailable', id}); }
  });
}
start().catch(() => { parentPort.postMessage({type: 'startup-failed'}); process.exitCode = 1; });
