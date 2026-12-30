# Build context: repo root
FROM node:22-alpine AS deps
RUN corepack enable
WORKDIR /app
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile

FROM deps AS build
COPY . .
# Keep the runtime image copy valid when the app has no static public assets.
RUN mkdir -p public
# Rewrites are resolved at build time (next.config.ts), so the API origin is a build arg.
ARG API_ORIGIN
ENV API_ORIGIN=$API_ORIGIN NEXT_TELEMETRY_DISABLED=1
RUN pnpm build

FROM node:22-alpine
WORKDIR /app
ENV NODE_ENV=production PORT=3000 HOSTNAME=0.0.0.0 NEXT_TELEMETRY_DISABLED=1
RUN addgroup -S helix && adduser -S helix -G helix
COPY --from=build --chown=helix:helix /app/.next/standalone ./
COPY --from=build --chown=helix:helix /app/.next/static ./.next/static
COPY --from=build --chown=helix:helix /app/public ./public
USER helix
EXPOSE 3000
CMD ["node", "server.js"]
