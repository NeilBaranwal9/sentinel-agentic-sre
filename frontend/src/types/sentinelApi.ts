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
  ApprovalDecisionRequest,
  AuthSessionStatus,
  BenchmarkReport,
  ChaosStatusResponse,
  CustomIncidentInput,
  DemoScenarioSpec,
  EvalReport,
  ExecutionActionType,
  ExecutionRecord,
  GitHubPRRecord,
  IncidentDetailResponse,
  IncidentSummary,
  IntegrationsStatusResponse,
  K8sClusterState,
  PostmortemAnalytics,
  PostmortemRecord,
  RemediationProposal,
  RemediationType,
  RepoWorkspace,
  StreamEventEnvelope,
} from "./api";

export interface SentinelApiLike {
  getAuthSession?: () => Promise<AuthSessionStatus>;
  loginOperator?: (token: string, actor?: string) => Promise<AuthSessionStatus>;
  logoutOperator?: () => Promise<{ status: string }>;
  getDemoScenarios?: () => Promise<DemoScenarioSpec[]>;
  triggerDemoScenario?: (scenarioId: string) => Promise<{
    status: string;
    scenario_id: string;
    incident_id: string;
    detail: IncidentDetailResponse;
  }>;
  generateDemoPostmortem?: (incidentId: string) => Promise<PostmortemRecord>;
  inspectGitHubRepo?: (repoUrl: string, filePath?: string) => Promise<RepoWorkspace>;
  analyzeCustomIncident?: (input: CustomIncidentInput) => Promise<IncidentDetailResponse>;
  getChaosStatus: () => Promise<ChaosStatusResponse>;
  injectFault: (faultId: string) => Promise<Record<string, unknown>>;
  resetChaos: () => Promise<Record<string, unknown>>;
  toggleTraffic: (enabled: boolean, mode: "normal" | "burst") => Promise<Record<string, unknown>>;
  listIncidents: (limit?: number) => Promise<IncidentSummary[]>;
  getIncident: (incidentId: string) => Promise<IncidentDetailResponse>;
  approveIncident: (
    incidentId: string,
    decision: ApprovalDecisionRequest,
  ) => Promise<IncidentDetailResponse>;
  rejectIncident: (
    incidentId: string,
    decision: ApprovalDecisionRequest,
  ) => Promise<IncidentDetailResponse>;
  getLatestEvals: () => Promise<EvalReport>;
  getBenchmarks?: () => Promise<BenchmarkReport>;
  getBenchmarkHistory?: () => Promise<BenchmarkReport[]>;
  listRemediations?: (incidentId?: string) => Promise<RemediationProposal[]>;
  generateRemediation?: (
    incidentId: string,
    remediationType?: RemediationType,
  ) => Promise<RemediationProposal>;
  approveRemediation?: (
    proposalId: string,
    body: { actor: string; comment: string; expected_proposal_hash?: string },
  ) => Promise<RemediationProposal>;
  rejectRemediation?: (
    proposalId: string,
    body: { actor: string; comment: string; expected_proposal_hash?: string },
  ) => Promise<RemediationProposal>;
  createGitHubDraftPR?: (
    proposalId: string,
    body: { repo?: string; base_branch?: string; actor?: string },
  ) => Promise<GitHubPRRecord>;
  listGitHubPRs?: (incidentId?: string) => Promise<GitHubPRRecord[]>;
  listExecutions?: (incidentId?: string) => Promise<ExecutionRecord[]>;
  proposeExecution?: (body: {
    incident_id: string;
    proposal_id?: string;
    action_type: ExecutionActionType;
    target_service: string;
    parameters?: Record<string, unknown>;
    reason?: string;
  }) => Promise<ExecutionRecord>;
  approveExecution?: (
    executionId: string,
    body: { actor: string; reason: string; expected_action_hash?: string; ttl_seconds?: number },
  ) => Promise<ExecutionRecord>;
  rejectExecution?: (
    executionId: string,
    body: { actor: string; reason: string },
  ) => Promise<ExecutionRecord>;
  runExecution?: (executionId: string) => Promise<ExecutionRecord>;
  getK8sState?: () => Promise<K8sClusterState>;
  listPostmortems?: () => Promise<PostmortemRecord[]>;
  generatePostmortem?: (incidentId: string) => Promise<PostmortemRecord>;
  getPostmortemAnalytics?: () => Promise<PostmortemAnalytics>;
  postmortemExportUrl?: (incidentId: string, format: "md" | "pdf") => string;
  downloadPostmortemClient?: (pm: PostmortemRecord, format: "md" | "json") => void;
  getIntegrationsStatus?: () => Promise<IntegrationsStatusResponse>;
  testNotificationChannel?: (
    channel: "slack" | "pagerduty",
    targetHint?: string,
  ) => Promise<unknown>;
  resetSandboxWorkspace?: () => void;
  getAwsStatus?: () => Promise<AWSStatusResponse>;
  runAwsPipeline?: (scenarioId: string) => Promise<AWSPipelineRunResponse>;
  getAwsS3Objects?: (prefix?: string) => Promise<AWSS3ObjectsResponse>;
  getAwsS3Object?: (key: string) => Promise<{ key: string; content: string; content_type: string }>;
  getAwsSqsStatus?: () => Promise<AWSSQSStatusResponse>;
  simulateAwsDlq?: () => Promise<AWSDlqSimResponse>;
  getAwsSnsStatus?: () => Promise<AWSSNSStatusResponse>;
  getAwsLambdaStatus?: () => Promise<AWSLambdaStatusResponse>;
  invokeAwsLambda?: (scenarioId: string, forceError?: boolean) => Promise<AWSLambdaInvokeResponse>;
  getAwsDynamoDb?: (service?: string) => Promise<AWSDynamoDBResponse>;
  getAwsIamPolicies?: () => Promise<AWSIAMResponse>;
  getAwsCloudWatch?: () => Promise<AWSCloudWatchResponse>;
  subscribeIncidentStream: (
    incidentId: string,
    onEvent: (event: StreamEventEnvelope) => void,
    onError?: (err: Event) => void,
  ) => () => void;
}
