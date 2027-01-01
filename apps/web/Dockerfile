FROM node:24-alpine AS deps
WORKDIR /app
RUN corepack enable && corepack prepare pnpm@11.9.0 --activate
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile

FROM node:24-alpine AS builder
WORKDIR /app
RUN corepack enable && corepack prepare pnpm@11.9.0 --activate
COPY --from=deps /app/node_modules ./node_modules
COPY . .
# Rewrites are baked at build time: the default targets the Compose service
# name. Host `pnpm build` runs keep the localhost default from next.config.
ARG API_ORIGIN=http://api:8000
ENV NEXT_TELEMETRY_DISABLED=1 API_ORIGIN=$API_ORIGIN
# Invoke Next directly: `pnpm build` would re-verify/reinstall deps from the
# copied node_modules and fail the image build.
RUN ./node_modules/.bin/next build

FROM node:24-alpine AS runner
WORKDIR /app
RUN corepack enable && corepack prepare pnpm@11.9.0 --activate
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0
RUN addgroup -S muse && adduser -S muse -G muse
COPY --from=builder --chown=muse:muse /app/package.json /app/pnpm-workspace.yaml ./
COPY --from=deps --chown=muse:muse /app/node_modules ./node_modules
COPY --from=builder --chown=muse:muse /app/.next ./.next
COPY --from=builder --chown=muse:muse /app/public ./public
COPY --from=builder --chown=muse:muse /app/next.config.ts ./
USER muse
EXPOSE 3000
CMD ["./node_modules/.bin/next", "start", "--port", "3000", "--hostname", "0.0.0.0"]
