const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
function resolvePath(root, relative) {
  assert(typeof relative === 'string' && relative && !path.isAbsolute(relative) && !relative.includes('\\'), `Invalid path: ${relative}`);
  assert(!relative.split('/').some(part => part === '..' || part === '.' || !part), `Invalid path: ${relative}`);
  return path.resolve(root, relative);
}
function inside(root, relative) {
  const target = resolvePath(root, relative);
  assert(fs.realpathSync(target).startsWith(fs.realpathSync(root) + path.sep), `Path escapes root: ${relative}`);
  assert(fs.statSync(target).isFile(), `Not a file: ${relative}`);
  return target;
}
function referenceDestination(root, ref) {
  const relative = `docs/${ref.document}.md`;
  const target = resolvePath(root, relative);
  // Check every existing component, including dangling symlinks, before mkdir.
  let current = root;
  for (const part of relative.split('/')) {
    current = path.join(current, part);
    const stat = fs.lstatSync(current, {throwIfNoEntry: false});
    if (!stat) break;
    assert(!stat.isSymbolicLink(), `Symlink in reference destination: ${relative}`);
    assert(current === target ? stat.isFile() : stat.isDirectory(), `Invalid reference destination: ${relative}`);
  }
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
function validateManifestStructure(manifest, sidebars) {
  assert.equal(manifest.version, 1);
  assert(Array.isArray(manifest.documents) && manifest.documents.length);
  assert(Array.isArray(manifest.generatedReferences));
  assert.equal(new Set(manifest.documents).size, manifest.documents.length, 'Duplicate document');
  const ids = navigationIds(sidebars);
  for (const id of manifest.documents) {
    assert.equal(typeof id, 'string');
    assert(ids.has(id), `Not navigation-linked: ${id}`);
    resolvePath("/", `docs/${id}.md`);
  }
  const generated = new Set(), sources = new Set();
  for (const ref of manifest.generatedReferences) {
    assert(manifest.documents.includes(ref.document), `Unapproved reference: ${ref.document}`);
    assert(!generated.has(ref.document) && !sources.has(ref.source), 'Duplicate reference or source');
    generated.add(ref.document); sources.add(ref.source);
    assert(typeof ref.source === 'string' && ref.source.startsWith('docs/examples/'), 'Source must be an approved example');
    resolvePath("/", ref.source);
    assert(typeof ref.title === 'string' && ref.title.trim());
    assert(['python', 'dockerfile', 'yaml'].includes(ref.language));
  }
}
function validateInputs(root, manifest, sidebars) {
  validateManifestStructure(manifest, sidebars);
  const generated = new Set(manifest.generatedReferences.map(ref => ref.document));
  for (const ref of manifest.generatedReferences) {
    inside(root, ref.source);
    referenceDestination(root, ref);
    assert(!manifest.documents.some(id => `docs/${id}.md` === ref.source), `Reference source overlaps documentation: ${ref.source}`);
  }
  for (const id of manifest.documents) {
    if (!generated.has(id)) inside(root, `docs/${id}.md`);
  }
}
function validateManifest(root, manifest, sidebars) {
  validateInputs(root, manifest, sidebars);
  for (const id of manifest.documents) inside(root, `docs/${id}.md`);
}
function referenceMarkdown(root, ref) {
  const source = fs.readFileSync(inside(root, ref.source), 'utf8').replace(/\r\n/g, '\n');
  const fence = '`'.repeat(Math.max(3, ...Array.from(source.matchAll(/`+/g), m => m[0].length + 1)));
  return `# ${ref.title}\n\nGenerated from \`${ref.source}\`. Do not edit directly.\n\n[Full-pipeline imaging CONOPS](../README.md)\n\n${fence}${ref.language}\n${source.replace(/\n$/, '')}\n${fence}\n`;
}
function referenceLinks() {
  const root = path.resolve(__dirname, '..');
  const mapping = new Map(require('../publication-manifest.json').generatedReferences.map(ref => [
    path.join(root, ref.source), path.join(root, `docs/${ref.document}.md`),
  ]));
  return (tree, file) => {
    const directory = path.dirname(file.path);
    function visit(node) {
      if (['link', 'definition'].includes(node.type) && typeof node.url === 'string' &&
          !/^(?:[a-z][a-z0-9+.-]*:|\/|#)/i.test(node.url)) {
        const source = node.url.split(/[?#]/, 1)[0];
        const suffix = node.url.slice(source.length);
        const destination = mapping.get(path.resolve(directory, source));
        if (destination) node.url = path.relative(directory, destination).split(path.sep).join('/') + suffix;
      }
      node.children?.forEach(visit);
    }
    visit(tree);
  };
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
module.exports = {referenceLinks, inside, navigationIds, validateInputs, referenceDestination, validateManifest, referenceMarkdown, normalizeRoute, approvedDocuments, validateBundle};
