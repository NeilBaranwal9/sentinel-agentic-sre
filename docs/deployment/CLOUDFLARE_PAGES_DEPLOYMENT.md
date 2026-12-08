# Cloudflare Pages Free — Public Static Demo Deployment Guide

Deploy the Sentinel React + TypeScript dashboard on **Cloudflare Pages (Free plan)** for **₹0/month** with zero AWS credentials and zero backend server costs.

> **Important:** Without a hosted backend (`VITE_API_BASE` unset), deploying to Cloudflare Pages serves a **static interactive portfolio demonstration** backed by curated fixtures in [`frontend/src/data/staticDemo.ts`](../../frontend/src/data/staticDemo.ts). Never claim the Cloudflare Pages static demo is running against live AWS accounts.

---

## 1. Pre-Configured Cloudflare Pages Assets

All required frontend assets are committed in [`frontend/`](../../frontend/):
- [`frontend/public/_redirects`](../../frontend/public/_redirects): `/* /index.html 200` for clean SPA routing.
- [`frontend/public/_headers`](../../frontend/public/_headers): Enforces `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy`, and `Content-Security-Policy`.
- **Zero localhost assumptions:** Production Vite bundles only use `import.meta.env.VITE_API_BASE` (empty string by default) and automatically switch to `VITE_STATIC_DEMO` snapshot mode if `VITE_STATIC_DEMO=true` or when no API backend is attached.

---

## 2. Automated GitHub Integration Setup (Cloudflare Dashboard)

1. Push your repository to GitHub (`NeilBaranwal9/sentinel-agentic-sre`).
2. Log into the **Cloudflare Dashboard** (Free plan, no credit card needed for Workers/Pages static sites).
3. Navigate to **Workers & Pages -> Create -> Pages -> Connect to Git**.
4. Select repository **`NeilBaranwal9/sentinel-agentic-sre`** (branch `main`).
5. Configure the **Build Settings** verbatim:

| Setting | Value |
| --- | --- |
| **Framework preset** | `Vite` |
| **Root directory (advanced)** | `frontend` |
| **Build command** | `npm ci && npm run build` |
| **Build output directory** | `dist` |
| **Environment variable (`Production` & `Preview`)** | `VITE_STATIC_DEMO` = `true` |
| **Node version (`NODE_VERSION`)** | `22` |

6. Click **Save and Deploy**. Cloudflare builds `frontend/dist` and assigns a `https://<project>.pages.dev` HTTPS URL.

---

## 3. Manual CLI Upload Option (`wrangler`, Optional)

If you prefer direct static bundle uploads without GitHub integration:

```bash
cd frontend
npm ci
VITE_STATIC_DEMO=true npm run build
npx wrangler pages deploy dist --project-name sentinel-sre-demo
```

---

## 4. Attaching a Self-Hosted Demo API Later (Optional)

If you ever expose a hardened `DEMO_MODE=true` Sentinel backend over HTTPS (e.g., via Cloudflare Tunnel to a local demo machine — never exposing LocalStack `:4566`):
1. Set `VITE_STATIC_DEMO=false` and `VITE_API_BASE=https://api.your-domain.example` in Cloudflare Pages build environment variables.
2. Add your `https://<project>.pages.dev` URL to `CORS_ALLOWED_ORIGINS` on `sentinel-agent`.
3. Keep `OPERATOR_AUTH_REQUIRED=true` and `DEMO_MODE=true` enabled so anonymous internet visitors remain strictly read-only.
