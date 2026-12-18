import { getStoredGitHubPat, wsSaveRepo } from "../lib/workspaceStore";
import type { RepoWorkspace } from "../types/api";

export function normalizeGitHubSlugClient(raw: string): {
  owner: string;
  repo: string;
  fullName: string;
} {
  const trimmed = raw.trim();
  if (!trimmed) throw new Error("Enter a GitHub repository URL or owner/repo slug.");
  let slug = trimmed;
  if (/^https?:\/\//i.test(trimmed)) {
    const url = new URL(trimmed);
    if (url.protocol !== "https:" || url.hostname.toLowerCase() !== "github.com") {
      throw new Error("Only https://github.com/owner/repo URLs are allowed.");
    }
    slug = url.pathname;
  }
  slug = slug.replace(/^\/+/, "").replace(/\.git$/i, "").replace(/\/+$/, "");
  const parts = slug.split("/").filter(Boolean);
  if (parts.length < 2) {
    throw new Error("Repository must match https://github.com/owner/repo or owner/repo.");
  }
  const [owner, repo] = parts;
  if (!/^[A-Za-z0-9_.-]+$/.test(owner) || !/^[A-Za-z0-9_.-]+$/.test(repo)) {
    throw new Error("Invalid characters in GitHub owner or repository name.");
  }
  return { owner, repo, fullName: `${owner}/${repo}` };
}

function decodeBase64Utf8(b64: string): string {
  const clean = b64.replace(/\s+/g, "");
  const binary = atob(clean);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return new TextDecoder("utf-8", { fatal: false }).decode(bytes);
}

async function fetchDirectTree(
  owner: string,
  repo: string,
  branch: string,
  headers: Record<string, string>,
): Promise<{ files: Array<{ path: string; size: number }>; truncated: boolean }> {
  const url = `https://api.github.com/repos/${owner}/${repo}/git/trees/${encodeURIComponent(branch)}?recursive=1`;
  const treeRes = await fetch(url, { headers });
  if (!treeRes.ok) return { files: [], truncated: false };
  const treeData = (await treeRes.json()) as {
    tree?: Array<{ type?: string; path?: string; size?: number }>;
    truncated?: boolean;
  };
  const blobs = (treeData.tree ?? [])
    .filter((item) => item.type === "blob" && typeof item.path === "string")
    .map((item) => ({ path: String(item.path), size: Number(item.size || 0) }));
  return {
    files: blobs.slice(0, 250),
    truncated: Boolean(treeData.truncated) || blobs.length > 250,
  };
}

async function fetchDirectSelectedFile(
  owner: string,
  repo: string,
  branch: string,
  filePath: string | undefined,
  headers: Record<string, string>,
): Promise<RepoWorkspace["selectedFile"]> {
  const cleanedPath = (filePath || "").trim().replace(/^\/+/, "");
  if (!cleanedPath) return null;
  const encPath = cleanedPath.split("/").map(encodeURIComponent).join("/");
  const fileUrl = `https://api.github.com/repos/${owner}/${repo}/contents/${encPath}?ref=${encodeURIComponent(branch)}`;
  const fileRes = await fetch(fileUrl, { headers });
  if (!fileRes.ok) {
    throw new Error(`Could not load file '${cleanedPath}' (HTTP ${fileRes.status}).`);
  }
  const fileJson = (await fileRes.json()) as Record<string, unknown>;
  const contentB64 = typeof fileJson.content === "string" ? fileJson.content : "";
  return {
    path: String(fileJson.path || cleanedPath),
    content: contentB64 ? decodeBase64Utf8(contentB64) : "",
    size: Number(fileJson.size || 0),
    sha: String(fileJson.sha || ""),
    htmlUrl: String(fileJson.html_url || ""),
  };
}

export async function fetchGitHubDirectlyClient(
  repoUrl: string,
  filePath?: string,
  token?: string,
): Promise<RepoWorkspace> {
  const { owner, repo, fullName } = normalizeGitHubSlugClient(repoUrl);
  const headers: Record<string, string> = { Accept: "application/vnd.github+json" };
  if (token) headers.Authorization = `Bearer ${token}`;

  const repoRes = await fetch(`https://api.github.com/repos/${owner}/${repo}`, { headers });
  if (!repoRes.ok) {
    const errBody = (await repoRes.json().catch(() => ({}))) as { message?: string };
    throw new Error(errBody.message || `GitHub API returned HTTP ${repoRes.status}`);
  }
  const repoMeta = (await repoRes.json()) as Record<string, unknown>;
  const defaultBranch = String(repoMeta.default_branch || "main");
  const { files, truncated } = await fetchDirectTree(owner, repo, defaultBranch, headers);
  const selectedFile = await fetchDirectSelectedFile(owner, repo, defaultBranch, filePath, headers);

  return {
    fullName: String(repoMeta.full_name || fullName),
    owner,
    name: repo,
    description: String(repoMeta.description || ""),
    defaultBranch,
    language: String(repoMeta.language || "Mixed"),
    stars: Number(repoMeta.stargazers_count || 0),
    htmlUrl: String(repoMeta.html_url || `https://github.com/${fullName}`),
    updatedAt: String(repoMeta.updated_at || new Date().toISOString()),
    files,
    truncated,
    selectedFile,
    source: "github_direct",
  };
}

function mapEdgeResponseToWorkspace(
  json: Partial<RepoWorkspace> & { repo?: Partial<RepoWorkspace> },
  fallbackFullName: string,
): RepoWorkspace {
  const meta = json.repo ?? json;
  const resolvedFullName = String(meta.fullName || fallbackFullName);
  const [metaOwner = "", metaName = ""] = resolvedFullName.split("/");
  return {
    fullName: resolvedFullName,
    owner: String(meta.owner || metaOwner),
    name: String(meta.name || metaName),
    description: String(meta.description || ""),
    defaultBranch: String(meta.defaultBranch || "main"),
    language: String(meta.language || "Mixed"),
    stars: Number(meta.stars ?? 0),
    htmlUrl: String(meta.htmlUrl || `https://github.com/${resolvedFullName}`),
    updatedAt: String(meta.updatedAt || new Date().toISOString()),
    files: Array.isArray(json.files) ? json.files : [],
    truncated: Boolean(json.truncated),
    selectedFile: json.selectedFile ?? null,
    source: "edge_proxy",
  };
}

async function tryEdgeRepoInspect(
  fullName: string,
  filePath?: string,
  pat?: string,
): Promise<RepoWorkspace | null> {
  const params = new URLSearchParams({ repo: fullName });
  if (filePath && filePath.trim()) params.set("file", filePath.trim());
  const headers: Record<string, string> = pat ? { "x-github-token": pat } : {};
  const res = await fetch(`/api/repo/inspect?${params.toString()}`, {
    method: "GET",
    cache: "no-store",
    headers,
  });
  const contentType = res.headers.get("content-type") || "";
  if (!contentType.includes("application/json")) return null;
  const json = (await res.json()) as Partial<RepoWorkspace> & {
    repo?: Partial<RepoWorkspace>;
    error?: string;
  };
  if (!res.ok) {
    throw new Error(json.error || `GitHub inspection failed (HTTP ${res.status})`);
  }
  return mapEdgeResponseToWorkspace(json, fullName);
}

export async function inspectGitHubRepo(
  repoUrl: string,
  filePath?: string,
): Promise<RepoWorkspace> {
  const { fullName } = normalizeGitHubSlugClient(repoUrl);
  const pat = getStoredGitHubPat();
  try {
    const edgeResult = await tryEdgeRepoInspect(fullName, filePath, pat);
    if (edgeResult) {
      wsSaveRepo(edgeResult);
      return edgeResult;
    }
  } catch (err) {
    if (err instanceof Error && /rate limit|not found|allowed|invalid/i.test(err.message)) {
      throw err;
    }
  }

  const direct = await fetchGitHubDirectlyClient(repoUrl, filePath, pat);
  wsSaveRepo(direct);
  return direct;
}
