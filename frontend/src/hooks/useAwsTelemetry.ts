import { useCallback, useEffect, useRef, useState } from "react";
import type { SentinelApiLike } from "../App";
import type {
  AppPageId,
  AWSCloudWatchResponse,
  AWSDynamoDBResponse,
  AWSIAMResponse,
  AWSLambdaStatusResponse,
  AWSS3ObjectsResponse,
  AWSSNSStatusResponse,
  AWSSQSStatusResponse,
  AWSStatusResponse,
  WorkflowStage,
} from "../types/api";

export interface UseAwsTelemetryResult {
  awsStatus: AWSStatusResponse | null;
  awsS3Data: AWSS3ObjectsResponse | null;
  awsSqsData: AWSSQSStatusResponse | null;
  awsSnsData: AWSSNSStatusResponse | null;
  awsLambdaData: AWSLambdaStatusResponse | null;
  awsDdbData: AWSDynamoDBResponse | null;
  awsIamData: AWSIAMResponse | null;
  awsCwData: AWSCloudWatchResponse | null;
  awsError: string | null;
  loadingAws: boolean;
  loadAwsStatusOnly: () => Promise<void>;
  loadAwsData: () => Promise<void>;
}

export function useAwsTelemetry(
  api: SentinelApiLike,
  stage: WorkflowStage,
  activePage: AppPageId,
): UseAwsTelemetryResult {
  const [awsStatus, setAwsStatus] = useState<AWSStatusResponse | null>(null);
  const [awsS3Data, setAwsS3Data] = useState<AWSS3ObjectsResponse | null>(null);
  const [awsSqsData, setAwsSqsData] = useState<AWSSQSStatusResponse | null>(null);
  const [awsSnsData, setAwsSnsData] = useState<AWSSNSStatusResponse | null>(null);
  const [awsLambdaData, setAwsLambdaData] = useState<AWSLambdaStatusResponse | null>(null);
  const [awsDdbData, setAwsDdbData] = useState<AWSDynamoDBResponse | null>(null);
  const [awsIamData, setAwsIamData] = useState<AWSIAMResponse | null>(null);
  const [awsCwData, setAwsCwData] = useState<AWSCloudWatchResponse | null>(null);
  const [awsError, setAwsError] = useState<string | null>(null);
  const [loadingAws, setLoadingAws] = useState(false);

  const awsLoadInFlightRef = useRef(false);

  const loadAwsStatusOnly = useCallback(async () => {
    if (!api.getAwsStatus) return;
    try {
      const status = await api.getAwsStatus();
      setAwsStatus(status);
      setAwsError(null);
    } catch (err) {
      setAwsStatus(null);
      setAwsError(err instanceof Error ? err.message : "Failed checking AWS infrastructure status");
    }
  }, [api]);

  // Max-2-concurrency batching prevents 429 Lambda throttling on 10-concurrency AWS quota
  const loadAwsData = useCallback(async () => {
    if (!api.getAwsStatus || awsLoadInFlightRef.current) return;
    awsLoadInFlightRef.current = true;
    setLoadingAws(true);
    setAwsError(null);
    try {
      const runSafe = async <T,>(fn?: () => Promise<T>): Promise<T | null> => {
        if (!fn) return null;
        try {
          return await fn();
        } catch (err) {
          setAwsError((prev) => prev ?? (err instanceof Error ? err.message : "AWS request failed"));
          return null;
        }
      };

      const [status, s3] = await Promise.all([
        runSafe(() => api.getAwsStatus!()),
        runSafe(api.getAwsS3Objects ? () => api.getAwsS3Objects!() : undefined),
      ]);
      const [sqs, sns] = await Promise.all([
        runSafe(api.getAwsSqsStatus ? () => api.getAwsSqsStatus!() : undefined),
        runSafe(api.getAwsSnsStatus ? () => api.getAwsSnsStatus!() : undefined),
      ]);
      const [lambdaSt, ddb] = await Promise.all([
        runSafe(api.getAwsLambdaStatus ? () => api.getAwsLambdaStatus!() : undefined),
        runSafe(api.getAwsDynamoDb ? () => api.getAwsDynamoDb!() : undefined),
      ]);
      const [iam, cw] = await Promise.all([
        runSafe(api.getAwsIamPolicies ? () => api.getAwsIamPolicies!() : undefined),
        runSafe(api.getAwsCloudWatch ? () => api.getAwsCloudWatch!() : undefined),
      ]);

      setAwsStatus(status);
      if (s3) setAwsS3Data(s3);
      if (sqs) setAwsSqsData(sqs);
      if (sns) setAwsSnsData(sns);
      if (lambdaSt) setAwsLambdaData(lambdaSt);
      if (ddb) setAwsDdbData(ddb);
      if (iam) setAwsIamData(iam);
      if (cw) setAwsCwData(cw);
    } catch (err) {
      setAwsError(err instanceof Error ? err.message : "Failed loading AWS resources");
    } finally {
      awsLoadInFlightRef.current = false;
      setLoadingAws(false);
    }
  }, [api]);

  // Single 90s visibility-paused heartbeat strictly on Live AWS Stack tab
  useEffect(() => {
    if (stage !== "workspace" || activePage !== "aws") return;
    const heartbeat = window.setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      void loadAwsStatusOnly();
    }, 90_000);
    return () => window.clearInterval(heartbeat);
  }, [stage, activePage, loadAwsStatusOnly]);

  return {
    awsStatus,
    awsS3Data,
    awsSqsData,
    awsSnsData,
    awsLambdaData,
    awsDdbData,
    awsIamData,
    awsCwData,
    awsError,
    loadingAws,
    loadAwsStatusOnly,
    loadAwsData,
  };
}
