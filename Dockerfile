FROM node:22-alpine@sha256:0e1754758c2df4cfa3e68d59e2e1b7374bb7fd9ea6328eaaacf15cc934af8202 AS build
WORKDIR /site
COPY package.json package-lock.json ./
RUN npm ci
COPY docusaurus.config.js sidebars.js ./
COPY docs ./docs
COPY src ./src
COPY static ./static
RUN npm run docs:build

FROM nginxinc/nginx-unprivileged:stable-alpine@sha256:f5116ed4606f3eb015dd4a8e28cb9b351476dc0ad4bc6e9f93b19cec130cdf03
COPY deployment/nginx.conf /etc/nginx/nginx.conf
COPY --from=build /site/build /usr/share/nginx/html
USER 101:101
EXPOSE 8080
ENTRYPOINT ["nginx"]
CMD ["-g", "daemon off;"]
