import { useAuthAndRepoActions, type AuthRepoActionsArgs } from "./useAuthAndRepoActions";
import { useIncidentChaosActions } from "./useIncidentChaosActions";

interface UseWorkspaceActionsArgs extends AuthRepoActionsArgs {
  setApiBaseUrl: (url: string) => void;
}

export function useWorkspaceActions(args: UseWorkspaceActionsArgs) {
  const authAndRepo = useAuthAndRepoActions(args);
  const incidentAndChaos = useIncidentChaosActions(args.api, args.ws, args.setApiBaseUrl);
  return { ...authAndRepo, ...incidentAndChaos };
}
