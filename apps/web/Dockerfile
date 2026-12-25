FROM node:22-alpine AS build
WORKDIR /build
RUN corepack enable
COPY package.json pnpm-workspace.yaml pnpm-lock.yaml ./
COPY apps/web/package.json apps/web/package.json
RUN pnpm install --frozen-lockfile
COPY apps/web apps/web
COPY assets/manifest.json assets/manifest.json
RUN pnpm build
FROM caddy:2.10-alpine
COPY --from=build /build/apps/web/dist /srv
COPY infrastructure/Caddyfile /etc/caddy/Caddyfile
USER 10001:10001
