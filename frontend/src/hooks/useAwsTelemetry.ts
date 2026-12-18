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

async function runSafeAwsCall<T>(
  fn: (() => Promise<T>) | undefined,
  onFirstError: (msg: string) => void,
): Promise<T | null> {
  if (!fn) return null;
  try {
    return await fn();
  } catch (err) {
    onFirstError(err instanceof Error ? err.message : "AWS request failed");
    return null;
  }
}

async function fetchAwsTelemetryBatches(
  api: SentinelApiLike,
  onFirstError: (msg: string) => void,
) {
  // Max-2-concurrency batching prevents 429 Lambda throttling on 10-concurrency AWS quota
  const [status, s3] = await Promise.all([
    runSafeAwsCall(api.getAwsStatus, onFirstError),
    runSafeAwsCall(api.getAwsS3Objects, onFirstError),
  ]);
  const [sqs, sns] = await Promise.all([
    runSafeAwsCall(api.getAwsSqsStatus, onFirstError),
    runSafeAwsCall(api.getAwsSnsStatus, onFirstError),
  ]);
  const [lambdaSt, ddb] = await Promise.all([
    runSafeAwsCall(api.getAwsLambdaStatus, onFirstError),
    runSafeAwsCall(api.getAwsDynamoDb, onFirstError),
  ]);
  const [iam, cw] = await Promise.all([
    runSafeAwsCall(api.getAwsIamPolicies, onFirstError),
    runSafeAwsCall(api.getAwsCloudWatch, onFirstError),
  ]);
  return { status, s3, sqs, sns, lambdaSt, ddb, iam, cw };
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
      setAwsStatus(await api.getAwsStatus());
      setAwsError(null);
    } catch (err) {
      setAwsStatus(null);
      setAwsError(err instanceof Error ? err.message : "Failed checking AWS infrastructure status");
    }
  }, [api]);

  const loadAwsData = useCallback(async () => {
    if (!api.getAwsStatus || awsLoadInFlightRef.current) return;
    awsLoadInFlightRef.current = true;
    setLoadingAws(true);
    setAwsError(null);
    try {
      const batch = await fetchAwsTelemetryBatches(api, (msg) =>
        setAwsError((prev) => prev ?? msg),
      );
      setAwsStatus(batch.status);
      if (batch.s3) setAwsS3Data(batch.s3);
      if (batch.sqs) setAwsSqsData(batch.sqs);
      if (batch.sns) setAwsSnsData(batch.sns);
      if (batch.lambdaSt) setAwsLambdaData(batch.lambdaSt);
      if (batch.ddb) setAwsDdbData(batch.ddb);
      if (batch.iam) setAwsIamData(batch.iam);
      if (batch.cw) setAwsCwData(batch.cw);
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
