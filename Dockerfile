FROM node:22-alpine@sha256:0e1754758c2df4cfa3e68d59e2e1b7374bb7fd9ea6328eaaacf15cc934af8202 AS build
WORKDIR /site
COPY package.json package-lock.json ./
RUN npm ci
COPY docusaurus.config.js sidebars.js ./
COPY publication-manifest.json ./
COPY docs ./docs
COPY src ./src
COPY static ./static
COPY scripts/content.cjs ./scripts/content.cjs
COPY scripts/publication-plugin.cjs ./scripts/publication-plugin.cjs
COPY scripts/publication.cjs ./scripts/publication.cjs
COPY scripts/source-indexer.mjs ./scripts/source-indexer.mjs
RUN npm run docs:build
COPY tests/docs ./tests/docs
COPY server.mjs ./server.mjs
COPY runtime/package.json ./runtime/package.json
RUN npm run test:content && npm run test:mcp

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
COPY server.mjs ./server.mjs
USER 101:101
EXPOSE 8080
CMD ["node", "server.mjs"]
