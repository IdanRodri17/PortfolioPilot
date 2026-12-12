# Targets:
#   dev  (docker compose): next dev with hot reload, source bind-mounted.
#   prod (default, for the server): next build -> standalone server, non-root.
# NEXT_PUBLIC_API_BASE_URL is baked into the browser bundle at build time:
#   docker build --build-arg NEXT_PUBLIC_API_BASE_URL=https://api.example.com \
#     -t portfoliopilot-frontend ./frontend
# Runtime env (AUTH_SECRET, INTERNAL_API_BASE_URL, AUTH_TRUST_HOST) is passed
# to the container as usual.
FROM node:22-slim AS deps
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm ci


FROM deps AS dev
COPY . .
EXPOSE 3000
CMD ["npm", "run", "dev", "--", "--hostname", "0.0.0.0", "--port", "3000"]


FROM deps AS build
COPY . .
ARG NEXT_PUBLIC_API_BASE_URL
ENV NEXT_PUBLIC_API_BASE_URL=$NEXT_PUBLIC_API_BASE_URL \
    NEXT_TELEMETRY_DISABLED=1
RUN npm run build


FROM node:22-slim AS prod
WORKDIR /app
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
COPY --from=build --chown=node:node /app/public ./public
USER node
EXPOSE 3000
CMD ["node", "server.js"]
