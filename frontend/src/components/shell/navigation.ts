import type { AppPageId } from "../../types/api";

export interface NavItemSpec {
  id: AppPageId;
  section: "Get Started" | "Incident Operations" | "Remediation & Delivery" | "Cloud & Reliability";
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
  "Get Started",
  "Incident Operations",
  "Remediation & Delivery",
  "Cloud & Reliability",
];

export function buildNavItems(awsLiveActive: boolean): NavItemSpec[] {
  return [
    {
      id: "overview",
      section: "Get Started",
      label: "Overview & Quickstart",
      shortDesc: "4-step onboarding checklist, live architecture flow, and active workspace summary.",
      keywords: ["home", "guide", "quickstart", "start", "architecture"],
    },
    {
      id: "incidents",
      section: "Incident Operations",
      label: "Incident Command",
      shortDesc: "Inspect live incident queue, OpenTelemetry evidence citations, and approve triage.",
      keywords: ["queue", "alerts", "triage", "otel", "traces"],
    },
    {
      id: "analyzer",
      section: "Incident Operations",
      label: "Repo & Log Analyzer",
      shortDesc: "Connect any public GitHub repository, inspect files, and analyze custom stack traces.",
      keywords: ["github", "repo", "logs", "stack trace", "custom", "diff"],
    },
    {
      id: "chaos",
      section: "Incident Operations",
      label: "Chaos Simulator",
      shortDesc: "Trigger controlled latency, DB pool, memory, or N+1 SQL faults to test triage.",
      keywords: ["fault", "inject", "traffic", "load", "simulate"],
    },
    {
      id: "remediation",
      section: "Remediation & Delivery",
      label: "Remediation & Patches",
      shortDesc: "Inspect line-numbered unified diffs, SHA-256 digests, and HITL patch approvals.",
      keywords: ["patch", "diff", "pr", "git", "worktree", "sha256", "remediation"],
    },
    {
      id: "execution",
      section: "Remediation & Delivery",
      label: "Execution Center",
      shortDesc: "Propose, authorize with cryptographic nonce tokens, and execute rollout actions.",
      keywords: ["deploy", "rollback", "kubernetes", "k8s", "execute"],
    },
    {
      id: "aws",
      section: "Cloud & Reliability",
      label: awsLiveActive ? "Live AWS Cloud" : "AWS & LocalStack",
      shortDesc: "Live AWS SNS -> SQS -> Lambda -> DynamoDB -> S3 -> CloudWatch pipeline console.",
      keywords: ["aws", "lambda", "dynamodb", "s3", "sqs", "sns", "cloudwatch", "terraform"],
    },
    {
      id: "postmortems",
      section: "Cloud & Reliability",
      label: "Postmortems",
      shortDesc: "Generate blameless RCA reports, timelines, preventive actions, and Markdown exports.",
      keywords: ["rca", "report", "markdown", "pdf", "export", "mttr"],
    },
    {
      id: "evals",
      section: "Cloud & Reliability",
      label: "Eval Scorecard",
      shortDesc: "8/8 benchmark scorecard, grounded accuracy, p95 latency, cost, and injection tests.",
      keywords: ["benchmark", "eval", "score", "accuracy", "latency", "cost"],
    },
    {
      id: "integrations",
      section: "Cloud & Reliability",
      label: "Integrations & Settings",
      shortDesc: "Configure self-hosted FastAPI URL, optional GitHub token, webhooks, and reset state.",
      keywords: ["settings", "webhook", "slack", "pagerduty", "token", "backend"],
    },
  ];
}

export const PAGE_HELP_CONTENT: Record<AppPageId, PageHelpSpec> = {
  overview: {
    title: "Overview & Quickstart",
    whatDoes:
      "Summarizes Sentinel readiness across your workspace: interactive setup progress, system topology, and current active incident status.",
    inputsExpected: [
      "No inputs required to view — click any checklist step to launch that workflow.",
    ],
    tryItChecklist: [
      "Open Repo & Log Analyzer and inspect any GitHub repository (e.g. tiangolo/fastapi).",
      "Paste an error trace to produce an RCA report and SHA-256 verified unified diff.",
      "Sign in as Operator (top right) and approve the generated patch.",
      "Open the AWS stack tab and run a live serverless SNS -> SQS -> Lambda -> DynamoDB event.",
    ],
    runtimeModeNote:
      "Live Serverless Cloud Mode runs edge repo inspection + real AWS Lambda telemetry. Connect a FastAPI URL in Integrations & Settings for full local Git worktrees.",
  },
  incidents: {
    title: "Incident Command",
    whatDoes:
      "Displays incoming alerts and custom-analyzed incidents with grounded code/trace citations and human-in-the-loop (HITL) triage approval.",
    inputsExpected: [
      "Search query or severity filter to narrow the queue.",
      "Optional sample scenario trigger or operator approval comment.",
    ],
    tryItChecklist: [
      "Select any incident row to view cited files, evidence, and unified diff.",
      "Sign in via the Operator Account chip (top right) to unlock Approve / Reject actions.",
      "Export the full incident payload as JSON for audit or bug tickets.",
    ],
    runtimeModeNote:
      "In Serverless Cloud Mode, triage approvals and audit logs persist in localStorage. In Full Backend Mode, state persists in SQLite/Postgres.",
  },
  analyzer: {
    title: "Repo & Log Analyzer",
    whatDoes:
      "Inspects any public GitHub repository live via the edge inspector or GitHub REST API and analyzes pasted stack traces, logs, or Prometheus/OTel JSON against your chosen file.",
    inputsExpected: [
      "GitHub repository URL or owner/repo slug (e.g. NeilBaranwal9/sentinel-agentic-sre).",
      "Service name, severity, incident title, target file path, and multi-line logs/stack trace (or .log/.txt/.json upload).",
    ],
    tryItChecklist: [
      "Click Load Repository on any GitHub repo and pick a source file from the tree.",
      "Or select Load Sample Template for an instant realistic DB pool / 429 / config crash.",
      "Click Analyze Logs & Generate Patch to compute a real contextual diff and SHA-256 hash.",
    ],
    runtimeModeNote:
      "Add an optional GitHub PAT in Integrations & Settings (sessionStorage only) for private repos or 5,000 req/hr rate limits.",
  },
  chaos: {
    title: "Chaos Simulator",
    whatDoes:
      "Simulates realistic infrastructure and code failures (DB pool leaks, upstream latency spikes, bad env vars, OOM pressure, N+1 queries) for validation.",
    inputsExpected: ["Click any fault toggle or traffic burst button."],
    tryItChecklist: [
      "Inject DB Pool Exhaustion or Downstream Latency Spike.",
      "Observe microservice telemetry snapshots update cleanly.",
      "Use Reset All Faults to return simulated services to healthy baselines.",
    ],
    runtimeModeNote:
      "In Serverless Cloud Mode, chaos state simulates locally without mutating real AWS resources.",
  },
  remediation: {
    title: "Remediation & Patches",
    whatDoes:
      "Reviews generated code fixes with line-numbered unified diffs, regression test skeletons, cryptographic SHA-256 digests, and Draft PR creation.",
    inputsExpected: [
      "Target incident + remediation type (Python, TypeScript, DB Pool, Env, Docker, K8s).",
      "Operator approval comment bound to the exact SHA-256 proposal hash.",
    ],
    tryItChecklist: [
      "Select an incident and click Generate & Validate Patch.",
      "Copy or download the .patch file directly for local git apply.",
      "Sign in as Operator, click Approve Patch, then open a GitHub Draft PR preview.",
    ],
    runtimeModeNote:
      "Full Self-Hosted Local Mode runs isolated git worktree pytest/vitest suites; Serverless Cloud Mode computes genuine Web Crypto SHA-256 digests and syntax checks.",
  },
  execution: {
    title: "Execution Center",
    whatDoes:
      "Governs post-approval production actions (pod restarts, replica scaling, rollbacks) with single-use hash-bound approval tokens and audit trails.",
    inputsExpected: [
      "Action type, target service, and operator authorization reason.",
    ],
    tryItChecklist: [
      "Click Propose Production Action to stage a dry-run deployment step.",
      "Authorize the pending action token (bound to action_hash).",
      "Click Execute Approved Action to verify post-execution health checks.",
    ],
    runtimeModeNote:
      "Dry-run guardrails remain enabled by default so no live production cluster is altered unexpectedly.",
  },
  aws: {
    title: "AWS Serverless Stack",
    whatDoes:
      "Connects via Cloudflare Pages SigV4 proxy to real deployed AWS services: SNS topic, SQS + DLQ, Lambda processor/API, DynamoDB table, S3 artifacts, IAM least-privilege audit, and CloudWatch Logs.",
    inputsExpected: [
      "Scenario selector (e.g. demo-db-pool) for Run Event Pipeline or Lambda Invoke.",
    ],
    tryItChecklist: [
      "Confirm the top indicator shows LIVE AWS · us-east-1 (or LocalStack when offline).",
      "Click Run Event Pipeline to drive SNS -> SQS -> Lambda -> DynamoDB -> S3 live.",
      "Inspect S3 object contents, IAM static policy checks, and CloudWatch log events.",
    ],
    runtimeModeNote:
      "Protected by a 20s Cloudflare Cache API TTL on GET routes and max-2 request batching so the 10-concurrency AWS Lambda quota never throttles.",
  },
  postmortems: {
    title: "Postmortems",
    whatDoes:
      "Compiles structured blameless RCA reports with incident timelines, contributing factors, MTTR metrics, and follow-up action items.",
    inputsExpected: ["Selected incident and Generate Postmortem / Download actions."],
    tryItChecklist: [
      "Select any investigated or custom-analyzed incident.",
      "Click Generate Postmortem if none exists yet.",
      "Download Markdown (.md) or JSON directly in browser (or PDF via FastAPI backend).",
    ],
    runtimeModeNote:
      "Markdown downloads generate cleanly client-side even without a running Python backend.",
  },
  evals: {
    title: "Eval Scorecard",
    whatDoes:
      "Displays verified results across 8 benchmark fault scenarios plus multi-model comparison (accuracy, grounding, p95 latency, cost, and prompt-injection safety).",
    inputsExpected: ["Search input or Passed/Failed filter pills."],
    tryItChecklist: [
      "Filter scenarios by keyword or expected root cause category.",
      "Verify all 8/8 benchmark scenarios pass with 100% grounding & injection resistance.",
      "Compare baseline mock_replay cost ($0.0028 mean / $0.000 mock) against optional cloud LLMs.",
    ],
    runtimeModeNote:
      "Benchmarks match the repository's verified evals/results/latest_report.json snapshot.",
  },
  integrations: {
    title: "Integrations & Settings",
    whatDoes:
      "Configures your optional Self-Hosted FastAPI Backend URL, optional session-only GitHub PAT, Slack/PagerDuty sandbox dispatch tests, and workspace reset.",
    inputsExpected: [
      "Optional Backend API URL (e.g. http://127.0.0.1:8000).",
      "Optional GitHub token (kept strictly in browser sessionStorage).",
    ],
    tryItChecklist: [
      "Enter a local FastAPI URL and click Test & Connect Backend to switch to Full Local Mode.",
      "Test Slack or PagerDuty notification formatting via sandbox delivery logs.",
      "Use Reset Workspace State anytime to return to clean starter templates.",
    ],
    runtimeModeNote:
      "No API keys or AWS secrets are ever persisted in backend configs or source files.",
  },
};
