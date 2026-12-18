import type { AppPageId } from "../../types/api";

export interface NavItemSpec {
  id: AppPageId;
  section: "Repository Workspace" | "Cloud & Platform";
  label: string;
  shortDesc: string;
  keywords: string[];
}

export interface PageHelpSpec {
  title: string;
  whatDoes: string;
  inputsExpected: string[];
  tryItChecklist: string[];
  runtimeModeNote: string;
}

export const SIDEBAR_SECTIONS: NavItemSpec["section"][] = [
  "Repository Workspace",
  "Cloud & Platform",
];

export function buildNavItems(awsLiveActive: boolean): NavItemSpec[] {
  return [
    {
      id: "overview",
      section: "Repository Workspace",
      label: "Overview & Repo Health",
      shortDesc:
        "Scanned file inventory, detected stack & reliability findings, and live file preview for your connected repo.",
      keywords: ["home", "repo", "files", "overview", "health", "findings", "scan"],
    },
    {
      id: "incidents",
      section: "Repository Workspace",
      label: "Incidents & Log Triage",
      shortDesc:
        "Repo-scoped incident queue, custom stack-trace analyzer, OTel citations, HITL approval, and Chaos simulator.",
      keywords: ["incidents", "logs", "stack trace", "triage", "otel", "chaos", "simulate"],
    },
    {
      id: "remediation",
      section: "Repository Workspace",
      label: "Remediation & Patches",
      shortDesc:
        "Unified code diffs, Web Crypto SHA-256 verification, HITL patch approval, Draft PRs, and rollout execution.",
      keywords: ["patch", "diff", "sha256", "remediation", "pr", "execution", "rollback", "k8s"],
    },
    {
      id: "postmortems",
      section: "Repository Workspace",
      label: "Postmortems",
      shortDesc:
        "Blameless RCA reports scoped to your repository incidents with instant Markdown and JSON export.",
      keywords: ["rca", "postmortem", "markdown", "pdf", "export", "mttr"],
    },
    {
      id: "aws",
      section: "Cloud & Platform",
      label: "Live AWS Stack",
      shortDesc: awsLiveActive
        ? "Live AWS SNS -> SQS -> Lambda -> DynamoDB -> S3 -> CloudWatch pipeline console."
        : "AWS Serverless & LocalStack pipeline topology, IAM least-privilege audit, and Terraform specs.",
      keywords: ["aws", "lambda", "dynamodb", "s3", "sqs", "sns", "cloudwatch", "terraform", "live"],
    },
    {
      id: "settings",
      section: "Cloud & Platform",
      label: "Evals & Settings",
      shortDesc:
        "8/8 benchmark scorecard, model cost/latency comparisons, FastAPI backend URL, GitHub token, and reset controls.",
      keywords: ["evals", "scorecard", "benchmark", "settings", "integrations", "token", "backend", "slack"],
    },
  ];
}

export const PAGE_HELP_CONTENT: Record<AppPageId, PageHelpSpec> = {
  overview: {
    title: "Overview & Repo Health",
    whatDoes:
      "Displays the live scan results for your connected GitHub repository: language/stack breakdown, indexed files browser, and real reliability observations.",
    inputsExpected: [
      "Click any indexed file to preview its source code live via /api/repo/inspect.",
      "Click Investigate & Patch on any finding to open a scoped incident and unified diff.",
    ],
    tryItChecklist: [
      "Inspect a source or config file from the Scanned Repository Browser.",
      "Trigger Investigate & Patch on a detected reliability risk.",
      "Use Switch Repo in the top bar anytime to analyze a different repository.",
    ],
    runtimeModeNote:
      "Zero fake starter incidents are injected — everything shown is derived from your connected repository or submitted logs.",
  },
  incidents: {
    title: "Incidents & Log Triage",
    whatDoes:
      "Manages incidents scoped to your connected repository alongside an inline stack-trace analyzer and optional Chaos Simulator.",
    inputsExpected: [
      "Click Analyze New Logs to paste an error traceback, Prometheus JSON, or .log upload.",
      "Select an incident row to inspect MCP traces and complete HITL triage review.",
    ],
    tryItChecklist: [
      "Paste a real exception traceback targeting a file in your repository.",
      "Review cited trace IDs, evidence items, and HITL approve/reject controls.",
      "Optionally open the Chaos Simulator sub-tab to test simulated infrastructure faults.",
    ],
    runtimeModeNote:
      "In Serverless Cloud Mode, analyzed incidents and HITL approvals persist locally in browser storage; connect FastAPI for SQLite/Postgres persistence.",
  },
  remediation: {
    title: "Remediation & Patches",
    whatDoes:
      "Unifies patch verification (contextual diffs + genuine SHA-256 digests + Draft PRs) with post-approval dry-run Execution & Rollout controls.",
    inputsExpected: [
      "Target incident and remediation strategy (Python, TypeScript, DB Pool, Env, Docker, K8s).",
      "Operator approval comment bound to the exact SHA-256 proposal hash.",
    ],
    tryItChecklist: [
      "Inspect the unified diff and copy or download the .patch file.",
      "Click Approve Patch as an authenticated operator, then open a Draft PR preview.",
      "Switch to the Execution & Rollout Center sub-tab to stage and verify deployment actions.",
    ],
    runtimeModeNote:
      "Compute-safe SHA-256 digests run in browser via Web Crypto; connecting FastAPI enables real isolated Git worktree test suites.",
  },
  postmortems: {
    title: "Postmortems",
    whatDoes:
      "Compiles structured blameless RCA reports with incident timelines, contributing factors, MTTR metrics, and preventive actions.",
    inputsExpected: ["Select an analyzed incident and click Generate Postmortem or Export Markdown."],
    tryItChecklist: [
      "Select an incident from your workspace queue.",
      "Click Generate Postmortem if none exists yet.",
      "Download clean Markdown (.md) or JSON directly in browser.",
    ],
    runtimeModeNote:
      "Markdown and JSON exports work offline without any backend dependency.",
  },
  aws: {
    title: "Live AWS Stack",
    whatDoes:
      "Connects via Cloudflare Pages SigV4 proxy to real AWS Free Tier services: SNS -> SQS + DLQ -> Lambda -> DynamoDB -> S3 -> CloudWatch.",
    inputsExpected: ["Scenario selector (e.g. demo-db-pool) for Run Event Pipeline or Invoke Lambda."],
    tryItChecklist: [
      "Verify the runtime badge confirms LIVE AWS · us-east-1.",
      "Click Run Event Pipeline to write real records across SQS, Lambda, DynamoDB, and S3.",
      "Inspect S3 object artifacts, IAM policy checks, and CloudWatch log events.",
    ],
    runtimeModeNote:
      "Protected by a 20s Cloudflare Cache API TTL on GET routes and max-2 request batching so AWS Free Tier stays $0.00/month.",
  },
  settings: {
    title: "Evals & Settings",
    whatDoes:
      "Combines the 8/8 multi-axis Eval Scorecard & Model Benchmark table with runtime Backend URL, session GitHub token, webhook test, and Reset controls.",
    inputsExpected: [
      "Search/filter scenarios in the Eval Scorecard sub-tab.",
      "Optional Self-Hosted FastAPI URL or session-only GitHub PAT in Integrations & Configuration.",
    ],
    tryItChecklist: [
      "Confirm 8/8 eval scenarios pass with 100% grounding and prompt-injection defense.",
      "Switch to Integrations & Configuration to test Slack/PagerDuty payloads or connect FastAPI.",
    ],
    runtimeModeNote:
      "Tokens added in browser settings stay strictly in sessionStorage and are never written to git or backend config.",
  },
};
