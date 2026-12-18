interface PagesEnv {
  GITHUB_TOKEN?: string;
}

interface EventContextLike {
  request: Request;
  env: PagesEnv;
}

export interface RepoInspectRequestBody {
  repoUrl?: string;
  filePath?: string;
  branch?: string;
  githubToken?: string;
}

export interface NormalizedGitHubRepo {
  owner: string;
  repo: string;
  fullName: string;
}

export interface InspectedRepoResponse {
  repo: {
    fullName: string;
    owner: string;
    name: string;
    description: string;
    defaultBranch: string;
    language: string;
    stars: number;
    htmlUrl: string;
    updatedAt: string;
  };
  files: Array<{ path: string; size: number }>;
  truncated: boolean;
  selectedFile: {
    path: string;
    content: string;
    size: number;
    sha: string;
    htmlUrl: string;
  } | null;
}

const SAFE_SEGMENT_RE = /^[A-Za-z0-9_.-]+$/;
const MAX_RETURNED_FILES = 250;
const MAX_FILE_BYTES = 120_000;

export function normalizeGitHubRepo(rawInput: string): NormalizedGitHubRepo {
  const trimmed = (rawInput || "").trim();
  if (!trimmed) {
    throw new Error("Provide a GitHub repository URL or owner/repo slug.");
  }

  let slug = trimmed;
  if (/^https?:\/\//i.test(trimmed)) {
    let parsed: URL;
    try {
      parsed = new URL(trimmed);
    } catch {
      throw new Error("Invalid repository URL format.");
    }
    if (parsed.protocol !== "https:" || parsed.hostname.toLowerCase() !== "github.com") {
      throw new Error("Only https://github.com/owner/repo URLs are allowed.");
    }
    slug = parsed.pathname;
  } else if (trimmed.includes("://") || trimmed.startsWith("git@")) {
    throw new Error("Only https://github.com/owner/repo URLs or owner/repo slugs are allowed.");
  }

  slug = slug.replace(/^\/+/, "").replace(/\.git$/i, "").replace(/\/+$/, "");
  const parts = slug.split("/").filter(Boolean);
  if (parts.length < 2) {
    throw new Error("Repository must look like https://github.com/owner/repo or owner/repo.");
  }
  const [owner, repo] = parts;
  if (!SAFE_SEGMENT_RE.test(owner) || !SAFE_SEGMENT_RE.test(repo) || owner === ".." || repo === "..") {
    throw new Error("Repository owner or name contains invalid characters.");
  }

  return { owner, repo, fullName: `${owner}/${repo}` };
}

export function validateRelativeRepoFilePath(rawPath: string): string {
  const cleaned = (rawPath || "").trim().replace(/\\/g, "/").replace(/^\/+/, "");
  if (!cleaned) return "";
  if (cleaned.includes("\x00") || cleaned.includes(":") || cleaned.split("/").includes("..")) {
    throw new Error("Invalid file path.");
  }
  return cleaned;
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
    },
  });
}

function decodeBase64Utf8(base64Raw: string): string {
  const compact = base64Raw.replace(/\s+/g, "");
  const binary = atob(compact);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return new TextDecoder("utf-8", { fatal: false }).decode(bytes);
}

async function fetchGitHubJson(
  url: string,
  token: string,
): Promise<{ ok: true; data: Record<string, unknown> } | { ok: false; status: number; message: string }> {
  const headers: Record<string, string> = {
    Accept: "application/vnd.github+json",
    "User-Agent": "sentinel-pages-inspector",
    "X-GitHub-Api-Version": "2022-11-28",
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const res = await fetch(url, { headers });
  const text = await res.text();
  let parsed: Record<string, unknown> = {};
  try {
    parsed = text ? (JSON.parse(text) as Record<string, unknown>) : {};
  } catch {
    parsed = {};
  }

  if (res.ok) {
    return { ok: true, data: parsed };
  }

  const apiMsg = typeof parsed.message === "string" ? parsed.message : `GitHub API returned HTTP ${res.status}`;
  const remaining = res.headers.get("x-ratelimit-remaining");
  if ((res.status === 403 || res.status === 429) && remaining === "0") {
    const resetEpoch = res.headers.get("x-ratelimit-reset");
    const resetText = resetEpoch ? ` Resets at ${new Date(Number(resetEpoch) * 1000).toISOString()}.` : "";
    return {
      ok: false,
      status: 429,
      message: `GitHub public API rate limit reached.${resetText} Add an optional GitHub token in Integrations & Settings for higher limits.`,
    };
  }
  return {
    ok: false,
    status: res.status === 404 ? 404 : res.status >= 400 ? res.status : 502,
    message: apiMsg,
  };
}

export async function handleRepoInspectRequest(
  request: Request,
  env: PagesEnv,
): Promise<Response> {
  if (request.method === "OPTIONS") {
    return new Response(null, { status: 204 });
  }
  if (request.method !== "GET" && request.method !== "POST") {
    return jsonResponse({ error: "Method not allowed. Use GET or POST." }, 405);
  }

  let body: RepoInspectRequestBody = {};
  if (request.method === "POST") {
    try {
      body = (await request.json()) as RepoInspectRequestBody;
    } catch {
      return jsonResponse({ error: "Invalid JSON request body." }, 400);
    }
  } else {
    const url = new URL(request.url);
    body = {
      repoUrl: url.searchParams.get("repo") || url.searchParams.get("repoUrl") || "",
      filePath: url.searchParams.get("file") || url.searchParams.get("filePath") || "",
      branch: url.searchParams.get("branch") || "",
    };
  }

  let normalized: NormalizedGitHubRepo;
  let safeFilePath = "";
  try {
    normalized = normalizeGitHubRepo(body.repoUrl || "");
    safeFilePath = validateRelativeRepoFilePath(body.filePath || "");
  } catch (err) {
    return jsonResponse(
      { error: err instanceof Error ? err.message : "Invalid repository parameters." },
      400,
    );
  }

  const token = (
    body.githubToken ||
    request.headers.get("x-github-token") ||
    env.GITHUB_TOKEN ||
    ""
  ).trim();

  const repoApiUrl = `https://api.github.com/repos/${normalized.owner}/${normalized.repo}`;
  const repoResult = await fetchGitHubJson(repoApiUrl, token);
  if (!repoResult.ok) {
    return jsonResponse({ error: repoResult.message }, repoResult.status);
  }

  const repoMeta = repoResult.data;
  const defaultBranch =
    (body.branch || "").trim() ||
    (typeof repoMeta.default_branch === "string" && repoMeta.default_branch) ||
    "main";

  const treeUrl = `https://api.github.com/repos/${normalized.owner}/${normalized.repo}/git/trees/${encodeURIComponent(defaultBranch)}?recursive=1`;
  const treeResult = await fetchGitHubJson(treeUrl, token);

  let files: Array<{ path: string; size: number }> = [];
  let truncated = false;
  if (treeResult.ok && Array.isArray(treeResult.data.tree)) {
    const rawBlobs = (treeResult.data.tree as Array<Record<string, unknown>>)
      .filter((item) => item.type === "blob" && typeof item.path === "string")
      .map((item) => ({
        path: String(item.path),
        size: typeof item.size === "number" ? item.size : 0,
      }));
    truncated = Boolean(treeResult.data.truncated) || rawBlobs.length > MAX_RETURNED_FILES;
    files = rawBlobs.slice(0, MAX_RETURNED_FILES);
  }

  let selectedFile: InspectedRepoResponse["selectedFile"] = null;
  if (safeFilePath) {
    const encodedPath = safeFilePath.split("/").map(encodeURIComponent).join("/");
    const fileUrl = `https://api.github.com/repos/${normalized.owner}/${normalized.repo}/contents/${encodedPath}?ref=${encodeURIComponent(defaultBranch)}`;
    const fileResult = await fetchGitHubJson(fileUrl, token);
    if (!fileResult.ok) {
      return jsonResponse({ error: fileResult.message }, fileResult.status);
    }
    const fileData = fileResult.data;
    const size = typeof fileData.size === "number" ? fileData.size : 0;
    const contentB64 = typeof fileData.content === "string" ? fileData.content : "";
    let decoded = "";
    if (size > MAX_FILE_BYTES) {
      decoded = `// File size (${size} bytes) exceeds 120 KB preview cap.`;
    } else if (contentB64) {
      decoded = decodeBase64Utf8(contentB64);
    }
    selectedFile = {
      path: String(fileData.path || safeFilePath),
      content: decoded,
      size,
      sha: String(fileData.sha || ""),
      htmlUrl: String(fileData.html_url || ""),
    };
  }

  const payload: InspectedRepoResponse = {
    repo: {
      fullName: String(repoMeta.full_name || normalized.fullName),
      owner: normalized.owner,
      name: normalized.repo,
      description: typeof repoMeta.description === "string" ? repoMeta.description : "",
      defaultBranch,
      language: typeof repoMeta.language === "string" ? repoMeta.language : "Mixed",
      stars: typeof repoMeta.stargazers_count === "number" ? repoMeta.stargazers_count : 0,
      htmlUrl: String(repoMeta.html_url || `https://github.com/${normalized.fullName}`),
      updatedAt: String(repoMeta.updated_at || new Date().toISOString()),
    },
    files,
    truncated,
    selectedFile,
  };

  return jsonResponse(payload, 200);
}

export async function onRequest(context: EventContextLike): Promise<Response> {
  return handleRepoInspectRequest(context.request, context.env);
}
