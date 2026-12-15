# Static export (next.config.mjs: output "export") served by nginx, non-root, port 3000. No Node.js at run time.
#
# NEXT_PUBLIC_API_URL is baked into the client bundle at build time, so it is a build argument and the build
# fails without it (an image must never fall back to http://localhost:8000/api). GIT_SHA becomes the Next build
# id, so the live site shows the commit it runs (/_next/static/<commit>/_buildManifest.js). CI passes both:
#   docker build --build-arg NEXT_PUBLIC_API_URL=https://guessr-api.yildizskylab.com/api/ \
#     --build-arg GIT_SHA=$(git rev-parse HEAD) -t ytuguessr-frontend .
# Local development is unchanged: `npm run dev` still defaults to http://localhost:8000/api (src/lib/api.js).

FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

FROM node:22-alpine AS build
WORKDIR /app
ARG NEXT_PUBLIC_API_URL
ARG GIT_SHA
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL \
    GIT_SHA=$GIT_SHA \
    NEXT_TELEMETRY_DISABLED=1
RUN test -n "$NEXT_PUBLIC_API_URL" || { echo "NEXT_PUBLIC_API_URL build argument is required" >&2; exit 1; }
COPY --from=deps /app/node_modules ./node_modules
COPY . .
RUN npm run build

FROM nginx:1.30.9-alpine-slim@sha256:2192246648c6f5e77d39051cc572201eca0eb006a4bad0347eeab4768415b682 AS run
COPY nginx.conf /etc/nginx/nginx.conf
COPY --from=build /app/out /app/public
USER nginx
EXPOSE 3000
# Swarm (Dokploy) waits for a healthy task before it stops the old one.
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=3 \
  CMD wget -q -O /dev/null http://127.0.0.1:3000/ || exit 1
# The image's entrypoint rewrites its default config; the root filesystem is read-only, so start nginx directly.
ENTRYPOINT ["nginx", "-e", "stderr", "-g", "daemon off;"]
