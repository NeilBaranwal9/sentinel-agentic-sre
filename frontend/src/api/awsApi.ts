import {
  STATIC_AWS_STATUS,
  STATIC_CLOUDWATCH,
  STATIC_DYNAMODB,
  STATIC_IAM,
  STATIC_S3_OBJECTS,
  STATIC_SNS_STATUS,
  STATIC_SQS_STATUS,
  simulateStaticAwsPipeline,
  simulateStaticLambdaInvoke,
} from "../data/staticDemo";
import { wsMarkAwsVerified } from "../lib/workspaceStore";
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
import { requestAwsLiveOrLocal } from "./backendTransport";

export const awsApi = {
  getAwsStatus(): Promise<AWSStatusResponse> {
    return requestAwsLiveOrLocal("/api/sentinel/aws/status", STATIC_AWS_STATUS);
  },

  async runAwsPipeline(scenarioId: string): Promise<AWSPipelineRunResponse> {
    const res = await requestAwsLiveOrLocal(
      `/api/sentinel/aws/pipeline/run?scenario_id=${encodeURIComponent(scenarioId)}`,
      simulateStaticAwsPipeline(scenarioId),
      { method: "POST" },
    );
    wsMarkAwsVerified();
    return res;
  },

  getAwsS3Objects(prefix = ""): Promise<AWSS3ObjectsResponse> {
    const suffix = prefix ? `?prefix=${encodeURIComponent(prefix)}` : "";
    return requestAwsLiveOrLocal(`/api/sentinel/aws/s3/objects${suffix}`, STATIC_S3_OBJECTS);
  },

  getAwsS3Object(key: string): Promise<{ key: string; content: string; content_type: string }> {
    const fallbackObj = {
      key,
      content: JSON.stringify(
        {
          incident_id: "demo-db-pool",
          note: "Snapshot S3 object preview (run Live AWS Pipeline for real S3 artifacts).",
          key,
        },
        null,
        2,
      ),
      content_type: "application/json",
    };
    return requestAwsLiveOrLocal(
      `/api/sentinel/aws/s3/object?key=${encodeURIComponent(key)}`,
      fallbackObj,
    );
  },

  getAwsSqsStatus(): Promise<AWSSQSStatusResponse> {
    return requestAwsLiveOrLocal("/api/sentinel/aws/sqs/status", STATIC_SQS_STATUS);
  },

  simulateAwsDlq(): Promise<AWSDlqSimResponse> {
    return requestAwsLiveOrLocal(
      "/api/sentinel/aws/sqs/simulate-dlq",
      {
        mode: "static_demo",
        source_queue: "sentinel-incidents-queue",
        dlq_name: "sentinel-incidents-dlq",
        published_message_id: "static-dlq-msg",
        delivery_attempts: 3,
        moved_to_dlq: true,
        dlq_message_count: 1,
      },
      { method: "POST" },
    );
  },

  getAwsSnsStatus(): Promise<AWSSNSStatusResponse> {
    return requestAwsLiveOrLocal("/api/sentinel/aws/sns/status", STATIC_SNS_STATUS);
  },

  getAwsLambdaStatus(): Promise<AWSLambdaStatusResponse> {
    return requestAwsLiveOrLocal("/api/sentinel/aws/lambda/status", {
      mode: "static_demo",
      functions: [
        {
          function_name: "sentinel-event-processor",
          function_arn: "arn:aws:lambda:us-east-1:000000000000:function:sentinel-event-processor",
          runtime: "python3.12",
          handler: "handler.lambda_handler",
          state: "Active",
          memory_size: 256,
          timeout: 30,
          last_modified: "2026-12-07T18:00:00Z",
          architectures: ["x86_64"],
        },
      ],
    });
  },

  invokeAwsLambda(scenarioId: string, forceError = false): Promise<AWSLambdaInvokeResponse> {
    return requestAwsLiveOrLocal(
      `/api/sentinel/aws/lambda/invoke?scenario_id=${encodeURIComponent(scenarioId)}&force_error=${forceError}`,
      simulateStaticLambdaInvoke(scenarioId, forceError),
      { method: "POST" },
    );
  },

  getAwsDynamoDb(service = ""): Promise<AWSDynamoDBResponse> {
    const qs = service ? `?service=${encodeURIComponent(service)}` : "";
    return requestAwsLiveOrLocal(`/api/sentinel/aws/dynamodb/incidents${qs}`, STATIC_DYNAMODB);
  },

  getAwsIamPolicies(): Promise<AWSIAMResponse> {
    return requestAwsLiveOrLocal("/api/sentinel/aws/iam/policies", STATIC_IAM);
  },

  getAwsCloudWatch(): Promise<AWSCloudWatchResponse> {
    return requestAwsLiveOrLocal("/api/sentinel/aws/cloudwatch/telemetry", STATIC_CLOUDWATCH);
  },
};
