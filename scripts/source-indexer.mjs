import {readFile} from 'node:fs/promises';
import {LocalSearchIndexer} from 'docusaurus-plugin-mcp-server';

// 2.7.2 normalizes repeated blank lines and trailing whitespace inside fences.
// Restore only explicitly approved source blocks before the upstream local indexer
// builds either docs.json or search-index.json. This is not another page extractor.
export default class ApprovedSourceIndexer extends LocalSearchIndexer {
  async indexDocuments(docs) {
    const manifest = JSON.parse(await readFile(new URL('../publication-manifest.json', import.meta.url)));
    for (const ref of manifest.generatedReferences) {
      const doc = docs.find(doc => doc.route === `/docs/${ref.document}`);
      // A fixture may deliberately withdraw a formerly approved reference.
      if (!doc) continue;
      const source = (await readFile(new URL(`../${ref.source}`, import.meta.url), 'utf8')).replace(/\r\n/g, '\n');
      const blocks = [...doc.markdown.matchAll(/^(`{3,})[^\n]*\n([\s\S]*?)^\1\s*$/gm)];
      if (blocks.length !== 1 || blocks[0][2].replace(/\s+/g, ' ').trim() !== source.replace(/\s+/g, ' ').trim()) {
        throw Error(`Approved source differs from rendered reference: ${ref.source}`);
      }
      const match = blocks[0];
      const fence = '`'.repeat(Math.max(3, ...Array.from(source.matchAll(/`+/g), item => item[0].length + 1)));
      const code = `${fence}${ref.language}\n${source}${source.endsWith('\n') ? '' : '\n'}${fence}\n`;
      doc.markdown = doc.markdown.slice(0, match.index) + code + doc.markdown.slice(match.index + match[0].length);
    }
    return super.indexDocuments(docs);
  }
}
