const fs = require('node:fs');
const path = require('node:path');
const {validateManifest, referenceMarkdown, inside} = require('./publication.cjs');
const root = path.resolve(__dirname, '..');
const manifest = require('../publication-manifest.json');
validateManifest(root, manifest, require('../sidebars.js'));
for (const ref of manifest.generatedReferences) {
  const expected = referenceMarkdown(root, ref);
  const target = inside(root, `docs/${ref.document}.md`);
  if (process.argv.includes('--generate')) fs.writeFileSync(target, expected);
  else if (fs.readFileSync(target, 'utf8') !== expected) throw Error(`Stale reference ${ref.document}: npm run content:generate`);
}
for (const id of manifest.documents) {
  const text = fs.readFileSync(inside(root, `docs/${id}.md`), 'utf8');
  for (const match of text.matchAll(/```mermaid\r?\n[\s\S]*?\r?\n```/g)) {
    if (!text.slice(match.index + match[0].length).trimStart().startsWith('**Diagram in words:**')) {
      throw Error(`Diagram explanation missing: ${id}`);
    }
  }
}
