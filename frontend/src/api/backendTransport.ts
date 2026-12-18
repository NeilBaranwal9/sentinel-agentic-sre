import { getStoredApiBaseUrl, setStoredApiBaseUrl } from "../lib/workspaceStore";

const ENV_API_BASE = String(
  import.meta.env.VITE_API_BASE ?? import.meta.env.VITE_API_BASE_URL ?? "",
)
  .trim()
  .replace(/\/+$/, "");

export const AWS_LIVE_ENABLED =
  String(import.meta.env.VITE_AWS_LIVE ?? "").toLowerCase() === "true";

let cachedBackendState: { checkedAt: number; reachable: boolean; baseUrl: string } | null = null;
const BACKEND_CHECK_TTL_MS = 15_000;

export function isAwsLiveMode(): boolean {
  return AWS_LIVE_ENABLED;
}

export function isStaticDemoActive(): boolean {
  return cachedBackendState ? !cachedBackendState.reachable : true;
}

export function getEffectiveApiBaseUrl(): string {
  return getStoredApiBaseUrl() || ENV_API_BASE;
}

export function resolveApiUrl(path: string, baseUrl: string): string {
  if (!baseUrl) return path;
  if (path.startsWith("/api/sentinel/")) {
    return `${baseUrl}${path.slice("/api/sentinel".length)}`;
  }
  return `${baseUrl}${path}`;
}

function shouldProbeDefaultProxy(customBase: string): boolean {
  if (customBase || typeof window === "undefined") return false;
  const host = window.location.hostname;
  return (host === "localhost" || host === "127.0.0.1") && window.location.port === "3000";
}

function getFreshCachedHealth(customBase: string) {
  if (!cachedBackendState) return null;
  if (cachedBackendState.baseUrl !== customBase) return null;
  if (Date.now() - cachedBackendState.checkedAt >= BACKEND_CHECK_TTL_MS) return null;
  return { reachable: cachedBackendState.reachable, baseUrl: cachedBackendState.baseUrl };
}

export async function probeBackendHealth(
  force = false,
  overrideUrl?: string,
): Promise<{ reachable: boolean; baseUrl: string; error?: string }> {
  const customBase = (overrideUrl !== undefined ? overrideUrl : getEffectiveApiBaseUrl())
    .trim()
    .replace(/\/+$/, "");

  if (!force && overrideUrl === undefined) {
    const cached = getFreshCachedHealth(customBase);
    if (cached) return cached;
  }

  if (!customBase && !shouldProbeDefaultProxy(customBase)) {
    cachedBackendState = { checkedAt: Date.now(), reachable: false, baseUrl: "" };
    return { reachable: false, baseUrl: "" };
  }

  const healthUrl = customBase ? `${customBase}/health` : "/api/sentinel/health";
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), 2200);
  try {
    const res = await fetch(healthUrl, {
      method: "GET",
      cache: "no-store",
      credentials: "include",
      signal: controller.signal,
    });
    const contentType = res.headers.get("content-type") || "";
    if (!res.ok || !contentType.includes("application/json")) {
      cachedBackendState = { checkedAt: Date.now(), reachable: false, baseUrl: customBase };
      return {
        reachable: false,
        baseUrl: customBase,
        error: `Endpoint returned HTTP ${res.status} (${contentType || "non-JSON"})`,
      };
    }
    const data = (await res.json()) as Record<string, unknown>;
    const ok = typeof data.status === "string";
    cachedBackendState = { checkedAt: Date.now(), reachable: ok, baseUrl: customBase };
    return { reachable: ok, baseUrl: customBase };
  } catch (err) {
    cachedBackendState = { checkedAt: Date.now(), reachable: false, baseUrl: customBase };
    return {
      reachable: false,
      baseUrl: customBase,
      error: err instanceof Error ? err.message : "Backend unreachable",
    };
  } finally {
    window.clearTimeout(timer);
  }
}

export async function configureBackendApiUrl(url: string): Promise<{
  reachable: boolean;
  baseUrl: string;
  error?: string;
}> {
  const cleaned = url.trim().replace(/\/+$/, "");
  setStoredApiBaseUrl(cleaned);
  cachedBackendState = null;
  if (!cleaned) {
    return { reachable: false, baseUrl: "" };
  }
  return probeBackendHealth(true, cleaned);
}

async function parseErrorDetail(res: Response): Promise<string> {
  let detail = `HTTP ${res.status}`;
  try {
    const body = (await res.json()) as { detail?: string; error?: string };
    if (body.detail || body.error) detail = `${detail}: ${body.detail || body.error}`;
  } catch {
    // ignore non-JSON error
  }
  return detail;
}

export async function requestBackendJson<T>(
  path: string,
  baseUrl: string,
  init?: RequestInit,
): Promise<T> {
  const target = resolveApiUrl(path, baseUrl);
  const res = await fetch(target, {
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  if (!res.ok) {
    throw new Error(await parseErrorDetail(res));
  }
  return (await res.json()) as T;
}

export async function callBackendOrFallback<T>(
  path: string,
  fallback: () => T | Promise<T>,
  init?: RequestInit,
): Promise<T> {
  const probe = await probeBackendHealth();
  if (probe.reachable) {
    return requestBackendJson<T>(path, probe.baseUrl, init);
  }
  return fallback();
}

export async function requestAwsLiveOrLocal<T>(
  awsPath: string,
  staticValue: T,
  init?: RequestInit,
): Promise<T> {
  const suffix = awsPath.replace(/^\/api\/sentinel\/aws/, "");
  if (AWS_LIVE_ENABLED) {
    const res = await fetch(`/api/aws${suffix}`, {
      cache: "no-store",
      headers: {
        "Content-Type": "application/json",
        ...(init?.headers ?? {}),
      },
      ...init,
    });
    if (!res.ok) {
      throw new Error(await parseErrorDetail(res));
    }
    return (await res.json()) as T;
  }

  return callBackendOrFallback(awsPath, () => structuredClone(staticValue), init);
}
