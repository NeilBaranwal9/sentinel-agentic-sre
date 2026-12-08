FROM node:22-alpine AS builder

WORKDIR /app
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund

COPY frontend/ ./
RUN npm run build

FROM nginx:1.27-alpine AS runtime

ENV NGINX_RESOLVER="127.0.0.11" \
    SENTINEL_AGENT_HOST="sentinel-agent:8000" \
    API_GATEWAY_HOST="api-gateway:8001" \
    NGINX_ENVSUBST_FILTER="^NGINX_RESOLVER$|^SENTINEL_AGENT_HOST$|^API_GATEWAY_HOST$"

COPY frontend/nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=builder /app/dist /usr/share/nginx/html

RUN chown -R nginx:nginx /usr/share/nginx/html /var/cache/nginx /var/log/nginx /etc/nginx/conf.d /etc/nginx/templates && \
    touch /var/run/nginx.pid && chown nginx:nginx /var/run/nginx.pid

USER nginx

EXPOSE 3000

HEALTHCHECK --interval=10s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1:3000/health || exit 1

CMD ["nginx", "-g", "daemon off;"]
