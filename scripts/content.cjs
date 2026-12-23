const fs = require('node:fs');
const path = require('node:path');
const {validateInputs, validateManifest, referenceMarkdown, referenceDestination, inside} = require('./publication.cjs');

function validateDiagrams(root, ids) {
  for (const id of ids) {
    const text = fs.readFileSync(inside(root, `docs/${id}.md`), 'utf8');
    for (const match of text.matchAll(/```mermaid\r?\n[\s\S]*?\r?\n```/g)) {
      if (!text.slice(match.index + match[0].length).trimStart().startsWith('**Diagram in words:**')) {
        throw Error(`Diagram explanation missing: ${id}`);
      }
    }
  }
}

function prepareDocumentation(root, manifest, sidebars, generate = false) {
  validateInputs(root, manifest, sidebars);
  const generated = new Set(manifest.generatedReferences.map(ref => ref.document));
  validateDiagrams(root, manifest.documents.filter(id => !generated.has(id)));
  for (const ref of manifest.generatedReferences) {
    const expected = referenceMarkdown(root, ref);
    const target = referenceDestination(root, ref);
    if (generate) {
      if (!fs.existsSync(target) || fs.readFileSync(target, 'utf8') !== expected) {
        fs.mkdirSync(path.dirname(target), {recursive: true});
        fs.writeFileSync(target, expected);
      }
    } else if (fs.readFileSync(target, 'utf8') !== expected) {
      throw Error(`Stale reference ${ref.document}: npm run content:generate`);
    }
  }
  validateManifest(root, manifest, sidebars);
  validateDiagrams(root, manifest.documents);
}

if (require.main === module) {
  prepareDocumentation(path.resolve(__dirname, '..'), require('../publication-manifest.json'),
    require('../sidebars.js'), process.argv.includes('--generate'));
}
module.exports = {prepareDocumentation};
