import React from "react";
import { AlertTriangle, CheckCircle2, Cloud, Layers, Play, RefreshCw, Terminal } from "lucide-react";
import type {
  AWSDlqSimResponse,
  AWSLambdaInvokeResponse,
  AWSPipelineRunResponse,
  AWSStatusResponse,
} from "../../types/api";

export type AwsModePill = "LIVE AWS" | "STATIC DEMO" | "LOCALSTACK" | "LIVE AWS — UNAVAILABLE";

export function deriveAwsModePill(
  awsStatus: AWSStatusResponse | null,
  awsError: string | null | undefined,
  isLiveModeConfigured: boolean,
  isStaticMode: boolean,
  isLiveVerified: boolean,
): AwsModePill {
  if (awsError || (isLiveModeConfigured && !isLiveVerified)) {
    return isLiveModeConfigured || awsStatus?.provider === "aws"
      ? "LIVE AWS — UNAVAILABLE"
      : "LOCALSTACK";
  }
  if (isLiveVerified) return "LIVE AWS";
  if (awsStatus?.is_static_snapshot || isStaticMode) return "STATIC DEMO";
  return "LOCALSTACK";
}

function getModePillClass(pill: AwsModePill): string {
  const styles: Record<AwsModePill, string> = {
    "LIVE AWS": "border-emerald-500/50 bg-emerald-950/60 text-emerald-600 dark:text-emerald-300",
    "LIVE AWS — UNAVAILABLE": "border-rose-500/50 bg-rose-950/60 text-rose-300",
    "STATIC DEMO": "border-indigo-500/40 bg-indigo-950/60 text-indigo-300",
    LOCALSTACK: "border-amber-500/40 bg-amber-950/60 text-amber-300",
  };
  return styles[pill];
}

const AwsBannerHeader: React.FC<{
  awsStatus: AWSStatusResponse | null;
  isLiveVerified: boolean;
  modePill: AwsModePill;
  loading: boolean;
  onRefresh: () => void;
}> = ({ awsStatus, isLiveVerified, modePill, loading, onRefresh }) => {
  const iacFallback = isLiveVerified
    ? "TERRAFORM — LIVE SERVERLESS STACK"
    : "TERRAFORM — DEPLOYMENT CONFIGURATION VALIDATED";
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div>
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-bold tracking-wide ${getModePillClass(modePill)}`}
          >
            <Cloud className="h-3.5 w-3.5" />
            {modePill}
          </span>
          {!isLiveVerified && (
            <span className="inline-flex items-center gap-1.5 rounded-md border border-amber-500/40 bg-amber-950/60 px-2.5 py-1 text-xs font-bold tracking-wide text-amber-300">
              {awsStatus?.environment_badge ?? "LOCAL AWS EMULATION — NO AWS RESOURCES DEPLOYED"}
            </span>
          )}
          <span className="inline-flex items-center gap-1.5 rounded-md border border-sky-500/40 bg-sky-500/15 px-2.5 py-1 text-xs font-bold tracking-wide text-sky-600 dark:text-sky-300">
            <Layers className="h-3.5 w-3.5" />
            {awsStatus?.iac_badge ?? iacFallback}
          </span>
        </div>
        <h2 className="mt-2.5 text-base font-bold cs-text">
          {isLiveVerified
            ? "Live AWS Serverless Architecture & Event Pipeline"
            : "Zero-Cost AWS Architecture & Event Pipeline"}
        </h2>
        {isLiveVerified && awsStatus ? (
          <p className="mt-0.5 text-xs cs-text-secondary">
            Connected directly via Cloudflare Pages Function (SigV4 IAM) → AWS Lambda Function URL in{" "}
            <code className="text-emerald-600 dark:text-emerald-300">{awsStatus.region ?? "us-east-1"}</code> · Account{" "}
            <code className="text-emerald-600 dark:text-emerald-300">{awsStatus.masked_account_id ?? "****"}</code> · Health:{" "}
            <strong className="text-emerald-600 dark:text-emerald-300">Verified</strong>
            {awsStatus.last_successful_operation && (
              <>
                {" "}
                · Last AWS op: <code className="text-sky-600 dark:text-sky-300">{awsStatus.last_successful_operation.operation}</code> (
                {awsStatus.last_successful_operation.timestamp})
              </>
            )}
          </p>
        ) : (
          <p className="mt-0.5 text-xs cs-text-muted">
            Executed via <code className="text-sky-600 dark:text-sky-300">boto3</code> against{" "}
            <code className="text-sky-600 dark:text-sky-300">localstack/localstack:4.4.0</code> (
            {awsStatus?.localstack_reachable ? "Connected" : modePill}) without provisioning real AWS resources.
          </p>
        )}
      </div>
      <button
        type="button"
        disabled={loading}
        onClick={onRefresh}
        className="inline-flex items-center gap-1.5 rounded-lg cs-raised px-3 py-1.5 text-xs font-semibold cs-text hover:opacity-90 disabled:opacity-50"
      >
        <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
        {loading ? "Refreshing..." : "Refresh Telemetry"}
      </button>
    </div>
  );
};

const AwsPipelineResults: React.FC<{
  pipelineRun: AWSPipelineRunResponse | null;
  dlqResult: AWSDlqSimResponse | null;
  lambdaResult: AWSLambdaInvokeResponse | null;
}> = ({ pipelineRun, dlqResult, lambdaResult }) => (
  <>
    {pipelineRun && (
      <div className="mt-3 space-y-2 border-t cs-border pt-3">
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs cs-text-muted">
          <span>
            Run <code className="text-sky-600 dark:text-sky-300">{pipelineRun.pipeline_run_id}</code> · Incident{" "}
            <code className="text-sky-600 dark:text-sky-300">{pipelineRun.incident_id}</code> · Source:{" "}
            <strong className="text-emerald-600 dark:text-emerald-300">{pipelineRun.execution_source}</strong> · Completed:{" "}
            <span>{pipelineRun.completed_at}</span>
          </span>
          <span>Actual AWS Deployed: {pipelineRun.actual_aws_deployed ? "YES" : "NO"}</span>
        </div>
        <div className="grid gap-2 md:grid-cols-3 lg:grid-cols-6">
          {pipelineRun.steps.map((st, idx) => (
            <div key={`${st.stage}-${idx}`} className="rounded-lg border border-emerald-500/30 bg-emerald-950/20 p-2 text-xs">
              <div className="flex items-center justify-between font-semibold text-emerald-600 dark:text-emerald-300">
                <span>{st.service}</span>
                <CheckCircle2 className="h-3.5 w-3.5" />
              </div>
              <p className="mt-1 cs-text-secondary">{st.detail}</p>
            </div>
          ))}
        </div>
      </div>
    )}

    {dlqResult && (
      <div className="mt-3 rounded-lg border border-amber-500/30 bg-amber-950/20 p-2.5 text-xs text-amber-100">
        <strong>SQS DLQ Redrive Verification:</strong> Published <code>{dlqResult.published_message_id}</code> → retried{" "}
        {dlqResult.delivery_attempts} attempts across visibility timeouts → moved to{" "}
        <code>{dlqResult.dlq_name}</code>: <strong>{dlqResult.moved_to_dlq ? "YES (verified)" : "NO"}</strong> (DLQ count:{" "}
        {dlqResult.dlq_message_count}).
      </div>
    )}

    {lambdaResult && (
      <div className="mt-3 rounded-lg border border-indigo-500/30 cs-canvas p-2.5 text-xs">
        <div className="flex items-center justify-between text-indigo-300">
          <strong>Lambda Execution ({lambdaResult.function_name})</strong>
          <span>
            HTTP {lambdaResult.status_code}
            {lambdaResult.function_error ? ` · FunctionError=${lambdaResult.function_error}` : " · OK"}
          </span>
        </div>
        <pre className="mt-1.5 overflow-x-auto text-xs cs-text-secondary">
          {JSON.stringify(lambdaResult.payload, null, 2)}
        </pre>
      </div>
    )}
  </>
);

interface AwsStatusBannerProps {
  awsStatus: AWSStatusResponse | null;
  awsError?: string | null;
  actionError: string | null;
  isLiveVerified: boolean;
  modePill: AwsModePill;
  loading: boolean;
  scenarioId: string;
  onChangeScenarioId: (id: string) => void;
  forceLambdaError: boolean;
  onToggleForceError: (checked: boolean) => void;
  busyPipeline: boolean;
  pipelineRun: AWSPipelineRunResponse | null;
  dlqResult: AWSDlqSimResponse | null;
  lambdaResult: AWSLambdaInvokeResponse | null;
  onRefresh: () => void;
  onRunPipeline: () => void;
  onDlqTest: () => void;
  onLambdaInvoke: () => void;
}

export const AwsStatusBanner: React.FC<AwsStatusBannerProps> = ({
  awsStatus,
  awsError,
  actionError,
  isLiveVerified,
  modePill,
  loading,
  scenarioId,
  onChangeScenarioId,
  forceLambdaError,
  onToggleForceError,
  busyPipeline,
  pipelineRun,
  dlqResult,
  lambdaResult,
  onRefresh,
  onRunPipeline,
  onDlqTest,
  onLambdaInvoke,
}) => {
  const errBanner = awsError ?? actionError;
  return (
    <section className="min-w-0 cs-card p-4">
      <AwsBannerHeader
        awsStatus={awsStatus}
        isLiveVerified={isLiveVerified}
        modePill={modePill}
        loading={loading}
        onRefresh={onRefresh}
      />

      {errBanner && (
        <div
          role="alert"
          className="mt-3 rounded-lg border border-rose-500/50 bg-rose-950/60 px-3.5 py-2 text-xs text-rose-200"
        >
          <strong>AWS Error:</strong> {errBanner}
        </div>
      )}

      {isLiveVerified && awsStatus?.resource_identifiers && (
        <div className="mt-3 grid gap-2 rounded-lg border border-emerald-500/20 bg-emerald-950/15 p-3 text-xs sm:grid-cols-2 lg:grid-cols-4">
          {Object.entries(awsStatus.resource_identifiers).map(([k, v]) => (
            <div key={k} className="truncate">
              <span className="uppercase cs-text-muted">{k.replace(/_/g, " ")}: </span>
              <code className="text-emerald-600 dark:text-emerald-300">{v}</code>
            </div>
          ))}
        </div>
      )}

      <div className="mt-4 rounded-lg min-w-0 cs-raised p-3.5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wide text-sky-600 dark:text-sky-300">
              Interactive Event Pipeline: SQS → Lambda → DynamoDB → SNS → S3 → CloudWatch
            </h3>
            <p className="text-xs cs-text-muted">
              Select an allowlisted incident scenario to execute the full serverless event workflow.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={scenarioId}
              onChange={(e) => onChangeScenarioId(e.target.value)}
              className="rounded-lg cs-input px-2.5 py-1.5 text-xs cs-text"
              aria-label="AWS Pipeline Scenario"
            >
              <option value="demo-db-pool">order-service · DB Pool Exhaustion</option>
              <option value="demo-latency-spike">inventory-service · Latency Spike</option>
            </select>
            <button
              type="button"
              disabled={busyPipeline}
              onClick={onRunPipeline}
              className="inline-flex items-center gap-1.5 rounded-lg bg-sky-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-800 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              {busyPipeline ? "Running Pipeline..." : "Run Event Pipeline"}
            </button>
            <button
              type="button"
              disabled={busyPipeline}
              onClick={onDlqTest}
              className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-950/40 px-2.5 py-1.5 text-xs font-semibold text-amber-200 hover:bg-amber-900/50 disabled:opacity-50"
            >
              <AlertTriangle className="h-3.5 w-3.5" />
              Test SQS Retry → DLQ
            </button>
            <button
              type="button"
              disabled={busyPipeline}
              onClick={onLambdaInvoke}
              className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-950/40 px-2.5 py-1.5 text-xs font-semibold text-indigo-200 hover:bg-indigo-900/50 disabled:opacity-50"
            >
              <Terminal className="h-3.5 w-3.5" />
              Invoke Lambda
            </button>
            <label className="inline-flex items-center gap-1 text-xs cs-text-secondary">
              <input
                type="checkbox"
                checked={forceLambdaError}
                onChange={(e) => onToggleForceError(e.target.checked)}
              />
              Force Lambda Error
            </label>
          </div>
        </div>
        <AwsPipelineResults pipelineRun={pipelineRun} dlqResult={dlqResult} lambdaResult={lambdaResult} />
      </div>
    </section>
  );
};
