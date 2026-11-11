const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
function inside(root, relative) {
  assert(typeof relative === 'string' && relative && !path.isAbsolute(relative) && !relative.includes('\\'), `Invalid path: ${relative}`);
  assert(!relative.split('/').some(part => part === '..' || part === '.' || !part), `Invalid path: ${relative}`);
  const target = path.resolve(root, relative);
  assert(fs.realpathSync(target).startsWith(fs.realpathSync(root) + path.sep), `Path escapes root: ${relative}`);
  return target;
}
function navigationIds(sidebars) {
  const ids = new Set();
  function visit(item) {
    if (typeof item === 'string') ids.add(item);
    else if (Array.isArray(item)) item.forEach(visit);
    else if (item && typeof item === 'object') {
      if (item.type === 'doc') ids.add(item.id);
      if (item.link?.type === 'doc') ids.add(item.link.id);
      if (item.items) visit(item.items);
    }
  }
  Object.values(sidebars).forEach(visit);
  return ids;
}
function validateManifest(root, manifest, sidebars) {
  assert.equal(manifest.version, 1);
  assert(Array.isArray(manifest.documents) && manifest.documents.length);
  assert(Array.isArray(manifest.generatedReferences));
  assert.equal(new Set(manifest.documents).size, manifest.documents.length, 'Duplicate document');
  const ids = navigationIds(sidebars);
  for (const id of manifest.documents) {
    assert.equal(typeof id, 'string');
    assert(ids.has(id), `Not navigation-linked: ${id}`);
    inside(root, `docs/${id}.md`);
  }
  const generated = new Set(), sources = new Set();
  for (const ref of manifest.generatedReferences) {
    assert(manifest.documents.includes(ref.document), `Unapproved reference: ${ref.document}`);
    assert(!generated.has(ref.document) && !sources.has(ref.source), 'Duplicate reference or source');
    generated.add(ref.document); sources.add(ref.source);
    assert(ref.source.startsWith('docs/examples/'), 'Source must be an approved example');
    inside(root, ref.source);
    assert(typeof ref.title === 'string' && ref.title.trim());
    assert(['python', 'dockerfile', 'yaml'].includes(ref.language));
  }
}
function referenceMarkdown(root, ref) {
  const source = fs.readFileSync(inside(root, ref.source), 'utf8').replace(/\r\n/g, '\n');
  const fence = '`'.repeat(Math.max(3, ...Array.from(source.matchAll(/`+/g), m => m[0].length + 1)));
  return `# ${ref.title}\n\nGenerated from \`${ref.source}\`. Do not edit directly.\n\n[Full-pipeline imaging CONOPS](../README.md)\n\n${fence}${ref.language}\n${source.replace(/\n$/, '')}\n${fence}\n`;
}
function normalizeRoute(route) {
  assert(typeof route === 'string' && route.startsWith('/docs/'), `Invalid doc route: ${route}`);
  assert(!/[\\?#%]/.test(route) && !route.split('/').includes('..'), `Invalid doc route: ${route}`);
  return route.replace(/\/$/, '');
}
function approvedDocuments(manifest, documents) {
  const routes = new Set();
  return manifest.documents.map(id => {
    const matches = documents.filter(doc => doc.id === id);
    assert.equal(matches.length, 1, `Missing or ambiguous approved document: ${id}`);
    const doc = matches[0];
    assert(!doc.draft && !doc.unlisted && doc.sidebar, `Not public navigation content: ${id}`);
    const normalized = normalizeRoute(doc.permalink);
    assert(!routes.has(normalized), `Duplicate route: ${normalized}`);
    routes.add(normalized);
    return {id, route: doc.permalink, normalized};
  });
}
function validateBundle(bundle, approved) {
  const docs = Object.values(bundle.docs);
  assert.equal(docs.length, approved.length, 'Publication document count mismatch');
  const expected = new Set(approved.map(doc => doc.normalized));
  const actual = new Set(docs.map(doc => normalizeRoute(doc.route)));
  assert.equal(actual.size, docs.length, 'Duplicate extracted route');
  assert.deepEqual(actual, expected, 'Extracted routes differ from approval');
  for (const doc of docs) {
    assert(typeof doc.title === 'string' && doc.title.trim(), `Missing title: ${doc.route}`);
    assert(typeof doc.markdown === 'string' && doc.markdown.trim(), `Missing Markdown: ${doc.route}`);
  }
}
module.exports = {inside, navigationIds, validateManifest, referenceMarkdown, normalizeRoute, approvedDocuments, validateBundle};
