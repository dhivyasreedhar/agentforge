# Pinned base image — bump deliberately, not by floating on a tag like "slim".
FROM node:22.11-slim AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .
# NEXT_PUBLIC_* values are baked in at build time (they end up in the client
# bundle) — the compose service passes the real one as a build arg.
ARG NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
ENV NEXT_PUBLIC_API_BASE_URL=${NEXT_PUBLIC_API_BASE_URL}
RUN npm run build

FROM node:22.11-slim AS run

WORKDIR /app
ENV NODE_ENV=production

# `output: "standalone"` (next.config.ts) traces exactly the files a production
# server needs, so the runtime image never installs the full node_modules tree.
COPY --from=build /app/.next/standalone ./
COPY --from=build /app/.next/static ./.next/static
COPY --from=build /app/public ./public

EXPOSE 3000
CMD ["node", "server.js"]
