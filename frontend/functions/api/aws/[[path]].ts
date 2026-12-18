export interface Env {
  AWS_LAMBDA_FUNCTION_URL?: string;
  AWS_ACCESS_KEY_ID?: string;
  AWS_SECRET_ACCESS_KEY?: string;
  AWS_SESSION_TOKEN?: string;
  AWS_REGION?: string;
  ALLOWED_ORIGIN?: string;
  ALLOW_LOCALHOST_CORS?: string;
  RATE_LIMIT_PER_MIN?: string;
}

export interface PagesContextLike {
  request: Request;
  env: Env;
  params: { path?: string | string[] };
}

const MAX_BODY_BYTES = 4096;
const EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855";

const ALLOWED_ROUTES: Record<string, ReadonlySet<string>> = {
  GET: new Set([
    "/status",
    "/s3/objects",
    "/s3/object",
    "/sqs/status",
    "/sns/status",
    "/lambda/status",
    "/dynamodb/incidents",
    "/iam/policies",
    "/cloudwatch/telemetry",
  ]),
  POST: new Set(["/pipeline/run", "/sqs/simulate-dlq", "/lambda/invoke"]),
};

const ALLOWED_SCENARIOS = new Set(["demo-db-pool", "demo-latency-spike", "demo-picoblocks-ts"]);

const rateWindowByIp = new Map<string, number[]>();

function encodeRfc3986(value: string): string {
  return encodeURIComponent(value).replace(
    /[!'()*]/g,
    (ch) => `%${ch.charCodeAt(0).toString(16).toUpperCase()}`
  );
}

function toHex(bytes: ArrayBuffer): string {
  return Array.from(new Uint8Array(bytes))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

async function sha256Hex(data: string): Promise<string> {
  if (!data) return EMPTY_SHA256;
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(data));
  return toHex(buf);
}

async function hmacSha256(key: ArrayBuffer, message: string): Promise<ArrayBuffer> {
  const cryptoKey = await crypto.subtle.importKey(
    "raw",
    key,
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"]
  );
  return crypto.subtle.sign("HMAC", cryptoKey, new TextEncoder().encode(message));
}

function formatAmzTimestamps(now: Date): { amzDate: string; dateStamp: string } {
  const iso = now.toISOString().replace(/[:-]|\.\d{3}/g, "");
  return {
    amzDate: iso,
    dateStamp: iso.slice(0, 8),
  };
}

function canonicalizePath(pathname: string): string {
  if (!pathname || pathname === "/") return "/";
  return pathname
    .split("/")
    .map((segment) => encodeRfc3986(decodeURIComponent(segment)))
    .join("/");
}

function canonicalizeQuery(searchParams: URLSearchParams): string {
  const entries = Array.from(searchParams.entries()).map(
    ([k, v]) => [encodeRfc3986(k), encodeRfc3986(v)] as const
  );
  entries.sort(([k1, v1], [k2, v2]) =>
    k1 === k2 ? (v1 < v2 ? -1 : v1 > v2 ? 1 : 0) : k1 < k2 ? -1 : 1
  );
  return entries.map(([k, v]) => `${k}=${v}`).join("&");
}

export async function signAwsRequestV4(opts: {
  method: string;
  targetUrl: string;
  body: string;
  region: string;
  service?: string;
  accessKeyId: string;
  secretAccessKey: string;
  sessionToken?: string;
  now?: Date;
}): Promise<Record<string, string>> {
  const url = new URL(opts.targetUrl);
  const service = opts.service ?? "lambda";
  const { amzDate, dateStamp } = formatAmzTimestamps(opts.now ?? new Date());
  const payloadHash = await sha256Hex(opts.body);

  const headerPairs: [string, string][] = [
    ["host", url.host],
    ["x-amz-content-sha256", payloadHash],
    ["x-amz-date", amzDate],
  ];
  if (opts.sessionToken) {
    headerPairs.push(["x-amz-security-token", opts.sessionToken]);
  }
  headerPairs.sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));

  const canonicalHeaders = headerPairs.map(([k, v]) => `${k}:${v.trim()}\n`).join("");
  const signedHeaders = headerPairs.map(([k]) => k).join(";");

  const canonicalRequest = [
    opts.method.toUpperCase(),
    canonicalizePath(url.pathname),
    canonicalizeQuery(url.searchParams),
    canonicalHeaders,
    signedHeaders,
    payloadHash,
  ].join("\n");

  const canonicalHash = await sha256Hex(canonicalRequest);
  const scope = `${dateStamp}/${opts.region}/${service}/aws4_request`;
  const stringToSign = ["AWS4-HMAC-SHA256", amzDate, scope, canonicalHash].join("\n");

  const enc = new TextEncoder();
  const rawSecretBytes = Uint8Array.from(enc.encode(`AWS4${opts.secretAccessKey}`));
  const kDate = await hmacSha256(rawSecretBytes.buffer, dateStamp);
  const kRegion = await hmacSha256(kDate, opts.region);
  const kService = await hmacSha256(kRegion, service);
  const kSigning = await hmacSha256(kService, "aws4_request");
  const sigHex = toHex(await hmacSha256(kSigning, stringToSign));

  const headers: Record<string, string> = {
    "x-amz-date": amzDate,
    "x-amz-content-sha256": payloadHash,
    Authorization: `AWS4-HMAC-SHA256 Credential=${opts.accessKeyId}/${scope}, SignedHeaders=${signedHeaders}, Signature=${sigHex}`,
  };
  if (opts.sessionToken) {
    headers["x-amz-security-token"] = opts.sessionToken;
  }
  if (opts.body) {
    headers["Content-Type"] = "application/json";
  }
  return headers;
}

export function normalizeAwsSubpath(requestUrl: string): string {
  const path = new URL(requestUrl).pathname.replace(/\/+$/, "") || "/";
  if (path === "/api/aws") return "/";
  if (path.startsWith("/api/aws/")) return path.slice("/api/aws".length);
  return path;
}

export function isRouteAllowed(method: string, subpath: string): boolean {
  const set = ALLOWED_ROUTES[method.toUpperCase()];
  return Boolean(set && set.has(subpath));
}

export function resolveAllowedOrigin(request: Request, env: Env): string | null {
  const origin = request.headers.get("Origin");
  if (!origin) return null;

  const reqHost = new URL(request.url).origin;
  if (origin === reqHost) return origin;

  const configured = (env.ALLOWED_ORIGIN ?? "")
    .split(",")
    .map((o) => o.trim().replace(/\/+$/, ""))
    .filter(Boolean);
  if (configured.includes(origin)) return origin;

  try {
    const parsed = new URL(origin);
    if (parsed.protocol === "https:" && parsed.hostname.endsWith(".pages.dev")) {
      return origin;
    }
    if (
      env.ALLOW_LOCALHOST_CORS === "true" &&
      (parsed.hostname === "localhost" || parsed.hostname === "127.0.0.1")
    ) {
      return origin;
    }
  } catch {
    return null;
  }
  return null;
}

function checkRateLimit(clientIp: string, isPost: boolean, env: Env): boolean {
  const now = Date.now();
  const cutoff = now - 60_000;
  const maxPerMin = Number.parseInt(env.RATE_LIMIT_PER_MIN ?? "45", 10) || 45;
  const effectiveMax = isPost ? Math.max(10, Math.floor(maxPerMin / 2)) : maxPerMin;

  const key = `${clientIp}:${isPost ? "W" : "R"}`;
  const existing = (rateWindowByIp.get(key) ?? []).filter((ts) => ts > cutoff);
  if (existing.length >= effectiveMax) {
    rateWindowByIp.set(key, existing);
    return false;
  }
  existing.push(now);
  rateWindowByIp.set(key, existing);
  if (rateWindowByIp.size > 500) {
    for (const [k, stamps] of rateWindowByIp.entries()) {
      if (stamps.every((s) => s <= cutoff)) rateWindowByIp.delete(k);
    }
  }
  return true;
}

function jsonResp(
  status: number,
  payload: unknown,
  allowedOrigin: string | null
): Response {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    Vary: "Origin",
  };
  if (allowedOrigin) {
    headers["Access-Control-Allow-Origin"] = allowedOrigin;
    headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS";
    headers["Access-Control-Allow-Headers"] = "Content-Type";
  }
  return new Response(JSON.stringify(payload), { status, headers });
}

const CACHE_TTL_SECONDS = 20;
const INVALIDATE_GET_PATHS = [
  "/status",
  "/s3/objects",
  "/sqs/status",
  "/sns/status",
  "/dynamodb/incidents",
  "/cloudwatch/telemetry",
  "/lambda/status",
];

function getDefaultCache(): Cache | null {
  try {
    if (typeof caches !== "undefined" && "default" in caches) {
      return (caches as unknown as { default: Cache }).default;
    }
  } catch {
    // Cache API unavailable in unit test environment
  }
  return null;
}

function buildCacheRequest(subpath: string, search: string): Request {
  return new Request(`https://sentinel-aws-cache.internal/api/aws${subpath}${search}`, {
    method: "GET",
  });
}

async function fetchWith429Retry(
  fetchFn: typeof fetch,
  url: string,
  init: RequestInit
): Promise<Response> {
  const maxAttempts = 3;
  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    const resp = await fetchFn(url, init);
    if (resp.status !== 429 || attempt === maxAttempts - 1) {
      return resp;
    }
    const baseMs = attempt === 0 ? 150 : 350;
    const jitterMs = Math.floor(Math.random() * 150);
    await new Promise((resolve) => setTimeout(resolve, baseMs + jitterMs));
  }
  return fetchFn(url, init);
}

export async function handleAwsProxyRequest(
  request: Request,
  env: Env,
  fetchFn: typeof fetch = fetch
): Promise<Response> {
  const originHeader = request.headers.get("Origin");
  const allowedOrigin = resolveAllowedOrigin(request, env);

  if (originHeader && !allowedOrigin) {
    return jsonResp(403, { error: "Origin not permitted by Sentinel CORS policy." }, null);
  }

  if (request.method.toUpperCase() === "OPTIONS") {
    return new Response(null, {
      status: 204,
      headers: {
        ...(allowedOrigin
          ? {
              "Access-Control-Allow-Origin": allowedOrigin,
              "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
              "Access-Control-Allow-Headers": "Content-Type",
              "Access-Control-Max-Age": "600",
            }
          : {}),
        Vary: "Origin",
      },
    });
  }

  const subpath = normalizeAwsSubpath(request.url);
  if (!isRouteAllowed(request.method, subpath)) {
    return jsonResp(
      403,
      { error: `Route ${request.method.toUpperCase()} /api/aws${subpath} is not allowlisted.` },
      allowedOrigin
    );
  }

  const clientIp = request.headers.get("CF-Connecting-IP") ?? "unknown";
  const isPost = request.method.toUpperCase() === "POST";
  if (!checkRateLimit(clientIp, isPost, env)) {
    const resp = jsonResp(
      429,
      { error: "Rate limit exceeded on public AWS demo gateway. Retry shortly." },
      allowedOrigin
    );
    resp.headers.set("Retry-After", "60");
    return resp;
  }

  let bodyText = "";
  if (isPost) {
    const contentLen = Number.parseInt(request.headers.get("Content-Length") ?? "0", 10);
    if (Number.isFinite(contentLen) && contentLen > MAX_BODY_BYTES) {
      return jsonResp(413, { error: "Request body exceeds 4096-byte limit." }, allowedOrigin);
    }
    bodyText = await request.text();
    if (new TextEncoder().encode(bodyText).byteLength > MAX_BODY_BYTES) {
      return jsonResp(413, { error: "Request body exceeds 4096-byte limit." }, allowedOrigin);
    }
    if (bodyText.trim()) {
      let parsed: Record<string, unknown>;
      try {
        const raw = JSON.parse(bodyText);
        if (typeof raw !== "object" || raw === null || Array.isArray(raw)) {
          throw new Error("Body must be JSON object.");
        }
        parsed = raw as Record<string, unknown>;
      } catch {
        return jsonResp(400, { error: "Malformed JSON request payload." }, allowedOrigin);
      }

      if (subpath === "/pipeline/run" || subpath === "/lambda/invoke") {
        const sid = String(parsed.scenario_id ?? "demo-db-pool").trim();
        if (!ALLOWED_SCENARIOS.has(sid)) {
          return jsonResp(
            400,
            { error: `Scenario '${sid}' is not allowlisted.` },
            allowedOrigin
          );
        }
        if (
          subpath === "/lambda/invoke" &&
          parsed.force_error !== undefined &&
          typeof parsed.force_error !== "boolean"
        ) {
          return jsonResp(400, { error: "force_error must be a boolean." }, allowedOrigin);
        }
      }
    }
  }

  const baseFnUrl = (env.AWS_LAMBDA_FUNCTION_URL ?? "").trim().replace(/\/+$/, "");
  const accessKeyId = (env.AWS_ACCESS_KEY_ID ?? "").trim();
  const secretAccessKey = (env.AWS_SECRET_ACCESS_KEY ?? "").trim();
  const region = (env.AWS_REGION ?? "").trim() || "us-east-1";

  if (!baseFnUrl || !accessKeyId || !secretAccessKey) {
    return jsonResp(
      503,
      {
        error: "Live AWS Lambda Function URL or Cloudflare signing secrets are not configured.",
        provider: "aws",
        emulator: false,
        healthy: false,
      },
      allowedOrigin
    );
  }

  const reqUrl = new URL(request.url);
  const upstreamUrl = `${baseFnUrl}/api/aws${subpath}${reqUrl.search}`;
  const isGet = !isPost && request.method.toUpperCase() === "GET";
  const cache = getDefaultCache();
  const cacheReq = isGet ? buildCacheRequest(subpath, reqUrl.search) : null;

  if (cache && cacheReq) {
    const cached = await cache.match(cacheReq);
    if (cached) {
      const cachedText = await cached.text();
      try {
        const resp = jsonResp(200, cachedText ? JSON.parse(cachedText) : {}, allowedOrigin);
        resp.headers.set("X-Sentinel-Cache", "HIT");
        return resp;
      } catch {
        // Fall through to live upstream on malformed cache entry
      }
    }
  }

  try {
    const signedHeaders = await signAwsRequestV4({
      method: request.method.toUpperCase(),
      targetUrl: upstreamUrl,
      body: bodyText,
      region,
      service: "lambda",
      accessKeyId,
      secretAccessKey,
      sessionToken: env.AWS_SESSION_TOKEN?.trim() || undefined,
    });

    const upstreamResp = await fetchWith429Retry(fetchFn, upstreamUrl, {
      method: request.method.toUpperCase(),
      headers: signedHeaders,
      body: isPost && bodyText ? bodyText : undefined,
    });

    const text = await upstreamResp.text();
    let payload: unknown;
    try {
      payload = text ? JSON.parse(text) : {};
    } catch {
      payload = { error: text || upstreamResp.statusText, provider: "aws", emulator: false };
    }

    if (cache && upstreamResp.ok) {
      if (cacheReq) {
        await cache.put(
          cacheReq,
          new Response(JSON.stringify(payload), {
            status: 200,
            headers: {
              "Content-Type": "application/json",
              "Cache-Control": `public, max-age=${CACHE_TTL_SECONDS}`,
            },
          })
        );
      } else if (isPost) {
        await Promise.all(
          INVALIDATE_GET_PATHS.map((p) => cache.delete(buildCacheRequest(p, "")))
        );
      }
    }

    const resp = jsonResp(upstreamResp.status, payload, allowedOrigin);
    if (isGet) resp.headers.set("X-Sentinel-Cache", "MISS");
    return resp;
  } catch (err) {
    return jsonResp(
      502,
      {
        error: err instanceof Error ? err.message : "Upstream AWS Lambda invocation failed.",
        provider: "aws",
        emulator: false,
        healthy: false,
      },
      allowedOrigin
    );
  }
}

export async function onRequest(context: PagesContextLike): Promise<Response> {
  return handleAwsProxyRequest(context.request, context.env);
}
