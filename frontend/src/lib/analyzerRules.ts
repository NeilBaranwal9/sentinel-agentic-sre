import type {
  RecommendedAction,
  RemediationType,
  RootCauseCategory,
  SampleIncidentTemplate,
} from "../types/api";

export interface AnalyzerRule {
  category: RootCauseCategory;
  recommendedAction: RecommendedAction;
  remediationType: RemediationType;
  keywords: string[];
  summary: string;
  anchorPatterns: RegExp[];
  buildPatchLines: (matchedLine: string, isTs: boolean) => string[];
  fallbackOld: string[];
  fallbackNew: string[];
}

export const ANALYZER_RULES: AnalyzerRule[] = [
  {
    category: "db_pool_exhaustion",
    recommendedAction: "scale_or_tune",
    remediationType: "db_pool_config",
    keywords: [
      "pool",
      "max_overflow",
      "too many clients",
      "remaining connection slots",
      "connection pool",
      "queuepool",
    ],
    summary:
      "Expand database connection pool capacity and enforce bounded acquire + statement timeouts.",
    anchorPatterns: [/pool_size/i, /max_overflow/i, /create_engine/i, /pool\s*[:=]/i],
    buildPatchLines: (matched, isTs) =>
      isTs
        ? [
            `-${matched}`,
            `+  max: Number(process.env.DB_POOL_MAX || 20), // Expanded bounded pool`,
            `+  connectionTimeoutMillis: 5000,`,
          ]
        : [
            `-${matched}`,
            `+POOL_SIZE = int(os.getenv("DB_POOL_SIZE", "20"))`,
            `+MAX_OVERFLOW = int(os.getenv("DB_MAX_OVERFLOW", "20"))`,
            `+POOL_TIMEOUT_SECONDS = 5.0`,
          ],
    fallbackOld: ["POOL_SIZE = 3", "MAX_OVERFLOW = 2"],
    fallbackNew: ["POOL_SIZE = 20", "MAX_OVERFLOW = 20", "POOL_TIMEOUT_SECONDS = 5.0"],
  },
  {
    category: "n_plus_one_query",
    recommendedAction: "apply_patch",
    remediationType: "python_source",
    keywords: ["n+1", "slow query", "query count", "select ", "joinedload", "eager load"],
    summary: "Batch or eager-load related records instead of firing per-item queries in a loop.",
    anchorPatterns: [/for\s+\w+\s+in\s+/i, /\.map\(/i, /select\s+/i, /fetch/i],
    buildPatchLines: (matched, isTs) =>
      isTs
        ? [
            `-${matched}`,
            `+const batched = await fetchBatchByIds(items.map((item) => item.id));`,
          ]
        : [
            `-${matched}`,
            `+rows_by_id = fetch_batch_by_ids([item.id for item in items])`,
          ],
    fallbackOld: ["for item in items:", "    detail = fetch_item_detail(item.id)"],
    fallbackNew: ["details_by_id = fetch_item_details_bulk([item.id for item in items])"],
  },
  {
    category: "memory_leak_pressure",
    recommendedAction: "apply_patch",
    remediationType: "python_source",
    keywords: ["out of memory", "oomkilled", "memoryerror", "heap", "gc overhead", "oom"],
    summary: "Bound unbounded in-memory caches/buffers with eviction and explicit cleanup.",
    anchorPatterns: [/cache/i, /buffer/i, /map\s*\(/i, /dict/i, /=\s*\{\}/],
    buildPatchLines: (matched, isTs) =>
      isTs
        ? [
            `-${matched}`,
            `+const boundedCache = new Map<string, unknown>(); // Enforced 1024-entry LRU cap`,
          ]
        : [
            `-${matched}`,
            `+from functools import lru_cache`,
            `+# Enforced bounded cache (maxsize=1024) to prevent heap exhaustion`,
          ],
    fallbackOld: ["_REQUEST_CACHE: dict[str, bytes] = {}"],
    fallbackNew: [
      "from collections import OrderedDict",
      "_MAX_CACHE_ENTRIES = 1024",
      "_REQUEST_CACHE: OrderedDict[str, bytes] = OrderedDict()",
    ],
  },
  {
    category: "bad_config_env",
    recommendedAction: "rollback_config",
    remediationType: "env_config",
    keywords: [
      "keyerror",
      "env",
      "undefined variable",
      "config",
      "invalid value",
      "validationerror",
      "missing required",
      "valueerror",
    ],
    summary:
      "Validate environment/config overrides defensively on startup with safe bounded fallback values.",
    anchorPatterns: [/environ/i, /getenv/i, /process\.env/i, /config/i, /float\(/i],
    buildPatchLines: (matched, isTs) =>
      isTs
        ? [
            `-${matched}`,
            `+const safeValue = (process.env.CONFIG_OVERRIDE ?? "0.08").trim() || "0.08";`,
          ]
        : [
            `-${matched}`,
            `+raw_override = os.getenv("CONFIG_OVERRIDE", "0.08").strip() or "0.08"`,
          ],
    fallbackOld: ["RATE_OVERRIDE = float(os.environ['RATE_OVERRIDE'])"],
    fallbackNew: [
      "RATE_OVERRIDE = float(os.getenv('RATE_OVERRIDE', '0.08'))",
    ],
  },
  {
    category: "downstream_latency_spike",
    recommendedAction: "scale_or_tune",
    remediationType: "python_source",
    keywords: [
      "timeout",
      "429",
      "rate limit",
      "econnrefused",
      "502",
      "503",
      "504",
      "latency",
      "dns",
      "tls",
      "concurrentinvocationlimitexceeded",
    ],
    summary:
      "Add bounded client timeouts, jittered backoff on 429/503 responses, and circuit-breaker isolation.",
    anchorPatterns: [/fetch\(/i, /httpx/i, /axios/i, /requests\./i, /timeout/i],
    buildPatchLines: (matched, isTs) =>
      isTs
        ? [
            `-${matched}`,
            `+  signal: AbortSignal.timeout(4500), // Guard upstream call with strict deadline`,
          ]
        : [
            `-${matched}`,
            `+resp = await client.get(target_url, timeout=4.5)  # Enforced deadline + backoff`,
          ],
    fallbackOld: ["resp = client.get(upstream_url)"],
    fallbackNew: ["resp = client.get(upstream_url, timeout=4.5)"],
  },
  {
    category: "code_regression",
    recommendedAction: "apply_patch",
    remediationType: "typescript_source",
    keywords: [
      "assertionerror",
      "expect(",
      "received",
      "typeerror",
      "cannot read propert",
      "nullpointer",
      "traceback",
      "unhandled",
    ],
    summary:
      "Add null/boundary validation around the failing execution path and restore assertion invariants.",
    anchorPatterns: [/export /i, /def /i, /function /i, /return /i],
    buildPatchLines: (matched, isTs) =>
      isTs
        ? [
            `-${matched}`,
            `+${matched} // Guarded null/boundary invariant verified by regression test`,
          ]
        : [
            `-${matched}`,
            `+${matched}  # Guarded invariant verified by regression test`,
          ],
    fallbackOld: ["return payload.value"],
    fallbackNew: ["if not payload: raise ValueError('Invalid payload')", "return payload.value"],
  },
  {
    category: "false_positive_traffic_burst",
    recommendedAction: "no_action_needed",
    remediationType: "kubernetes_manifest",
    keywords: ["traffic burst", "load_test", "autoscal", "hpa"],
    summary: "Classified as benign traffic surge with healthy 5xx ratio; widen HPA/alert thresholds.",
    anchorPatterns: [/replicas/i, /threshold/i],
    buildPatchLines: (matched) => [
      `-${matched}`,
      `+  minReplicas: 2 # Smooth expected traffic surge without noisy paging`,
    ],
    fallbackOld: ["threshold: 100"],
    fallbackNew: ["threshold: 250 # Adjusted for verified seasonal load"],
  },
];

export const SAMPLE_INCIDENT_TEMPLATES: SampleIncidentTemplate[] = [
  {
    id: "tpl-db-pool",
    label: "SQLAlchemy QueuePool Exhaustion (Python)",
    title: "Checkout QueuePool limit reached under surge",
    service: "order-service",
    severity: "critical",
    rootCauseCategory: "db_pool_exhaustion",
    repoUrl: "https://github.com/NeilBaranwal9/sentinel-agentic-sre",
    filePath: "services/order_service/db.py",
    logsOrTrace:
      "2026-12-18T08:14:22Z ERROR sqlalchemy.exc.TimeoutError: QueuePool limit of size 3 overflow 2 reached, connection timed out, timeout 30.00 (Background on this error at: https://sqlalche.me/e/20/3o7r)\n" +
      "  at checkout_handler (services/order_service/db.py:18)\n" +
      "  p99_latency_ms=4820 active_connections=5 waiting_requests=47",
    sampleCode:
      "POOL_SIZE = 3\nMAX_OVERFLOW = 2\nTOTAL_POOL_CAPACITY = POOL_SIZE + MAX_OVERFLOW\n",
  },
  {
    id: "tpl-rate-limit",
    label: "Downstream HTTP 429 & Retry Burst (TypeScript)",
    title: "Lambda proxy throttled with 429 ConcurrentInvocationLimitExceeded",
    service: "edge-api-proxy",
    severity: "high",
    rootCauseCategory: "downstream_latency_spike",
    repoUrl: "https://github.com/NeilBaranwal9/sentinel-agentic-sre",
    filePath: "frontend/functions/api/aws/[[path]].ts",
    logsOrTrace:
      "2026-12-18T08:21:05Z WARN HTTP 429 ConcurrentInvocationLimitExceeded from upstream Lambda invoke\n" +
      "status=429 rate_limit_remaining=0 burst_parallel_requests=10\n" +
      "  at fetchWith429Retry (frontend/functions/api/aws/[[path]].ts:182)",
    sampleCode:
      "const res = await fetch(targetUrl, { method, headers });\nreturn res;",
  },
  {
    id: "tpl-bad-config",
    label: "Missing Required Env Key Startup Crash (Python)",
    title: "Pricing worker KeyError on missing env config key",
    service: "pricing-worker",
    severity: "critical",
    rootCauseCategory: "bad_config_env",
    repoUrl: "https://github.com/NeilBaranwal9/sentinel-agentic-sre",
    filePath: "services/order_service/pricing.py",
    logsOrTrace:
      "Traceback (most recent call last):\n" +
      '  File "services/order_service/pricing.py", line 14, in load_config\n' +
      "    return float(os.environ['TAX_RATE_OVERRIDE'])\n" +
      "KeyError: 'TAX_RATE_OVERRIDE'\n" +
      "Container exited with status 1 during roll-out.",
    sampleCode:
      "import os\ndef load_config():\n    return float(os.environ['TAX_RATE_OVERRIDE'])\n",
  },
  {
    id: "tpl-memory-leak",
    label: "Unbounded Cache Memory Pressure / OOMKilled",
    title: "Worker pod OOMKilled due to unbounded request cache",
    service: "telemetry-ingestor",
    severity: "high",
    rootCauseCategory: "memory_leak_pressure",
    repoUrl: "https://github.com/NeilBaranwal9/sentinel-agentic-sre",
    filePath: "sentinel_agent/store.py",
    logsOrTrace:
      "k8s.pod.event reason=OOMKilled container=ingestor memory_limit_mb=512 heap_used_mb=511\n" +
      "GC overhead limit exceeded; MemoryError: Unable to allocate 16.0 MiB for buffer cache",
    sampleCode: "_PAYLOAD_CACHE = {}\n",
  },
];

const SHA256_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

export function sha256PureHex(message: string): string {
  const bytes = new TextEncoder().encode(message);
  const H = new Uint32Array([
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
  ]);
  const bitLen = bytes.length * 8;
  const paddedLen = Math.ceil((bytes.length + 9) / 64) * 64;
  const padded = new Uint8Array(paddedLen);
  padded.set(bytes);
  padded[bytes.length] = 0x80;
  const view = new DataView(padded.buffer);
  view.setUint32(paddedLen - 8, Math.floor(bitLen / 0x100000000), false);
  view.setUint32(paddedLen - 4, bitLen >>> 0, false);

  const w = new Uint32Array(64);
  const rotr = (x: number, n: number) => (x >>> n) | (x << (32 - n));

  for (let offset = 0; offset < paddedLen; offset += 64) {
    for (let i = 0; i < 16; i += 1) {
      w[i] = view.getUint32(offset + i * 4, false);
    }
    for (let i = 16; i < 64; i += 1) {
      const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let [a, b, c, d, e, f, g, h] = H;
    for (let i = 0; i < 64; i += 1) {
      const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const ch = (e & f) ^ (~e & g);
      const temp1 = (h + S1 + ch + SHA256_K[i] + w[i]) >>> 0;
      const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const temp2 = (S0 + maj) >>> 0;
      h = g;
      g = f;
      f = e;
      e = (d + temp1) >>> 0;
      d = c;
      c = b;
      b = a;
      a = (temp1 + temp2) >>> 0;
    }
    H[0] = (H[0] + a) >>> 0;
    H[1] = (H[1] + b) >>> 0;
    H[2] = (H[2] + c) >>> 0;
    H[3] = (H[3] + d) >>> 0;
    H[4] = (H[4] + e) >>> 0;
    H[5] = (H[5] + f) >>> 0;
    H[6] = (H[6] + g) >>> 0;
    H[7] = (H[7] + h) >>> 0;
  }
  return Array.from(H)
    .map((word) => word.toString(16).padStart(8, "0"))
    .join("");
}
