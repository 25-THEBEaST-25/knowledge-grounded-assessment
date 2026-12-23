# SNAPTIX frontend. Build from the repository root:
#   docker build -f deploy/frontend.Dockerfile --build-arg NEXT_PUBLIC_API_URL=https://api.snaptix.example.edu -t snaptix-frontend .
# NEXT_PUBLIC_API_URL is fixed into the build: rebuild when the API address changes.
FROM node:22-alpine AS build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend ./
ARG NEXT_PUBLIC_API_URL
RUN test -n "$NEXT_PUBLIC_API_URL" || (echo "Set --build-arg NEXT_PUBLIC_API_URL" >&2; exit 1)
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL NEXT_TELEMETRY_DISABLED=1
RUN npm run build && npm prune --omit=dev

FROM node:22-alpine
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1
COPY --from=build --chown=node /app/package.json /app/next.config.ts ./
COPY --from=build --chown=node /app/node_modules node_modules
COPY --from=build --chown=node /app/.next .next
COPY --from=build --chown=node /app/public public
USER node
EXPOSE 3000
CMD ["npx", "next", "start", "-H", "0.0.0.0", "-p", "3000"]
