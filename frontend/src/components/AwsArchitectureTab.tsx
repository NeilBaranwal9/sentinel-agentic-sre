import React, { useState } from "react";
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
import { AwsServiceMatrix } from "./aws/AwsServiceMatrix";
import { AwsStatusBanner, deriveAwsModePill } from "./aws/AwsStatusBanner";
import { AwsTelemetryGrid } from "./aws/AwsTelemetryGrid";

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
      awsStatus?.healthy === true,
  );
  const modePill = deriveAwsModePill(
    awsStatus,
    awsError,
    isLiveModeConfigured,
    isStaticMode,
    isLiveVerified,
  );

  const runAction = async (fallbackMsg: string, action: () => Promise<void>) => {
    setBusyPipeline(true);
    setActionError(null);
    try {
      await action();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : fallbackMsg);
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
      <AwsStatusBanner
        awsStatus={awsStatus}
        awsError={awsError}
        actionError={actionError}
        isLiveVerified={isLiveVerified}
        modePill={modePill}
        loading={loading}
        scenarioId={scenarioId}
        onChangeScenarioId={setScenarioId}
        forceLambdaError={forceLambdaError}
        onToggleForceError={setForceLambdaError}
        busyPipeline={busyPipeline}
        pipelineRun={pipelineRun}
        dlqResult={dlqResult}
        lambdaResult={lambdaResult}
        onRefresh={onRefresh}
        onRunPipeline={() =>
          void runAction("Pipeline execution failed.", async () => {
            const res = await onRunPipeline(scenarioId);
            if (res) setPipelineRun(res);
            onRefresh();
          })
        }
        onDlqTest={() =>
          void runAction("SQS DLQ redrive simulation failed.", async () => {
            const res = await onSimulateDlq();
            if (res) setDlqResult(res);
            onRefresh();
          })
        }
        onLambdaInvoke={() =>
          void runAction("AWS Lambda invocation failed.", async () => {
            const res = await onInvokeLambda(scenarioId, forceLambdaError);
            if (res) setLambdaResult(res);
          })
        }
      />

      <AwsServiceMatrix
        isLiveVerified={isLiveVerified}
        lambdaStatusData={lambdaStatusData}
        services={awsStatus?.services ?? []}
      />

      <AwsTelemetryGrid
        s3Data={s3Data}
        sqsData={sqsData}
        snsData={snsData}
        ddbData={ddbData}
        iamData={iamData}
        cwData={cwData}
        selectedS3Preview={selectedS3Preview}
        onInspectS3={(key) => void handleInspectS3(key)}
        onCloseS3Preview={() => setSelectedS3Preview(null)}
        expandedRole={expandedRole}
        onToggleRole={(name) => setExpandedRole(expandedRole === name ? null : name)}
      />
    </div>
  );
};
