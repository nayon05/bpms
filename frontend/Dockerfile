# syntax=docker/dockerfile:1
# Static build served by unprivileged nginx. Status: written, never built (no Docker in the authoring environment).
# Needs frontend/package-lock.json (`npm install` creates it; commit it): `npm ci` refuses to run without one.
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .

# Build-time settings. An EMPTY value must not reach Vite: the app uses `?? default`, and "" is not nullish, so an empty
# VITE_MAP_TILE_URL would disable the default map tiles. Only non-empty values are written.
ARG VITE_API_BASE_URL=/api/v1
ARG VITE_MAP_TILE_URL=
ARG VITE_MAP_ATTRIBUTION=
RUN echo "VITE_API_BASE_URL=${VITE_API_BASE_URL}" > .env.production \
    && if [ -n "${VITE_MAP_TILE_URL}" ]; then echo "VITE_MAP_TILE_URL=${VITE_MAP_TILE_URL}" >> .env.production; fi \
    && if [ -n "${VITE_MAP_ATTRIBUTION}" ]; then echo "VITE_MAP_ATTRIBUTION=${VITE_MAP_ATTRIBUTION}" >> .env.production; fi \
    && npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine
COPY nginx/security-headers.conf /etc/nginx/snippets/security-headers.conf
COPY nginx/default.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --retries=5 CMD ["wget", "-qO-", "http://127.0.0.1:8080/healthz"]
