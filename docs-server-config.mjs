const DEFAULTS = {
  requestHeaders: 16 * 1024, mcpRequestBody: 1024 * 1024, mcpResponse: 1024 * 1024, staticResponse: 8 * 1024 * 1024,
  headersTimeout: 5_000, bodyTimeout: 10_000, mcpTimeout: 10_000, responseTimeout: 10_000, keepAliveTimeout: 5_000, shutdownTimeout: 10_000,
  maxConnections: 64, mcpConcurrency: 4, staticConcurrency: 32, peerLimit: 256, peerIdle: 60_000,
  mcpRate: 4, mcpBurst: 16, peerMcpRate: 2, peerMcpBurst: 8, staticRate: 20, staticBurst: 80, peerStaticRate: 10, peerStaticBurst: 40,
};

function positiveInteger(name, fallback) {
  const raw = process.env[name];
  if (raw === undefined) return fallback;
  if (!/^[1-9][0-9]*$/.test(raw)) throw new Error(`Invalid ${name}`);
  const value = Number(raw);
  if (!Number.isSafeInteger(value)) throw new Error(`Invalid ${name}`);
  return value;
}
function positiveNumber(name, fallback) {
  const raw = process.env[name];
  if (raw === undefined) return fallback;
  if (!/^(?:[1-9][0-9]*|[0-9]*\.[0-9]+)$/.test(raw)) throw new Error(`Invalid ${name}`);
  const value = Number(raw);
  if (!Number.isFinite(value) || value <= 0) throw new Error(`Invalid ${name}`);
  return value;
}
function boolean(name, fallback = false) {
  const raw = process.env[name];
  if (raw === undefined) return fallback;
  if (raw === 'true') return true;
  if (raw === 'false') return false;
  throw new Error(`Invalid ${name}`);
}
function authority(value, name) {
  const match = /^([a-z0-9.-]+)(?::([1-9][0-9]{0,4}))?$/i.exec(value);
  if (!match || match[1].split('.').some(label => !/^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$/i.test(label) || label.length > 63) || Number(match[2]) > 65535) throw new Error(`Invalid ${name}`);
  return value.toLowerCase();
}

export function readConfig() {
  const rawPort = process.env.PORT ?? '8080';
  if (!/^(0|[1-9][0-9]{0,4})$/.test(rawPort) || Number(rawPort) > 65535) throw new Error('Invalid PORT');
  const publicHost = authority(process.env.DOCS_PUBLIC_HOST || 'omnisat.dphispace.com', 'DOCS_PUBLIC_HOST');
  const publicOrigin = process.env.DOCS_PUBLIC_ORIGIN || `https://${publicHost}`;
  let origin;
  try { origin = new URL(publicOrigin); } catch { throw new Error('Invalid DOCS_PUBLIC_ORIGIN'); }
  if (origin.origin !== publicOrigin || origin.protocol !== 'https:' || authority(origin.host, 'DOCS_PUBLIC_ORIGIN') !== publicHost) throw new Error('DOCS_PUBLIC_ORIGIN must be the HTTPS origin for DOCS_PUBLIC_HOST');
  const config = {
    port: Number(rawPort),
    publicHost, publicOrigin, localTestMode: boolean('DOCS_LOCAL_TEST_MODE'), mcpEnabled: boolean('DOCS_MCP_ENABLED', true),
    requestHeaders: positiveInteger('DOCS_MAX_HEADER_BYTES', DEFAULTS.requestHeaders), mcpRequestBody: positiveInteger('DOCS_MAX_MCP_REQUEST_BYTES', DEFAULTS.mcpRequestBody),
    mcpResponse: positiveInteger('DOCS_MAX_MCP_RESPONSE_BYTES', DEFAULTS.mcpResponse), staticResponse: positiveInteger('DOCS_MAX_STATIC_RESPONSE_BYTES', DEFAULTS.staticResponse),
    headersTimeout: positiveInteger('DOCS_HEADERS_TIMEOUT_MS', DEFAULTS.headersTimeout), bodyTimeout: positiveInteger('DOCS_BODY_TIMEOUT_MS', DEFAULTS.bodyTimeout), mcpTimeout: positiveInteger('DOCS_MCP_TIMEOUT_MS', DEFAULTS.mcpTimeout), responseTimeout: positiveInteger('DOCS_RESPONSE_TIMEOUT_MS', DEFAULTS.responseTimeout), keepAliveTimeout: positiveInteger('DOCS_KEEP_ALIVE_TIMEOUT_MS', DEFAULTS.keepAliveTimeout), shutdownTimeout: positiveInteger('DOCS_SHUTDOWN_TIMEOUT_MS', DEFAULTS.shutdownTimeout),
    maxConnections: positiveInteger('DOCS_MAX_CONNECTIONS', DEFAULTS.maxConnections), mcpConcurrency: positiveInteger('DOCS_MAX_CONCURRENT_MCP', DEFAULTS.mcpConcurrency), staticConcurrency: positiveInteger('DOCS_MAX_CONCURRENT_STATIC', DEFAULTS.staticConcurrency), peerLimit: positiveInteger('DOCS_PEER_TABLE_LIMIT', DEFAULTS.peerLimit), peerIdle: positiveInteger('DOCS_PEER_IDLE_MS', DEFAULTS.peerIdle),
    healthReserve: positiveInteger('DOCS_HEALTH_CONNECTION_RESERVE', 4),
    mcpRate: positiveNumber('DOCS_MCP_RATE', DEFAULTS.mcpRate), mcpBurst: positiveInteger('DOCS_MCP_BURST', DEFAULTS.mcpBurst), peerMcpRate: positiveNumber('DOCS_PEER_MCP_RATE', DEFAULTS.peerMcpRate), peerMcpBurst: positiveInteger('DOCS_PEER_MCP_BURST', DEFAULTS.peerMcpBurst), staticRate: positiveNumber('DOCS_STATIC_RATE', DEFAULTS.staticRate), staticBurst: positiveInteger('DOCS_STATIC_BURST', DEFAULTS.staticBurst), peerStaticRate: positiveNumber('DOCS_PEER_STATIC_RATE', DEFAULTS.peerStaticRate), peerStaticBurst: positiveInteger('DOCS_PEER_STATIC_BURST', DEFAULTS.peerStaticBurst),
  };
  if (config.headersTimeout > config.bodyTimeout || config.healthReserve >= config.maxConnections || config.mcpConcurrency > config.maxConnections - config.healthReserve || config.staticConcurrency > config.maxConnections - config.healthReserve) throw new Error('Inconsistent documentation server limits');
  return Object.freeze(config);
}
export function isAllowedHost(value, config) {
  const host = value?.toLowerCase();
  if (host === config.publicHost) return true;
  return config.localTestMode && /^(?:localhost|127\.0\.0\.1|\[::1\])(?::[1-9][0-9]{0,4})?$/.test(host || '');
}
export function isAllowedOrigin(value, config) {
  if (value === undefined || value === config.publicOrigin) return true;
  if (!config.localTestMode) return false;
  try { const origin = new URL(value); return origin.origin === value && origin.protocol === 'http:' && /^(localhost|127\.0\.0\.1|\[::1\])$/.test(origin.hostname); } catch { return false; }
}
