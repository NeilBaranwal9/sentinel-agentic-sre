import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import App, { type SentinelApiLike } from "../App";
import {
  STATIC_AWS_STATUS,
  STATIC_BENCHMARK_REPORT,
  STATIC_CHAOS_STATUS,
  STATIC_CLOUDWATCH,
  STATIC_DYNAMODB,
  STATIC_EVAL_REPORT,
  STATIC_IAM,
  STATIC_INCIDENT_DETAILS,
  STATIC_INCIDENTS,
  STATIC_S3_OBJECTS,
  STATIC_SNS_STATUS,
  STATIC_SQS_STATUS,
  simulateStaticAwsPipeline,
} from "../data/staticDemo";

describe("AWS & LocalStack Architecture Tab", () => {
  it("renders mandatory truth badges and drives the SQS->Lambda->DynamoDB->SNS->S3->CloudWatch pipeline", async () => {
    const runAwsPipeline = vi.fn(async (sid: string) => simulateStaticAwsPipeline(sid));
    const mockApi: SentinelApiLike = {
      getChaosStatus: vi.fn(async () => STATIC_CHAOS_STATUS),
      injectFault: vi.fn(async () => ({})),
      resetChaos: vi.fn(async () => ({})),
      toggleTraffic: vi.fn(async () => ({})),
      listIncidents: vi.fn(async () => STATIC_INCIDENTS),
      getIncident: vi.fn(async (id: string) => STATIC_INCIDENT_DETAILS[id] ?? STATIC_INCIDENT_DETAILS["demo-db-pool"]),
      approveIncident: vi.fn(async () => STATIC_INCIDENT_DETAILS["demo-db-pool"]),
      rejectIncident: vi.fn(async () => STATIC_INCIDENT_DETAILS["demo-db-pool"]),
      getLatestEvals: vi.fn(async () => STATIC_EVAL_REPORT),
      getBenchmarks: vi.fn(async () => STATIC_BENCHMARK_REPORT),
      getBenchmarkHistory: vi.fn(async () => [STATIC_BENCHMARK_REPORT]),
      subscribeIncidentStream: vi.fn(() => () => {}),
      getAwsStatus: vi.fn(async () => STATIC_AWS_STATUS),
      getAwsS3Objects: vi.fn(async () => STATIC_S3_OBJECTS),
      getAwsSqsStatus: vi.fn(async () => STATIC_SQS_STATUS),
      getAwsSnsStatus: vi.fn(async () => STATIC_SNS_STATUS),
      getAwsDynamoDb: vi.fn(async () => STATIC_DYNAMODB),
      getAwsIamPolicies: vi.fn(async () => STATIC_IAM),
      getAwsCloudWatch: vi.fn(async () => STATIC_CLOUDWATCH),
      runAwsPipeline,
    };

    render(<App api={mockApi} initialStage="workspace" />);

    expect(
      screen.getAllByText(/LOCAL AWS EMULATION — NO AWS RESOURCES DEPLOYED/i).length
    ).toBeGreaterThanOrEqual(1);
    expect(
      screen.getAllByText(/TERRAFORM — DEPLOYMENT CONFIGURATION VALIDATED/i).length
    ).toBeGreaterThanOrEqual(1);

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /^Live AWS Stack$/i }));

    await waitFor(() =>
      expect(screen.getByText(/Interactive Event Pipeline/i)).toBeInTheDocument()
    );
    expect(screen.getByText(/sentinel-investigation-role/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Run Event Pipeline/i }));
    await waitFor(() => expect(runAwsPipeline).toHaveBeenCalledWith("demo-db-pool"));
    expect(await screen.findByText(/aws-pipe-static/i)).toBeInTheDocument();
  });
});
