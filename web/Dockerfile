# Maga for Family (the son's web app). Build from web/: docker build web/
FROM oven/bun:1.3.14-slim AS build
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
COPY package.json bun.lock ./
RUN --mount=type=cache,target=/root/.bun/install/cache bun install --frozen-lockfile
COPY . .
RUN bun run build
# Works with or without `output: "standalone"` in next.config.ts: standalone ships only its own server,
# otherwise the app ships with its production deps.
RUN --mount=type=cache,target=/root/.bun/install/cache \
    if [ -d .next/standalone ]; then \
      mkdir /out && cp -r .next/standalone/. /out/ && cp -r .next/static /out/.next/static; \
    else \
      rm -rf node_modules && bun install --frozen-lockfile --production && mkdir /out && cp -r . /out/; \
    fi

FROM oven/bun:1.3.14-slim
WORKDIR /app
# MAGA_WEB_OPEN=1 lifts the tailnet gate in proxy.ts: the app has no login, so publish it on 127.0.0.1 only.
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3100 HOSTNAME=0.0.0.0 \
    MAGA_BACKEND=http://backend:8700 MAGA_WEB_OPEN=1
COPY --from=build --chown=bun:bun /out ./
USER bun
EXPOSE 3100
CMD ["sh", "-c", "if [ -f server.js ]; then exec bun server.js; else exec bun run start; fi"]
