FROM node:22-alpine@sha256:0e1754758c2df4cfa3e68d59e2e1b7374bb7fd9ea6328eaaacf15cc934af8202 AS build
WORKDIR /site
COPY package.json package-lock.json ./
RUN npm ci
COPY docusaurus.config.js sidebars.js ./
COPY publication-manifest.json ./
COPY docs ./docs
COPY src/css ./src/css
COPY src/pages ./src/pages
COPY src/components ./src/components
COPY .publication ./.publication
COPY cli-compatibility-policy.json ./
COPY static ./static
COPY scripts/content.cjs ./scripts/content.cjs
COPY scripts/publication-plugin.cjs ./scripts/publication-plugin.cjs
COPY scripts/publication.cjs ./scripts/publication.cjs
COPY scripts/source-indexer.mjs ./scripts/source-indexer.mjs
COPY scripts/publication-status.cjs scripts/check_cli_compatibility.py scripts/current_guidance.py ./scripts/
COPY tests/docs ./tests/docs
COPY runtime/package.json runtime/package-lock.json ./runtime/
COPY server.mjs mcp-worker.mjs docs-server-config.mjs ./
RUN npm run docs:build:prepared
RUN npm run test:content && npm run test:mcp && npm run test:hardening

FROM node:22-alpine@sha256:0e1754758c2df4cfa3e68d59e2e1b7374bb7fd9ea6328eaaacf15cc934af8202 AS runtime-dependencies
WORKDIR /site
COPY runtime/package.json runtime/package-lock.json ./
# The plugin's non-runtime Docusaurus type peer otherwise pulls webpack/MDX
# into the serving image. Runtime peers (zod) are explicitly pinned above.
RUN npm ci --omit=dev --omit=optional --ignore-scripts --legacy-peer-deps

FROM node:22-alpine@sha256:0e1754758c2df4cfa3e68d59e2e1b7374bb7fd9ea6328eaaacf15cc934af8202
WORKDIR /site
COPY --from=build /site/build ./build
COPY --from=runtime-dependencies /site/node_modules ./node_modules
COPY server.mjs mcp-worker.mjs docs-server-config.mjs ./
USER 101:101
EXPOSE 8080
CMD ["node", "server.mjs"]
