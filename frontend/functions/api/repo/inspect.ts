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

type GitHubFetchResult =
  | { ok: true; data: Record<string, unknown> }
  | { ok: false; status: number; message: string };

function validateHttpsGitHubUrl(rawUrl: string): string {
  let parsed: URL;
  try {
    parsed = new URL(rawUrl);
  } catch {
    throw new Error("Invalid repository URL format.");
  }
  if (parsed.protocol !== "https:" || parsed.hostname.toLowerCase() !== "github.com") {
    throw new Error("Only https://github.com/owner/repo URLs are allowed.");
  }
  return parsed.pathname;
}

function extractSlugFromInput(rawInput: string): string {
  const trimmed = (rawInput || "").trim();
  if (!trimmed) throw new Error("Provide a GitHub repository URL or owner/repo slug.");
  if (/^https?:\/\//i.test(trimmed)) return validateHttpsGitHubUrl(trimmed);
  if (trimmed.includes("://") || trimmed.startsWith("git@")) {
    throw new Error("Only https://github.com/owner/repo URLs or owner/repo slugs are allowed.");
  }
  return trimmed;
}

export function normalizeGitHubRepo(rawInput: string): NormalizedGitHubRepo {
  const slug = extractSlugFromInput(rawInput)
    .replace(/^\/+/, "")
    .replace(/\.git$/i, "")
    .replace(/\/+$/, "");
  const parts = slug.split("/").filter(Boolean);
  if (parts.length < 2) {
    throw new Error("Repository must look like https://github.com/owner/repo or owner/repo.");
  }
  const [owner, repo] = parts;
  const validOwner = SAFE_SEGMENT_RE.test(owner) && owner !== "..";
  const validRepo = SAFE_SEGMENT_RE.test(repo) && repo !== "..";
  if (!validOwner || !validRepo) {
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
  const binary = atob(base64Raw.replace(/\s+/g, ""));
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return new TextDecoder("utf-8", { fatal: false }).decode(bytes);
}

function safeParseJsonObject(text: string): Record<string, unknown> {
  if (!text) return {};
  try {
    return JSON.parse(text) as Record<string, unknown>;
  } catch {
    return {};
  }
}

function mapGitHubFailure(res: Response, parsed: Record<string, unknown>): GitHubFetchResult {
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
  const msg = typeof parsed.message === "string" ? parsed.message : `GitHub API returned HTTP ${res.status}`;
  const status = res.status === 404 ? 404 : res.status >= 400 ? res.status : 502;
  return { ok: false, status, message: msg };
}

async function fetchGitHubJson(url: string, token: string): Promise<GitHubFetchResult> {
  const headers: Record<string, string> = {
    Accept: "application/vnd.github+json",
    "User-Agent": "sentinel-pages-inspector",
    "X-GitHub-Api-Version": "2022-11-28",
  };
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(url, { headers });
  const parsed = safeParseJsonObject(await res.text());
  return res.ok ? { ok: true, data: parsed } : mapGitHubFailure(res, parsed);
}

async function parseInspectBody(
  request: Request,
): Promise<{ ok: true; body: RepoInspectRequestBody } | { ok: false; response: Response }> {
  if (request.method === "POST") {
    try {
      return { ok: true, body: (await request.json()) as RepoInspectRequestBody };
    } catch {
      return { ok: false, response: jsonResponse({ error: "Invalid JSON request body." }, 400) };
    }
  }
  const url = new URL(request.url);
  return {
    ok: true,
    body: {
      repoUrl: url.searchParams.get("repo") || url.searchParams.get("repoUrl") || "",
      filePath: url.searchParams.get("file") || url.searchParams.get("filePath") || "",
      branch: url.searchParams.get("branch") || "",
    },
  };
}

function decodeContentOrTruncate(size: number, contentB64: string): string {
  if (size > MAX_FILE_BYTES) return `// File size (${size} bytes) exceeds 120 KB preview cap.`;
  return contentB64 ? decodeBase64Utf8(contentB64) : "";
}

async function fetchRepoFileContent(
  normalized: NormalizedGitHubRepo,
  branch: string,
  safeFilePath: string,
  token: string,
): Promise<{ ok: true; file: InspectedRepoResponse["selectedFile"] } | { ok: false; response: Response }> {
  if (!safeFilePath) return { ok: true, file: null };
  const encodedPath = safeFilePath.split("/").map(encodeURIComponent).join("/");
  const fileUrl = `https://api.github.com/repos/${normalized.owner}/${normalized.repo}/contents/${encodedPath}?ref=${encodeURIComponent(branch)}`;
  const fileResult = await fetchGitHubJson(fileUrl, token);
  if (!fileResult.ok) {
    return { ok: false, response: jsonResponse({ error: fileResult.message }, fileResult.status) };
  }
  const fileData = fileResult.data;
  const size = typeof fileData.size === "number" ? fileData.size : 0;
  const contentB64 = typeof fileData.content === "string" ? fileData.content : "";
  return {
    ok: true,
    file: {
      path: String(fileData.path || safeFilePath),
      content: decodeContentOrTruncate(size, contentB64),
      size,
      sha: String(fileData.sha || ""),
      htmlUrl: String(fileData.html_url || ""),
    },
  };
}

function extractTreeFiles(treeResult: GitHubFetchResult): {
  files: Array<{ path: string; size: number }>;
  truncated: boolean;
} {
  if (!treeResult.ok || !Array.isArray(treeResult.data.tree)) {
    return { files: [], truncated: false };
  }
  const rawBlobs = (treeResult.data.tree as Array<Record<string, unknown>>)
    .filter((item) => item.type === "blob" && typeof item.path === "string")
    .map((item) => ({ path: String(item.path), size: typeof item.size === "number" ? item.size : 0 }));
  return {
    files: rawBlobs.slice(0, MAX_RETURNED_FILES),
    truncated: Boolean(treeResult.data.truncated) || rawBlobs.length > MAX_RETURNED_FILES,
  };
}

function buildInspectedPayload(
  normalized: NormalizedGitHubRepo,
  repoMeta: Record<string, unknown>,
  defaultBranch: string,
  treeResult: GitHubFetchResult,
  selectedFile: InspectedRepoResponse["selectedFile"],
): InspectedRepoResponse {
  const { files, truncated } = extractTreeFiles(treeResult);
  return {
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
}

function validateRepoRequestParams(body: RepoInspectRequestBody):
  | { ok: true; normalized: NormalizedGitHubRepo; safeFilePath: string }
  | { ok: false; response: Response } {
  try {
    return {
      ok: true,
      normalized: normalizeGitHubRepo(body.repoUrl || ""),
      safeFilePath: validateRelativeRepoFilePath(body.filePath || ""),
    };
  } catch (err) {
    return {
      ok: false,
      response: jsonResponse(
        { error: err instanceof Error ? err.message : "Invalid repository parameters." },
        400,
      ),
    };
  }
}

export async function handleRepoInspectRequest(
  request: Request,
  env: PagesEnv,
): Promise<Response> {
  if (request.method === "OPTIONS") return new Response(null, { status: 204 });
  if (request.method !== "GET" && request.method !== "POST") {
    return jsonResponse({ error: "Method not allowed. Use GET or POST." }, 405);
  }

  const parsed = await parseInspectBody(request);
  if (!parsed.ok) return parsed.response;

  const validated = validateRepoRequestParams(parsed.body);
  if (!validated.ok) return validated.response;
  const { normalized, safeFilePath } = validated;

  const token = (parsed.body.githubToken || request.headers.get("x-github-token") || env.GITHUB_TOKEN || "").trim();
  const repoResult = await fetchGitHubJson(
    `https://api.github.com/repos/${normalized.owner}/${normalized.repo}`,
    token,
  );
  if (!repoResult.ok) return jsonResponse({ error: repoResult.message }, repoResult.status);

  const repoMeta = repoResult.data;
  const metaBranch = typeof repoMeta.default_branch === "string" ? repoMeta.default_branch : "";
  const defaultBranch = (parsed.body.branch || "").trim() || metaBranch || "main";
  const treeResult = await fetchGitHubJson(
    `https://api.github.com/repos/${normalized.owner}/${normalized.repo}/git/trees/${encodeURIComponent(defaultBranch)}?recursive=1`,
    token,
  );
  const fileRes = await fetchRepoFileContent(normalized, defaultBranch, safeFilePath, token);
  if (!fileRes.ok) return fileRes.response;

  return jsonResponse(
    buildInspectedPayload(normalized, repoMeta, defaultBranch, treeResult, fileRes.file),
    200,
  );
}

export async function onRequest(context: EventContextLike): Promise<Response> {
  return handleRepoInspectRequest(context.request, context.env);
}
