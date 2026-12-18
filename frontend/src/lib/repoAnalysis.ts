import type {
  RepoAnalysisSummary,
  RepoFileEntry,
  RepoFinding,
  RepoWorkspace,
} from "../types/api";
import { classifyLogsDeterministically } from "./analyzer";

const SOURCE_RE = /\.(py|ts|tsx|js|jsx|mjs|cjs|go|rs|java|kt|rb|php|cs|cpp|c)$/i;
const TEST_RE = /(^|\/)(tests?|__tests__|spec)\/|\.(test|spec)\.[^.]+$|_test\.[^.]+$/i;
const CI_RE = /^\.github\/workflows\/.+\.(ya?ml)$/i;
const INFRA_RE =
  /(^|\/)(Dockerfile[^/]*|docker-compose[^/]*\.ya?ml|Jenkinsfile)$|\.(tf|tfvars)$|(^|\/)(k8s|helm|deploy|infra|terraform)\//i;
const CONFIG_RE =
  /(^|\/)(package\.json|pyproject\.toml|requirements[^/]*\.txt|Cargo\.toml|go\.mod|tsconfig[^/]*\.json|\.env(\.example)?|pom\.xml|build\.gradle)$/i;
const ENTRY_RE =
  /(^|\/)(main|app|server|index|cli|wsgi|asgi|manage)\.(py|ts|tsx|js|go|rs)$|^src\/App\.tsx$/i;

export function pickBestTargetFileForLogs(
  files: RepoFileEntry[],
  logsOrTrace?: string,
): string {
  const paths = files.map((f) => f.path);
  if (logsOrTrace && logsOrTrace.trim()) {
    const traceMatch = paths.find((p) => {
      const base = p.split("/").pop() || p;
      return logsOrTrace.includes(p) || (base.length > 4 && logsOrTrace.includes(base));
    });
    if (traceMatch) return traceMatch;
  }

  return (
    paths.find((p) => ENTRY_RE.test(p)) ||
    paths.find((p) => SOURCE_RE.test(p) && !TEST_RE.test(p)) ||
    paths.find((p) => CONFIG_RE.test(p)) ||
    paths[0] ||
    "README.md"
  );
}

function detectStackSignals(language: string, paths: string[]): string[] {
  const signals = new Set<string>();
  if (language && language !== "Mixed") signals.add(language);

  const has = (rx: RegExp) => paths.some((p) => rx.test(p));
  if (has(/(^|\/)pyproject\.toml$|requirements.*\.txt$|\.py$/i)) signals.add("Python");
  if (has(/(^|\/)package\.json$|\.tsx?$/i)) signals.add("TypeScript / Node.js");
  if (has(/\.tsx$/i)) signals.add("React UI");
  if (has(/(^|\/)go\.mod$|\.go$/i)) signals.add("Go");
  if (has(/(^|\/)Cargo\.toml$|\.rs$/i)) signals.add("Rust");
  if (has(/(^|\/)Dockerfile|docker-compose/i)) signals.add("Docker");
  if (has(/\.tf$/i)) signals.add("Terraform IaC");
  if (has(CI_RE)) signals.add("GitHub Actions CI");
  if (has(/\.test\.|_test\.|(^|\/)(tests?|__tests__)\//i)) signals.add("Automated Tests");

  return Array.from(signals);
}

function buildLogFinding(files: RepoFileEntry[], pastedLogs?: string): RepoFinding | null {
  if (!pastedLogs || !pastedLogs.trim()) return null;
  const cls = classifyLogsDeterministically(pastedLogs);
  const matchedPath = pickBestTargetFileForLogs(files, pastedLogs);
  return {
    id: `finding-logs-${cls.category}`,
    severity: "critical",
    category: cls.category,
    title: `Log Triage Signal: ${cls.category.replace(/_/g, " ")}`,
    description: cls.summary,
    filePath: matchedPath,
    suggestedAction: "Inspect root-cause trace and review generated SHA-256 remediation patch.",
    source: "log_triage",
  };
}

function buildCiFinding(ciFiles: string[], primaryConfig: string): RepoFinding {
  if (ciFiles.length === 0) {
    return {
      id: "finding-missing-ci",
      severity: "high",
      category: "ci_cd_coverage",
      title: "No GitHub Actions CI workflows detected",
      description:
        "Indexed repository tree contains zero .github/workflows/*.yml definitions for automated lint, test, and build gates.",
      filePath: primaryConfig,
      suggestedAction: "Add an automated CI workflow enforcing typechecks and regression suites.",
      source: "static_scan",
    };
  }
  return {
    id: "finding-ci-hardening",
    severity: "info",
    category: "ci_cd_coverage",
    title: `CI pipeline verified (${ciFiles.length} workflow file${ciFiles.length === 1 ? "" : "s"})`,
    description: `Detected automated workflow configuration (${ciFiles.slice(0, 2).join(", ")}). Click Investigate to audit timeout/failure handling.`,
    filePath: ciFiles[0],
    suggestedAction: "Audit job timeouts, caching, and lockfile reproducibility.",
    source: "static_scan",
  };
}

function collectHygieneFindings(
  paths: string[],
  defaultBranch: string,
  configFiles: string[],
  infraFiles: string[],
): RepoFinding[] {
  const findings: RepoFinding[] = [];
  const dockerFile = paths.find((p) => /(^|\/)Dockerfile/i.test(p));
  const hasDockerIgnore = paths.some((p) => /(^|\/)\.dockerignore$/i.test(p));
  if (dockerFile && !hasDockerIgnore) {
    findings.push({
      id: "finding-missing-dockerignore",
      severity: "warning",
      category: "docker_config",
      title: "Dockerfile present without .dockerignore",
      description: `Container build definition ${dockerFile} may copy VCS metadata, local env files, or dependencies into build context.`,
      filePath: dockerFile,
      suggestedAction: "Add .dockerignore and ensure non-root runtime user and explicit HEALTHCHECK.",
      source: "static_scan",
    });
  }

  const envPath = paths.find((p) => /(^|\/)\.env$/i.test(p));
  if (envPath) {
    findings.push({
      id: "finding-committed-env",
      severity: "critical",
      category: "bad_config_env",
      title: "Tracked .env file found in repository tree",
      description: `Detected tracked '${envPath}' in branch '${defaultBranch}'. Live environment files should be gitignored in favor of .env.example.`,
      filePath: envPath,
      suggestedAction: "Replace raw .env config references with explicit env lookup validation.",
      source: "static_scan",
    });
  }

  const envExample = paths.find((p) => /(^|\/)\.env\.example$/i.test(p));
  if (configFiles.length > 0) {
    const cfgPath = envExample || configFiles[0];
    findings.push({
      id: "finding-config-hygiene",
      severity: "warning",
      category: "bad_config_env",
      title: `Runtime configuration audit (${cfgPath})`,
      description: `Inspect ${cfgPath} for fail-fast environment validation, explicit dependency bounds, and startup config checks.`,
      filePath: cfgPath,
      suggestedAction: "Validate config loading and safeguard missing required variables.",
      source: "static_scan",
    });
  }

  if (infraFiles.length > 0) {
    findings.push({
      id: "finding-infra-guard",
      severity: "info",
      category: "infrastructure_audit",
      title: `Infrastructure & container definitions (${infraFiles.length} file${infraFiles.length === 1 ? "" : "s"})`,
      description: `Indexed IaC/container manifests including ${infraFiles.slice(0, 3).join(", ")}.`,
      filePath: infraFiles[0],
      suggestedAction: "Inspect resource limits, IAM least-privilege scope, and readiness probes.",
      source: "static_scan",
    });
  }
  return findings;
}

export function analyzeRepositoryTree(
  workspace: RepoWorkspace,
  pastedLogs?: string,
): RepoAnalysisSummary {
  const files = workspace.files ?? [];
  const paths = files.map((f) => f.path);

  const sourceFiles = paths.filter((p) => SOURCE_RE.test(p) && !TEST_RE.test(p));
  const testFiles = paths.filter((p) => TEST_RE.test(p));
  const ciFiles = paths.filter((p) => CI_RE.test(p));
  const infraFiles = paths.filter((p) => INFRA_RE.test(p));
  const configFiles = paths.filter((p) => CONFIG_RE.test(p));
  const entryPoints = paths.filter((p) => ENTRY_RE.test(p)).slice(0, 8);
  const stackSignals = detectStackSignals(workspace.language, paths);

  const primaryConfig = configFiles[0] || entryPoints[0] || paths[0] || "README.md";
  const findings: RepoFinding[] = [];
  const logFinding = buildLogFinding(files, pastedLogs);
  if (logFinding) findings.push(logFinding);
  findings.push(buildCiFinding(ciFiles, primaryConfig));

  if (testFiles.length === 0 && sourceFiles.length > 0) {
    findings.push({
      id: "finding-missing-tests",
      severity: "high",
      category: "test_coverage",
      title: "No automated test files indexed",
      description: `Found ${sourceFiles.length} source file(s) with no matching tests/, __tests__/, *.test.*, or *_test.* paths.`,
      filePath: entryPoints[0] || sourceFiles[0],
      suggestedAction: "Generate baseline unit/regression test coverage for the primary module.",
      source: "static_scan",
    });
  }

  findings.push(...collectHygieneFindings(paths, workspace.defaultBranch, configFiles, infraFiles));

  return {
    repoFullName: workspace.fullName,
    defaultBranch: workspace.defaultBranch,
    primaryLanguage: workspace.language,
    totalFiles: files.length,
    truncated: workspace.truncated,
    analyzedAt: new Date().toISOString(),
    counts: {
      sourceFiles: sourceFiles.length,
      testFiles: testFiles.length,
      configFiles: configFiles.length,
      ciFiles: ciFiles.length,
      infraFiles: infraFiles.length,
    },
    stackSignals,
    entryPoints,
    findings: findings.slice(0, 6),
  };
}
