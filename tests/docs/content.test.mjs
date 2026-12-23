import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile, readdir, mkdtemp, mkdir, writeFile, rm, symlink, stat, utimes} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {once} from 'node:events';
import {createServer, request as httpRequest} from 'node:http';
import {createRequire} from 'node:module';
import {createWebRequestHandler} from 'docusaurus-plugin-mcp-server/adapters';
import {launch} from './http.mjs';
const require = createRequire(import.meta.url);
const {inside, validateManifest, approvedDocuments, validateBundle} = require('../../scripts/publication.cjs');
const {prepareDocumentation} = require('../../scripts/content.cjs');
const manifest = require('../../publication-manifest.json');
assert.deepEqual(require('../../runtime/package.json').dependencies, require('../../package.json').dependencies, 'Build/runtime dependency pins differ');
const bundle = JSON.parse(await readFile('build/mcp/bundle.json'));
const index = JSON.parse(await readFile('build/agent-content/index.json'));
const docs = Object.values(bundle.docs);
const normalize = text => text.replace(/\r\n/g, '\n');
function blocks(markdown) {
  return Array.from(normalize(markdown).matchAll(/^(`{3,}|~{3,})[^\n]*\n([\s\S]*?)^\1\s*$/gm), match => match[2]);
}

test('all 53 imported CLI blocks and all four complete sources survive extraction', async () => {
  const corpus = docs.flatMap(doc => blocks(doc.markdown));
  const partials = (await readdir('docs/_partials/cli-output')).filter(file => file.endsWith('.md'));
  assert.equal(partials.length, 53);
  for (const partial of partials) {
    for (const code of blocks(await readFile(`docs/_partials/cli-output/${partial}`, 'utf8'))) {
      assert(corpus.includes(code), `CLI code was altered or omitted: ${partial}`);
    }
  }
  for (const reference of manifest.generatedReferences) {
    const entry = index.documents.find(entry => entry.id === reference.document);
    const markdown = await readFile(`build/agent-content/${entry.path}`, 'utf8');
    const source = normalize(await readFile(reference.source, 'utf8'));
    assert(blocks(markdown).some(code => code === source || code === source + '\n'), `Source differs: ${reference.source}`);
    assert.equal(entry.sourcePath, reference.source);
  }
});

test('index metadata, Markdown, diagrams and route set match the approved corpus', async () => {
  assert.equal(index.version, manifest.version);
  assert.deepEqual(index.documents.map(entry => entry.id), manifest.documents);
  assert.equal(new Set(index.documents.map(entry => entry.path)).size, manifest.documents.length);
  for (const entry of index.documents) {
    assert.equal(entry.path, `pages/${entry.id}.md`);
    const doc = docs.find(doc => doc.route === entry.websitePath.replace(/\/$/, ''));
    assert(doc, entry.websitePath); assert.equal(doc.title, entry.title);
    assert.equal(await readFile(`build/agent-content/${entry.path}`, 'utf8'), doc.markdown);
    const source = await readFile(`docs/${entry.id}.md`, 'utf8');
    for (const match of source.matchAll(/\*\*Diagram in words:\*\*([\s\S]*?)(?:\n\n|$)/g)) {
      assert(doc.markdown.replace(/\s+/g, ' ').includes(match[1].trim().replace(/\s+/g, ' ')), `Missing readable diagram: ${entry.id}`);
    }
  }
});

test('publication validation rejects duplicate, unlisted, draft, missing, and escaping inputs', async () => {
  const root = process.cwd();
  const sidebars = require('../../sidebars.js');
  assert.throws(() => validateManifest(root, {...manifest, documents: [...manifest.documents, manifest.documents[0]]}, sidebars));
  assert.throws(() => validateManifest(root, {...manifest, documents: ['../package']}, sidebars));
  assert.throws(() => validateManifest(root, {...manifest, documents: ['adr/0001-ground-orbital-telemetry']}, sidebars));
  for (const change of [{draft: true}, {unlisted: true}, {sidebar: undefined}]) {
    assert.throws(() => approvedDocuments({documents: ['a']}, [{id: 'a', permalink: '/docs/a', sidebar: 'documentation', ...change}]));
  }
  assert.throws(() => approvedDocuments({documents: ['a']}, []));
  assert.throws(() => validateBundle({docs: {wrong: {route: '/docs/wrong', title: 'Wrong', markdown: 'text'}}}, [{normalized: '/docs/a'}]));
  const dir = await mkdtemp(path.join(tmpdir(), 'docs-paths-'));
  try {await symlink(path.join(root, 'package.json'), path.join(dir, 'escape')); assert.throws(() => inside(dir, 'escape'));}
  finally {await rm(dir, {recursive: true, force: true});}
});

test('reference generation creates missing directories, refreshes sources and is idempotent', async () => {
  const root = await mkdtemp(path.join(tmpdir(), 'docs-generation-'));
  const ref = {document: 'examples/reference/app', source: 'docs/examples/app.py', title: 'App', language: 'python'};
  const fixture = {version: 1, documents: ['intro', ref.document], generatedReferences: [ref]};
  const sidebars = {docs: fixture.documents};
  const source = path.join(root, ref.source);
  const target = path.join(root, 'docs', ref.document + '.md');
  const intro = path.join(root, 'docs/intro.md');
  const prepare = (generate = true) => prepareDocumentation(root, fixture, sidebars, generate);
  try {
    await mkdir(path.dirname(source), {recursive: true});
    await writeFile(source, 'print("first")\n\n');
    await writeFile(intro, '# Intro\n');
    assert.throws(() => prepare(false));
    await assert.rejects(stat(path.dirname(target)), {code: 'ENOENT'});
    prepare();
    assert.deepEqual(blocks(await readFile(target, 'utf8')), ['print("first")\n\n']);
    prepare(false);
    await utimes(target, 1000, 1000);
    const before = (await stat(target)).mtimeMs;
    prepare();
    assert.equal((await stat(target)).mtimeMs, before);
    await writeFile(source, 'print("second")\n');
    assert.throws(() => prepare(false), /Stale reference/);
    assert.equal((await stat(target)).mtimeMs, before);
    prepare();
    assert.deepEqual(blocks(await readFile(target, 'utf8')), ['print("second")\n']);
    await rm(source);
    assert.throws(() => prepare());
    await writeFile(source, 'print("third")\n');
    await rm(intro);
    assert.throws(() => prepare());
    assert.deepEqual(blocks(await readFile(target, 'utf8')), ['print("second")\n']);
    await writeFile(intro, '# Intro\n');
    const unsafe = {...ref, document: '../escape'};
    assert.throws(() => prepareDocumentation(root, {...fixture, documents: ['intro', unsafe.document], generatedReferences: [unsafe]}, {docs: ['intro', unsafe.document]}, true));
    await rm(path.dirname(target), {recursive: true});
    await symlink(root, path.dirname(target));
    assert.throws(() => prepare(), /Symlink/);
    await rm(path.dirname(target));
    await mkdir(path.dirname(target));
    await symlink(path.join(root, 'outside.md'), target);
    assert.throws(() => prepare(), /Symlink/);
    await assert.rejects(stat(path.join(root, 'outside.md')), {code: 'ENOENT'});
  } finally {
    await rm(root, {recursive: true, force: true});
  }
});

test('CONOPS source links work in the checkout and resolve to published reference routes', async () => {
  const readme = 'docs/examples/conops-imaging/README.md';
  const markdown = await readFile(readme, 'utf8');
  const html = await readFile('build/docs/examples/conops-imaging.html', 'utf8');
  for (const ref of manifest.generatedReferences) {
    const relative = path.relative(path.dirname(readme), ref.source);
    assert(markdown.includes(`](${relative})`));
    assert((await stat(path.resolve(path.dirname(readme), relative))).isFile());
    assert(html.includes(`href="/docs/${ref.document}"`));
  }
  assert(html.includes('href="/docs/reference/cli-output#published-build"'));
});

test('fresh extraction reflects corrections and removes withdrawn pages; sentinel never enters MCP', async () => {
  const root = process.cwd();
  const outDir = await mkdtemp(path.join(tmpdir(), 'docs-extraction-fixture-'));
  const pluginFactory = require('../../scripts/publication-plugin.cjs');
  const documentMetadata = manifest.documents.map(id => ({id, permalink: `/docs/${id.replace(/\/README$/, '')}`, sidebar: 'documentation'}));
  async function rebuild(marker, remaining = documentMetadata) {
    for (const doc of documentMetadata) {
      const target = path.join(outDir, doc.permalink.slice(1) + '.html');
      await mkdir(path.dirname(target), {recursive: true});
      const html = manifest.generatedReferences.some(ref => ref.document === doc.id)
        ? await readFile(path.join('build', doc.permalink.slice(1) + '.html'), 'utf8')
        : `<html><head><title>Approved fixture</title></head><body><main><article><h1>Approved fixture</h1><p>${marker} approved customer documentation with sufficient text for extraction.</p></article></main></body></html>`;
      await writeFile(target, html);
    }
    await writeFile(path.join(outDir, 'sentinel.html'), '<html><body><main>SECRET_SENTINEL_SHOULD_NEVER_BE_PUBLISHED</main></body></html>');
    for (const name of ['credentials.json', 'certificate.pem', 'archive.zip', 'operator-input.json', 'unrelated.py', 'mobile_sam.pt']) await writeFile(path.join(outDir, name), 'EXCLUDED_INPUT_CANARY');
    const plugin = await pluginFactory({siteDir: root, siteConfig: require('../../docusaurus.config.js')});
    // Simulate approval withdrawal in the fixture without editing real source files.
    const original = [...manifest.documents];
    try {
      manifest.documents.splice(0, manifest.documents.length, ...remaining.map(doc => doc.id));
      await plugin.allContentLoaded({allContent: {'docusaurus-plugin-content-docs': {default: {loadedVersions: [{docs: remaining}]}}}});
      await plugin.postBuild({outDir});
    } finally {manifest.documents.splice(0, manifest.documents.length, ...original);}
    return JSON.parse(await readFile(path.join(outDir, 'mcp/bundle.json')));
  }
  try {
    let artifacts = await rebuild('ORIGINAL_FIXTURE');
    artifacts = await rebuild('corrected-fixture-marker');
    assert(!JSON.stringify(artifacts).includes('ORIGINAL'));
    const exported = JSON.parse(await readFile(path.join(outDir, 'agent-content/index.json')));
    assert((await readFile(path.join(outDir, documentMetadata[0].permalink.slice(1) + '.html'), 'utf8')).includes('corrected-fixture-marker'));
    assert((await readFile(path.join(outDir, 'agent-content', exported.documents[0].path), 'utf8')).includes('corrected-fixture-marker'));
    let handler = createWebRequestHandler({artifacts});
    async function call(name, args) {
      const response = await handler(new Request('http://localhost/mcp', {method: 'POST', headers: {'Content-Type': 'application/json', Accept: 'application/json, text/event-stream', 'MCP-Protocol-Version': '2025-03-26'}, body: JSON.stringify({jsonrpc: '2.0', id: 1, method: 'tools/call', params: {name, arguments: args}})}));
      return response.json();
    }
    assert(JSON.stringify(await call('docs_fetch', {url: documentMetadata[0].permalink})).includes('corrected-fixture-marker'));
    assert(!JSON.stringify(await call('docs_search', {query: 'SECRET_SENTINEL_SHOULD_NEVER_BE_PUBLISHED'})).includes('sentinel.html'));
    const denied = await call('docs_fetch', {url: '/sentinel'});
    assert(!JSON.stringify(denied).includes('SECRET_SENTINEL_SHOULD_NEVER_BE_PUBLISHED'));
    artifacts = await rebuild('FINAL_FIXTURE', documentMetadata.slice(1));
    handler = createWebRequestHandler({artifacts});
    for (const url of [documentMetadata[0].permalink, documentMetadata[0].permalink + '#section', '/sentinel', '/sentinel#section']) {
      const result = await call('docs_fetch', {url});
      assert(result.error || result.result?.isError || result.result?.content?.[0]?.text?.startsWith('Page not found:'), url);
    }
    const finalIndex = JSON.parse(await readFile(path.join(outDir, 'agent-content/index.json')));
    assert(!finalIndex.documents.some(doc => doc.id === documentMetadata[0].id || doc.id === 'sentinel'));

    assert.equal(Object.keys(artifacts.docs).length, manifest.documents.length - 1);
    assert.equal((await readdir(path.join(outDir, 'agent-content/pages'))).includes('getting-started.md'), false);
    assert(!JSON.stringify(artifacts).includes('SECRET_SENTINEL_SHOULD_NEVER_BE_PUBLISHED'));
    assert(!JSON.stringify(artifacts).includes('EXCLUDED_INPUT_CANARY'));
    for (const name of ['credentials.json', 'certificate.pem', 'archive.zip', 'operator-input.json', 'unrelated.py', 'mobile_sam.pt']) {
      const denied = await call('docs_fetch', {url: '/' + name});
      assert(denied.error || denied.result?.isError || denied.result?.content?.[0]?.text?.startsWith('Page not found:'));
    }
  } finally {await rm(outDir, {recursive: true, force: true});}
});

test('missing or corrupt artifacts fail startup without listening', async () => {
  const dir = await mkdtemp(path.join(tmpdir(), 'docs-bad-bundle-'));
  try {
    for (const scenario of ['missing', 'invalid-json', 'invalid-search-index']) {
      if (scenario !== 'missing') {
        await mkdir(path.join(dir, 'mcp'), {recursive: true});
        await writeFile(path.join(dir, 'mcp/bundle.json'), scenario === 'invalid-json' ? '{invalid' : JSON.stringify({...bundle, searchIndex: {invalid: true}}));
      }
      const child = spawn(process.execPath, ['server.mjs'], {env: {...process.env, PORT: '0', DOCS_BUILD_DIR: dir}, stdio: ['ignore', 'pipe', 'pipe']});
      let output = '', errors = '';
      child.stdout.on('data', data => {output += data;});
      child.stderr.on('data', data => {errors += data;});
      const timer = setTimeout(() => child.kill('SIGKILL'), 20000);
      const [code] = await once(child, 'exit'); clearTimeout(timer);
      assert.equal(code, 1); assert(!output.includes('"event":"ready"'));
      assert.match(errors, /Documentation startup failed:/);
    }
  } finally {await rm(dir, {recursive: true, force: true});}
});

test('HTTP static serving denies symlinks and raw or encoded traversal', async () => {
  const dir = await mkdtemp(path.join(tmpdir(), 'docs-static-boundaries-'));
  let server;
  try {
    await mkdir(path.join(dir, 'mcp'));
    await writeFile(path.join(dir, 'mcp/bundle.json'), JSON.stringify(bundle));
    await writeFile(path.join(dir, '404.html'), 'Page Not Found');
    await symlink(path.resolve('package.json'), path.join(dir, 'outside'));
    await symlink(path.join(dir, 'mcp/bundle.json'), path.join(dir, 'private-alias'));
    server = await launch(dir);
    for (const route of ['/outside', '/private-alias', '/mcp%2fbundle.json', '/%6dcp/bundle.json']) {
      assert.equal((await fetch(server.origin + route)).status, 404, route);
    }
    for (const route of ['/../package.json', '/%2e%2e%2fpackage.json', '/mcp/../mcp/bundle.json', '/%ZZ', '/%00', '/%5c..%5cpackage.json']) {
      const status = await new Promise((resolve, reject) => {
        const request = httpRequest(new URL(server.origin), {path: route}, response => {response.resume(); resolve(response.statusCode);});
        request.on('error', reject); request.end();
      });
      assert.equal(status, 400, route);
    }
  } finally {await server?.stop(); await rm(dir, {recursive: true, force: true});}
});


test('extraction preserves representative instructions, warnings and heading order', async () => {
  const storage = docs.find(doc => doc.route === '/docs/concepts/storage');
  const plain = storage.markdown.replace(/[*_]/g, '').replace(/\s+/g, ' ');
  for (const phrase of ['Deletion is permanent. There are no platform backups or recovery.', 'volatile test environment', 'Keep independent copies', 'asynchronously']) assert(plain.includes(phrase), phrase);
  for (const id of ['concepts/storage', 'reference/cli-output']) {
    const source = await readFile(`docs/${id}.md`, 'utf8');
    const markdown = docs.find(doc => doc.route === `/docs/${id}`).markdown;
    let previous = -1;
    for (const match of source.matchAll(/^## (.+)$/gm)) {
      const position = markdown.indexOf(`## ${match[1]}`);
      assert(position > previous, `Missing/reordered heading ${id}: ${match[1]}`);
      previous = position;
    }
  }
});


test('retrieval rejects local file and network canaries without exposing their contents', async () => {
  const dir = await mkdtemp(path.join(tmpdir(), 'docs-retrieval-canary-'));
  let contacts = 0;
  const listener = createServer((req, res) => {contacts++; res.end('NETWORK_CANARY');});
  await new Promise(resolve => listener.listen(0, '127.0.0.1', resolve));
  try {
    const file = path.join(dir, 'canary.txt');
    await writeFile(file, 'FILESYSTEM_CANARY');
    const handler = createWebRequestHandler({artifacts: bundle});
    for (const url of [`file://${file}`, file, `http://127.0.0.1:${listener.address().port}/canary`, '../canary.txt']) {
      const response = await handler(new Request('http://localhost/mcp', {method: 'POST', headers: {'Content-Type': 'application/json', Accept: 'application/json, text/event-stream'}, body: JSON.stringify({jsonrpc: '2.0', id: 1, method: 'tools/call', params: {name: 'docs_fetch', arguments: {url}}})}));
      const result = await response.json();
      assert(result.error || result.result?.isError || result.result?.content?.[0]?.text?.startsWith('Page not found:'), url);
      assert(!JSON.stringify(result).includes('FILESYSTEM_CANARY'));
      assert(!JSON.stringify(result).includes('NETWORK_CANARY'));
    }
    assert.equal(contacts, 0);
  } finally {
    await new Promise(resolve => listener.close(resolve));
    await rm(dir, {recursive: true, force: true});
  }
});


test('all eight diagram descriptions survive human HTML, Markdown and MCP artifacts', async () => {
  let count = 0;
  for (const entry of index.documents) {
    const source = await readFile(`docs/${entry.id}.md`, 'utf8');
    const descriptions = [...source.matchAll(/\*\*Diagram in words:\*\*([\s\S]*?)(?:\n\n|$)/g)];
    if (!descriptions.length) continue;
    count++;
    const html = await readFile(`build${entry.websitePath.replace(/\/$/, '')}.html`, 'utf8');
    const human = html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
    const markdown = await readFile(`build/agent-content/${entry.path}`, 'utf8');
    const doc = docs.find(d => d.route === entry.websitePath.replace(/\/$/, ''));
    for (const description of descriptions) {
      const words = description[1].trim().replace(/\s+/g, ' ');
      const readable = text => text.replace(/`/g, '').replace(/\s+/g, ' ').replace(/\s+([.,;:])/g, '$1');
      for (const text of [human, markdown, doc.markdown]) assert(readable(text).includes(readable(words)), entry.id);
    }
  }
  assert.equal(count, 8);
});

test('the homepage and workload guide lead readers to concepts and Run ID recovery', async () => {
  const home = await readFile('build/docs.html', 'utf8');
  assert.match(home, /<img\b[^>]*src="\/img\/omnisat-earth\.webp"/);
  assert.match(home, /<a\b[^>]*class="navbar__brand"[^>]*href="\/docs"/);
  for (const [route, title] of [
    ['/docs/getting-started', 'Getting started'],
    ['/docs/guides/workloads', 'Run a workload'],
    ['/docs/guides/image-builds-storage', 'Build an image'],
    ['/docs/guides/image-builds-storage#6-downlink-the-artifact', 'Retrieve a file'],
    ['/docs/guides/troubleshooting', 'Troubleshoot a run'],
    ['/docs/concepts/space-environment', 'Space environment and simulation'],
    ['/docs/concepts/capabilities', 'Pilot capabilities'],
    ['/docs/examples/conops-imaging', 'Full pipeline imaging to insight'],
    ['https://github.com/DPhi-Space/omnisat-public', 'GitHub'],
  ]) {
    const links = [...home.matchAll(/<a\b[^>]*href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/g)];
    assert(links.some(([, href, text]) => href === route && text.includes(title)), title);
  }

  const guide = await readFile('build/docs/guides/workloads.html', 'utf8');
  assert(!guide.includes('Edit this page'));
  assert(guide.includes('id="recover-a-run-id"'));

  const exported = docs.find(doc => doc.route === '/docs/guides/workloads').markdown;
  assert(exported.includes('#the-programming-model'));
  assert.match(exported, /Recover a Run ID[\s\S]*`run list`[\s\S]*`run history`[\s\S]*`--cursor`/);
  assert.match(exported, /Terminal records are retained for\s+seven days/);
});
