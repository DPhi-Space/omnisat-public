const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const assert = require('node:assert/strict');
const root = path.resolve(__dirname, '..');
function loadStatus() {
  const status = JSON.parse(fs.readFileSync(path.join(root, '.publication/status.json')));
  assert.equal(status.schemaVersion, 1);
  assert(/^[a-f0-9]{40}$/.test(status.documentationRevision));
  assert(/^[a-f0-9]{40}$/.test(status.supportedCliRevision));
  assert(['verified', 'unverified'].includes(status.publicationVerification));
  const inputs = JSON.parse(fs.readFileSync(path.join(root, '.publication/inputs.json')));
  const expected = ['package.json', 'package-lock.json', 'docusaurus.config.js', 'sidebars.js', 'publication-manifest.json', 'cli-compatibility-policy.json', 'server.mjs', 'mcp-worker.mjs', 'docs-server-config.mjs'];
  function walk(relative) {
    for (const entry of fs.readdirSync(path.join(root, relative), {withFileTypes: true})) {
      const name = relative + '/' + entry.name;
      assert(!entry.isSymbolicLink(), `Symlink build input: ${name}`);
      if (entry.isDirectory()) walk(name);
      else if (entry.isFile()) expected.push(name);
    }
  }
  for (const dir of ['docs', 'static', 'src/css', 'src/pages', 'src/components', 'tests/docs', 'runtime']) walk(dir);
  for (const name of ['content.cjs', 'publication-plugin.cjs', 'publication.cjs', 'source-indexer.mjs', 'publication-status.cjs', 'check_cli_compatibility.py', 'current_guidance.py']) expected.push('scripts/' + name);
  assert.deepEqual(Object.keys(inputs).sort(), expected.sort(), 'Prepared build input paths differ');
  for (const [name, hash] of Object.entries(inputs)) {
    assert(!path.isAbsolute(name) && !name.includes('\\') && !name.split('/').includes('..'));
    assert.equal(crypto.createHash('sha256').update(fs.readFileSync(path.join(root, name))).digest('hex'), hash, `Stale publication input: ${name}`);
  }
  return status;
}
module.exports = {loadStatus};
