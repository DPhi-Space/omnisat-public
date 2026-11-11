const fs = require('node:fs/promises');
const path = require('node:path');
const os = require('node:os');
const {validateManifest, approvedDocuments, validateBundle} = require('./publication.cjs');
module.exports = async function(context) {
  const status = require('./publication-status.cjs').loadStatus();
  const upstream = (await import('docusaurus-plugin-mcp-server')).default(context, {
    skills: false, mdxComponents: false, server: {name: 'omnicloud-docs', version: '1.0.0'},
    indexers: ['./scripts/source-indexer.mjs'],
  });
  const manifest = require('../publication-manifest.json');
  validateManifest(context.siteDir, manifest, require('../sidebars.js'));
  let approved;
  return {
    ...upstream,
    name: 'approved-mcp-publication',
    async allContentLoaded(args) {
      await upstream.allContentLoaded?.(args);
      const documents = args.allContent['docusaurus-plugin-content-docs'].default.loadedVersions.flatMap(v => v.docs);
      approved = approvedDocuments(manifest, documents);
    },
    async postBuild(args) {
      await fs.rm(path.join(args.outDir, 'agent-content'), {recursive: true, force: true});
      await fs.rm(path.join(args.outDir, 'mcp'), {recursive: true, force: true});
      const stage = await fs.mkdtemp(path.join(os.tmpdir(), 'docs-publication-'));
      try {
        for (const {normalized} of approved) {
          const relative = normalized.slice(1) + '.html';
          const target = path.join(stage, relative);
          await fs.mkdir(path.dirname(target), {recursive: true});
          await fs.copyFile(path.join(args.outDir, relative), target);
        }
        await upstream.postBuild({...args, outDir: stage});
        const bundle = JSON.parse(await fs.readFile(path.join(stage, 'mcp/bundle.json'), 'utf8'));
        validateBundle(bundle, approved);
        const output = path.join(stage, 'agent-content');
        const entries = [];
        for (const {id, route, normalized} of approved) {
          const doc = Object.values(bundle.docs).find(d => d.route.replace(/\/$/, '') === normalized);
          const relative = `pages/${id}.md`;
          await fs.mkdir(path.dirname(path.join(output, relative)), {recursive: true});
          await fs.writeFile(path.join(output, relative), doc.markdown);
          const reference = manifest.generatedReferences.find(ref => ref.document === id);
          entries.push({id, title: doc.title, path: relative, websitePath: route,
            ...(reference ? {sourcePath: reference.source, kind: 'approved-example-source'} : {})});
        }
        await fs.writeFile(path.join(output, 'index.json'), JSON.stringify({version: 1, documentationRevision: status.documentationRevision, publicationVerification: status.publicationVerification, statusPath: '/agent-content/status.json', documents: entries}, null, 2) + '\n');
        await fs.writeFile(path.join(output, 'status.json'), JSON.stringify(status, null, 2) + '\n');
        for (const name of ['check_cli_compatibility.py', 'current_guidance.py']) await fs.copyFile(path.join(context.siteDir, 'scripts', name), path.join(output, name));
        await fs.cp(output, path.join(args.outDir, 'agent-content'), {recursive: true});
        await fs.cp(path.join(stage, 'mcp'), path.join(args.outDir, 'mcp'), {recursive: true});
      } finally {await fs.rm(stage, {recursive: true, force: true});}
    },
  };
};
