import React, { useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Cloud,
  Database,
  FileArchive,
  Layers,
  Lock,
  Play,
  RefreshCw,
  Server,
  ShieldCheck,
  Terminal,
} from "lucide-react";
import type {
  AWSCloudWatchResponse,
  AWSDlqSimResponse,
  AWSDynamoDBResponse,
  AWSIAMResponse,
  AWSLambdaInvokeResponse,
  AWSLambdaStatusResponse,
  AWSPipelineRunResponse,
  AWSS3ObjectsResponse,
  AWSSNSStatusResponse,
  AWSSQSStatusResponse,
  AWSStatusResponse,
} from "../types/api";

export interface AwsArchitectureTabProps {
  awsStatus: AWSStatusResponse | null;
  s3Data: AWSS3ObjectsResponse | null;
  sqsData: AWSSQSStatusResponse | null;
  snsData: AWSSNSStatusResponse | null;
  ddbData: AWSDynamoDBResponse | null;
  iamData: AWSIAMResponse | null;
  cwData: AWSCloudWatchResponse | null;
  lambdaStatusData?: AWSLambdaStatusResponse | null;
  awsError?: string | null;
  isStaticMode?: boolean;
  isLiveModeConfigured?: boolean;
  loading: boolean;
  onRefresh: () => void;
  onRunPipeline: (scenarioId: string) => Promise<AWSPipelineRunResponse | null>;
  onSimulateDlq: () => Promise<AWSDlqSimResponse | null>;
  onInvokeLambda: (scenarioId: string, forceError: boolean) => Promise<AWSLambdaInvokeResponse | null>;
  onFetchS3Object: (key: string) => Promise<{ key: string; content: string } | null>;
}

export const AwsArchitectureTab: React.FC<AwsArchitectureTabProps> = ({
  awsStatus,
  s3Data,
  sqsData,
  snsData,
  ddbData,
  iamData,
  cwData,
  lambdaStatusData,
  awsError,
  isStaticMode = false,
  isLiveModeConfigured = false,
  loading,
  onRefresh,
  onRunPipeline,
  onSimulateDlq,
  onInvokeLambda,
  onFetchS3Object,
}) => {
  const [scenarioId, setScenarioId] = useState("demo-db-pool");
  const [forceLambdaError, setForceLambdaError] = useState(false);
  const [busyPipeline, setBusyPipeline] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [pipelineRun, setPipelineRun] = useState<AWSPipelineRunResponse | null>(null);
  const [dlqResult, setDlqResult] = useState<AWSDlqSimResponse | null>(null);
  const [lambdaResult, setLambdaResult] = useState<AWSLambdaInvokeResponse | null>(null);
  const [selectedS3Preview, setSelectedS3Preview] = useState<{ key: string; content: string } | null>(null);
  const [expandedRole, setExpandedRole] = useState<string | null>(null);

  const isLiveVerified = Boolean(
    !awsError &&
      awsStatus?.provider === "aws" &&
      awsStatus?.emulator === false &&
      awsStatus?.healthy === true
  );
  const modePill: "LIVE AWS" | "STATIC DEMO" | "LOCALSTACK" | "LIVE AWS — UNAVAILABLE" =
    awsError || (isLiveModeConfigured && !isLiveVerified)
      ? isLiveModeConfigured || awsStatus?.provider === "aws"
        ? "LIVE AWS — UNAVAILABLE"
        : "LOCALSTACK"
      : isLiveVerified
      ? "LIVE AWS"
      : awsStatus?.is_static_snapshot || isStaticMode
      ? "STATIC DEMO"
      : "LOCALSTACK";

  const handleRunPipeline = async () => {
    setBusyPipeline(true);
    setActionError(null);
    try {
      const res = await onRunPipeline(scenarioId);
      if (res) setPipelineRun(res);
      onRefresh();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Pipeline execution failed.");
    } finally {
      setBusyPipeline(false);
    }
  };

  const handleDlqTest = async () => {
    setBusyPipeline(true);
    setActionError(null);
    try {
      const res = await onSimulateDlq();
      if (res) setDlqResult(res);
      onRefresh();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "SQS DLQ redrive simulation failed.");
    } finally {
      setBusyPipeline(false);
    }
  };

  const handleLambdaInvoke = async () => {
    setBusyPipeline(true);
    setActionError(null);
    try {
      const res = await onInvokeLambda(scenarioId, forceLambdaError);
      if (res) setLambdaResult(res);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "AWS Lambda invocation failed.");
    } finally {
      setBusyPipeline(false);
    }
  };

  const handleInspectS3 = async (key: string) => {
    setActionError(null);
    try {
      const obj = await onFetchS3Object(key);
      if (obj) setSelectedS3Preview(obj);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed reading S3 object.");
    }
  };

  return (
    <div className="space-y-5">
      {/* Explicit Environment & IaC Truth Badges */}
      <section className="rounded-xl border border-slate-800 bg-slate-900/80 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-[11px] font-bold tracking-wide ${
                  modePill === "LIVE AWS"
                    ? "border-emerald-500/50 bg-emerald-950/60 text-emerald-300"
                    : modePill === "LIVE AWS — UNAVAILABLE"
                    ? "border-rose-500/50 bg-rose-950/60 text-rose-300"
                    : modePill === "STATIC DEMO"
                    ? "border-indigo-500/40 bg-indigo-950/60 text-indigo-300"
                    : "border-amber-500/40 bg-amber-950/60 text-amber-300"
                }`}
              >
                <Cloud className="h-3.5 w-3.5" />
                {modePill}
              </span>
              {!isLiveVerified && (
                <span className="inline-flex items-center gap-1.5 rounded-md border border-amber-500/40 bg-amber-950/60 px-2.5 py-1 text-[11px] font-bold tracking-wide text-amber-300">
                  {awsStatus?.environment_badge ?? "LOCAL AWS EMULATION — NO AWS RESOURCES DEPLOYED"}
                </span>
              )}
              <span className="inline-flex items-center gap-1.5 rounded-md border border-sky-500/40 bg-sky-950/60 px-2.5 py-1 text-[11px] font-bold tracking-wide text-sky-300">
                <Layers className="h-3.5 w-3.5" />
                {awsStatus?.iac_badge ??
                  (isLiveVerified
                    ? "TERRAFORM — LIVE SERVERLESS STACK"
                    : "TERRAFORM — DEPLOYMENT CONFIGURATION VALIDATED")}
              </span>
            </div>
            <h2 className="mt-2.5 text-base font-bold text-slate-100">
              {isLiveVerified
                ? "Live AWS Serverless Architecture & Event Pipeline"
                : "Zero-Cost AWS Architecture & Event Pipeline"}
            </h2>
            {isLiveVerified && awsStatus ? (
              <p className="mt-0.5 text-xs text-slate-300">
                Connected directly via Cloudflare Pages Function (SigV4 IAM) → AWS Lambda Function URL in{" "}
                <code className="text-emerald-300">{awsStatus.region ?? "us-east-1"}</code> · Account{" "}
                <code className="text-emerald-300">{awsStatus.masked_account_id ?? "****"}</code> · Health:{" "}
                <strong className="text-emerald-300">Verified</strong>
                {awsStatus.last_successful_operation && (
                  <>
                    {" "}
                    · Last AWS op: <code className="text-sky-300">{awsStatus.last_successful_operation.operation}</code> (
                    {awsStatus.last_successful_operation.timestamp})
                  </>
                )}
              </p>
            ) : (
              <p className="mt-0.5 text-xs text-slate-400">
                Executed via <code className="text-sky-300">boto3</code> against{" "}
                <code className="text-sky-300">localstack/localstack:4.4.0</code> (
                {awsStatus?.localstack_reachable ? "Connected" : modePill}) without provisioning real AWS resources.
              </p>
            )}
          </div>
          <button
            type="button"
            disabled={loading}
            onClick={onRefresh}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-700 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            {loading ? "Refreshing..." : "Refresh Telemetry"}
          </button>
        </div>

        {(awsError || actionError) && (
          <div
            role="alert"
            className="mt-3 rounded-lg border border-rose-500/50 bg-rose-950/60 px-3.5 py-2 text-xs text-rose-200"
          >
            <strong>AWS Error:</strong> {awsError ?? actionError}
          </div>
        )}

        {isLiveVerified && awsStatus?.resource_identifiers && (
          <div className="mt-3 grid gap-2 rounded-lg border border-emerald-500/20 bg-emerald-950/15 p-3 text-[11px] sm:grid-cols-2 lg:grid-cols-4">
            {Object.entries(awsStatus.resource_identifiers).map(([k, v]) => (
              <div key={k} className="truncate">
                <span className="uppercase text-slate-400">{k.replace(/_/g, " ")}: </span>
                <code className="text-emerald-300">{v}</code>
              </div>
            ))}
          </div>
        )}

        {/* Interactive Event-Driven Pipeline Launcher */}
        <div className="mt-4 rounded-lg border border-slate-800 bg-slate-950/80 p-3.5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wide text-sky-300">
                Interactive Event Pipeline: SQS → Lambda → DynamoDB → SNS → S3 → CloudWatch
              </h3>
              <p className="text-[11px] text-slate-400">
                Select an allowlisted incident scenario to execute the full serverless event workflow.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <select
                value={scenarioId}
                onChange={(e) => setScenarioId(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200"
                aria-label="AWS Pipeline Scenario"
              >
                <option value="demo-db-pool">order-service · DB Pool Exhaustion</option>
                <option value="demo-latency-spike">inventory-service · Latency Spike</option>
                <option value="demo-picoblocks-ts">picoblocks-ts · TypeScript Regression</option>
              </select>
              <button
                type="button"
                disabled={busyPipeline}
                onClick={() => void handleRunPipeline()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
              >
                <Play className="h-3.5 w-3.5" />
                {busyPipeline ? "Running Pipeline..." : "Run Event Pipeline"}
              </button>
              <button
                type="button"
                disabled={busyPipeline}
                onClick={() => void handleDlqTest()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-950/40 px-2.5 py-1.5 text-xs font-semibold text-amber-200 hover:bg-amber-900/50 disabled:opacity-50"
              >
                <AlertTriangle className="h-3.5 w-3.5" />
                Test SQS Retry → DLQ
              </button>
              <button
                type="button"
                disabled={busyPipeline}
                onClick={() => void handleLambdaInvoke()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-950/40 px-2.5 py-1.5 text-xs font-semibold text-indigo-200 hover:bg-indigo-900/50 disabled:opacity-50"
              >
                <Terminal className="h-3.5 w-3.5" />
                Invoke Lambda
              </button>
              <label className="inline-flex items-center gap-1 text-[11px] text-slate-300">
                <input
                  type="checkbox"
                  checked={forceLambdaError}
                  onChange={(e) => setForceLambdaError(e.target.checked)}
                />
                Force Lambda Error
              </label>
            </div>
          </div>

          {/* Pipeline Step Timeline Output */}
          {pipelineRun && (
            <div className="mt-3 space-y-2 border-t border-slate-800 pt-3">
              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                <span>
                  Run <code className="text-sky-300">{pipelineRun.pipeline_run_id}</code> · Incident{" "}
                  <code className="text-sky-300">{pipelineRun.incident_id}</code> · Source:{" "}
                  <strong className="text-emerald-300">{pipelineRun.execution_source}</strong> · Completed:{" "}
                  <span>{pipelineRun.completed_at}</span>
                </span>
                <span>Actual AWS Deployed: {pipelineRun.actual_aws_deployed ? "YES" : "NO"}</span>
              </div>
              <div className="grid gap-2 md:grid-cols-3 lg:grid-cols-6">
                {pipelineRun.steps.map((st, idx) => (
                  <div
                    key={`${st.stage}-${idx}`}
                    className="rounded-lg border border-emerald-500/30 bg-emerald-950/20 p-2 text-[11px]"
                  >
                    <div className="flex items-center justify-between font-semibold text-emerald-300">
                      <span>{st.service}</span>
                      <CheckCircle2 className="h-3.5 w-3.5" />
                    </div>
                    <p className="mt-1 text-slate-300">{st.detail}</p>
                  </div>
                ))}
              </div>
            </div>
          )}

          {dlqResult && (
            <div className="mt-3 rounded-lg border border-amber-500/30 bg-amber-950/20 p-2.5 text-xs text-amber-100">
              <strong>SQS DLQ Redrive Verification:</strong> Published{" "}
              <code>{dlqResult.published_message_id}</code> → retried {dlqResult.delivery_attempts}{" "}
              attempts across visibility timeouts → moved to <code>{dlqResult.dlq_name}</code>:{" "}
              <strong>{dlqResult.moved_to_dlq ? "YES (verified)" : "NO"}</strong> (DLQ count:{" "}
              {dlqResult.dlq_message_count}).
            </div>
          )}

          {lambdaResult && (
            <div className="mt-3 rounded-lg border border-indigo-500/30 bg-slate-900 p-2.5 text-xs">
              <div className="flex items-center justify-between text-indigo-300">
                <strong>Lambda Execution ({lambdaResult.function_name})</strong>
                <span>
                  HTTP {lambdaResult.status_code}
                  {lambdaResult.function_error ? ` · FunctionError=${lambdaResult.function_error}` : " · OK"}
                </span>
              </div>
              <pre className="mt-1.5 overflow-x-auto text-[11px] text-slate-300">
                {JSON.stringify(lambdaResult.payload, null, 2)}
              </pre>
            </div>
          )}
        </div>
      </section>

      {/* Deployed Lambda Runtime Inspection */}
      {lambdaStatusData && lambdaStatusData.functions.length > 0 && (
        <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="flex items-center gap-1.5 text-sm font-semibold text-slate-100">
            <Terminal className="h-4 w-4 text-sky-400" />
            Deployed AWS Lambda Functions
          </h3>
          <div className="mt-2.5 grid gap-3 md:grid-cols-2">
            {lambdaStatusData.functions.map((fn) => (
              <div
                key={fn.function_name}
                className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs"
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono font-semibold text-sky-300">{fn.function_name}</span>
                  <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] uppercase text-emerald-300">
                    {fn.state}
                  </span>
                </div>
                <div className="mt-1 text-[11px] text-slate-400">
                  Runtime: <code className="text-slate-200">{fn.runtime}</code> · Arch:{" "}
                  <code className="text-slate-200">{fn.architectures.join(", ") || "x86_64"}</code> · Memory:{" "}
                  {fn.memory_size}MB · Timeout: {fn.timeout}s
                </div>
                <div className="mt-1 truncate text-[10px] text-slate-500">
                  Handler: {fn.handler} · Updated: {fn.last_modified}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* AWS Service Implementation Matrix */}
      <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <h3 className="text-sm font-semibold text-slate-100">
          AWS Service Implementation Matrix ({isLiveVerified ? "Live AWS Serverless" : "LocalStack vs Terraform"})
        </h3>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-800 text-[11px] uppercase text-slate-400">
                <th className="py-2 pr-3">Service</th>
                <th className="py-2 pr-3">Status</th>
                <th className="py-2 pr-3">Executed APIs / Operations</th>
                <th className="py-2 pr-3">Terraform Spec</th>
                <th className="py-2">Scope &amp; Notes</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {(awsStatus?.services ?? []).map((svc) => (
                <tr key={svc.service} className="align-top">
                  <td className="py-2 pr-3 font-semibold text-slate-100">{svc.service}</td>
                  <td className="py-2 pr-3">
                    <span
                      className={`inline-block rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ${
                        svc.status === "live_aws" || svc.status === "live_localstack"
                          ? "bg-emerald-500/20 text-emerald-300"
                          : svc.status === "terraform_validated_only"
                          ? "bg-sky-500/20 text-sky-300"
                          : "bg-slate-800 text-slate-300"
                      }`}
                    >
                      {svc.localstack_state}
                    </span>
                  </td>
                  <td className="py-2 pr-3 font-mono text-[11px] text-slate-300">
                    {svc.botocore_api}
                  </td>
                  <td className="py-2 pr-3 font-mono text-[11px] text-sky-300">
                    {svc.terraform_file}
                  </td>
                  <td className="py-2 text-slate-400">{svc.limitations}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Grid: S3 + SQS/SNS + DynamoDB + CloudWatch */}
      <div className="grid gap-4 lg:grid-cols-2">
        {/* S3 Artifacts */}
        <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="flex items-center gap-1.5 text-sm font-semibold text-slate-100">
            <FileArchive className="h-4 w-4 text-amber-400" />
            Amazon S3 Artifacts ({s3Data?.bucket ?? "sentinel-incidents"})
          </h3>
          <p className="mt-1 text-[11px] text-slate-400">
            BlockPublicAccess enabled · TLS bucket policy (`aws:SecureTransport`) &amp; 30d/90d lifecycle active.
          </p>
          <div className="mt-2.5 space-y-1.5">
            {(s3Data?.objects ?? []).slice(0, 8).map((obj) => (
              <div
                key={obj.key}
                className="flex items-center justify-between rounded border border-slate-800 bg-slate-950/70 px-2.5 py-1.5 text-xs"
              >
                <span className="truncate font-mono text-[11px] text-sky-300">{obj.key}</span>
                <button
                  type="button"
                  onClick={() => void handleInspectS3(obj.key)}
                  className="ml-2 shrink-0 rounded bg-slate-800 px-2 py-0.5 text-[11px] text-slate-200 hover:bg-slate-700"
                >
                  Inspect ({obj.size_bytes}B)
                </button>
              </div>
            ))}
            {(s3Data?.objects.length ?? 0) === 0 && (
              <p className="text-xs text-slate-500">No S3 objects uploaded yet — run the event pipeline above.</p>
            )}
          </div>
          {selectedS3Preview && (
            <div className="mt-3 rounded border border-slate-700 bg-slate-950 p-2.5">
              <div className="flex items-center justify-between text-[11px] text-amber-300">
                <code>{selectedS3Preview.key}</code>
                <button
                  type="button"
                  onClick={() => setSelectedS3Preview(null)}
                  className="text-slate-400 underline"
                >
                  Close
                </button>
              </div>
              <pre className="mt-1.5 max-h-48 overflow-auto text-[11px] text-slate-300">
                {selectedS3Preview.content}
              </pre>
            </div>
          )}
        </section>

        {/* SQS + SNS */}
        <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="flex items-center gap-1.5 text-sm font-semibold text-slate-100">
            <Server className="h-4 w-4 text-emerald-400" />
            Amazon SQS + DLQ &amp; Amazon SNS Fan-Out
          </h3>
          <div className="mt-2.5 grid gap-2 sm:grid-cols-2">
            {Object.entries(sqsData?.queues ?? {}).map(([label, q]) => (
              <div
                key={q.queue_name}
                className="rounded border border-slate-800 bg-slate-950/70 p-2.5 text-xs"
              >
                <div className="font-semibold uppercase text-sky-300">{label} Queue</div>
                <div className="font-mono text-[11px] text-slate-200">{q.queue_name}</div>
                <div className="mt-1 text-[11px] text-slate-400">
                  Available: <strong className="text-slate-100">{q.messages_available}</strong> · In-Flight:{" "}
                  <strong className="text-slate-100">{q.messages_in_flight}</strong> · Timeout: {q.visibility_timeout}s
                </div>
              </div>
            ))}
          </div>
          <div className="mt-3 rounded border border-slate-800 bg-slate-950/70 p-2.5 text-xs">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-emerald-300">
                SNS Topic: {snsData?.topic_name ?? "sentinel-incident-alerts"}
              </span>
              <span className="text-[11px] text-slate-400">
                {snsData?.subscription_count ?? 0} subscription(s)
              </span>
            </div>
            {(snsData?.recent_deliveries ?? []).slice(0, 3).map((d) => (
              <div key={d.message_id} className="mt-1.5 border-t border-slate-800 pt-1.5 text-[11px] text-slate-300">
                [{d.severity.toUpperCase()}] {d.subject} · <code className="text-slate-400">{d.message_id}</code>
              </div>
            ))}
          </div>
        </section>

        {/* DynamoDB Metadata Table */}
        <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="flex items-center gap-1.5 text-sm font-semibold text-slate-100">
            <Database className="h-4 w-4 text-indigo-400" />
            Amazon DynamoDB State ({ddbData?.table ?? "sentinel-incidents"})
          </h3>
          <div className="mt-2.5 space-y-1.5">
            {(ddbData?.items ?? []).slice(0, 6).map((item, idx) => (
              <div
                key={`${String(item.incident_id)}-${idx}`}
                className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-800 bg-slate-950/70 px-2.5 py-1.5 text-xs"
              >
                <div>
                  <span className="font-mono text-[11px] text-indigo-300">
                    {String(item.incident_id)}
                  </span>
                  <span className="ml-2 text-slate-300">{String(item.service)}</span>
                  {Boolean(item.updated_at) && (
                    <span className="ml-2 text-[10px] text-slate-500">
                      {String(item.updated_at)}
                    </span>
                  )}
                </div>
                <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] uppercase text-emerald-300">
                  {String(item.status)}
                </span>
              </div>
            ))}
          </div>
        </section>

        {/* CloudWatch Logs & Alarms */}
        <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="flex items-center gap-1.5 text-sm font-semibold text-slate-100">
            <Activity className="h-4 w-4 text-rose-400" />
            Amazon CloudWatch Logs, Metrics &amp; Alarms
          </h3>
          <div className="mt-2.5 space-y-2 text-xs">
            {(cwData?.alarms ?? []).map((al) => (
              <div
                key={al.alarm_name}
                className="flex items-center justify-between rounded border border-slate-800 bg-slate-950/70 p-2"
              >
                <div>
                  <div className="font-semibold text-slate-100">{al.alarm_name}</div>
                  <div className="text-[11px] text-slate-400">{al.state_reason || al.metric_name}</div>
                </div>
                <span
                  className={`rounded px-2 py-0.5 text-[10px] font-bold uppercase ${
                    al.state_value === "ALARM"
                      ? "bg-rose-500/20 text-rose-300"
                      : "bg-emerald-500/20 text-emerald-300"
                  }`}
                >
                  {al.state_value}
                </span>
              </div>
            ))}
            <div className="max-h-32 space-y-1 overflow-auto rounded border border-slate-800 bg-slate-950 p-2 font-mono text-[11px] text-slate-300">
              {(cwData?.log_events ?? []).slice(0, 8).map((ev, i) => (
                <div key={i} className="truncate">
                  {ev.message}
                </div>
              ))}
              {(cwData?.log_events.length ?? 0) === 0 && (
                <div className="text-slate-500">No log events streamed yet.</div>
              )}
            </div>
          </div>
        </section>
      </div>

      {/* IAM Least-Privilege Role Boundaries */}
      <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="flex items-center gap-1.5 text-sm font-semibold text-slate-100">
            <ShieldCheck className="h-4 w-4 text-emerald-400" />
            AWS IAM Least-Privilege Role Separation &amp; Policy Simulation
          </h3>
          <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-[11px] font-semibold text-emerald-300">
            {iamData?.all_static_checks_passed ? "All Policies Validated (Zero Wildcards)" : "Policy Warning"}
          </span>
        </div>
        <p className="mt-1 text-[11px] text-slate-400">{iamData?.iam_enforcement_note}</p>
        <div className="mt-3 grid gap-3 md:grid-cols-3">
          {(iamData?.roles ?? []).map((r) => (
            <div key={r.role_name} className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs">
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1 font-semibold text-sky-300">
                  <Lock className="h-3.5 w-3.5" />
                  {r.role_name}
                </span>
                <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] text-emerald-300">
                  {r.static_validation.valid ? "PASS" : "FAIL"}
                </span>
              </div>
              <div className="mt-1 font-medium text-slate-200">{r.duty}</div>
              <p className="mt-1 text-[11px] text-slate-400">{r.description}</p>
              {r.simulation_checks.length > 0 && (
                <div className="mt-2 space-y-1 border-t border-slate-800 pt-2">
                  {r.simulation_checks.map((chk) => (
                    <div key={chk.action} className="flex items-center justify-between text-[11px]">
                      <code className="text-slate-300">{chk.action}</code>
                      <span
                        className={
                          chk.decision === "allowed"
                            ? "font-semibold text-emerald-300"
                            : "font-semibold text-amber-300"
                        }
                      >
                        {chk.decision}
                      </span>
                    </div>
                  ))}
                </div>
              )}
              <button
                type="button"
                onClick={() => setExpandedRole(expandedRole === r.role_name ? null : r.role_name)}
                className="mt-2 text-[11px] text-sky-400 underline"
              >
                {expandedRole === r.role_name ? "Hide IAM Policy JSON" : "View IAM Policy JSON"}
              </button>
              {expandedRole === r.role_name && (
                <pre className="mt-2 max-h-40 overflow-auto rounded bg-slate-900 p-2 text-[10px] text-slate-300">
                  {JSON.stringify(r.policy_document, null, 2)}
                </pre>
              )}
            </div>
          ))}
        </div>
      </section>
    </div>
  );
};
