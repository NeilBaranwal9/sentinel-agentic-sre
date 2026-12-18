import { awsApi } from "./awsApi";
import {
  AWS_LIVE_ENABLED,
  configureBackendApiUrl,
  getEffectiveApiBaseUrl,
  isAwsLiveMode,
  isStaticDemoActive,
  probeBackendHealth,
} from "./backendTransport";
import { inspectGitHubRepo } from "./githubClient";
import { opsApi } from "./opsApi";

export {
  AWS_LIVE_ENABLED,
  configureBackendApiUrl,
  getEffectiveApiBaseUrl,
  isAwsLiveMode,
  isStaticDemoActive,
  probeBackendHealth,
};

export const sentinelApi = {
  ...opsApi,
  ...awsApi,
  inspectGitHubRepo,
};
