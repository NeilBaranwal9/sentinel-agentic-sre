import type { RootCauseCategory, SeverityLevel } from "./core";

export type WorkflowStage = "login" | "connect" | "analyzing" | "workspace";

export type AppPageId =
  | "overview"
  | "incidents"
  | "remediation"
  | "postmortems"
  | "aws"
  | "settings";

export type AppTheme = "dark" | "light";

export interface RepoFileEntry {
  path: string;
  size: number;
}

export interface RepoFilePreview {
  path: string;
  content: string;
  size: number;
  sha: string;
  htmlUrl: string;
}

export interface RepoWorkspace {
  fullName: string;
  owner: string;
  name: string;
  description: string;
  defaultBranch: string;
  language: string;
  stars: number;
  htmlUrl: string;
  updatedAt: string;
  files: RepoFileEntry[];
  truncated: boolean;
  selectedFile: RepoFilePreview | null;
  source: "edge_proxy" | "github_direct" | "backend";
}

export interface CustomIncidentInput {
  title: string;
  service: string;
  severity: SeverityLevel;
  logsOrTrace: string;
  repoUrl?: string;
  filePath?: string;
  fileContent?: string;
}

export interface QuickstartProgress {
  repoConnected: boolean;
  incidentAnalyzed: boolean;
  patchApproved: boolean;
  awsPipelineVerified: boolean;
}

export interface SampleIncidentTemplate {
  id: string;
  label: string;
  title: string;
  service: string;
  severity: SeverityLevel;
  rootCauseCategory: RootCauseCategory;
  repoUrl: string;
  filePath: string;
  logsOrTrace: string;
  sampleCode: string;
}

export interface RepoFinding {
  id: string;
  severity: SeverityLevel;
  category: string;
  title: string;
  description: string;
  filePath: string;
  suggestedAction: string;
  source: "static_scan" | "log_triage";
}

export interface RepoAnalysisSummary {
  repoFullName: string;
  defaultBranch: string;
  primaryLanguage: string;
  totalFiles: number;
  truncated: boolean;
  analyzedAt: string;
  counts: {
    sourceFiles: number;
    testFiles: number;
    configFiles: number;
    ciFiles: number;
    infraFiles: number;
  };
  stackSignals: string[];
  entryPoints: string[];
  findings: RepoFinding[];
  logTriageIncidentId?: string;
  logTriageCategory?: RootCauseCategory;
}
