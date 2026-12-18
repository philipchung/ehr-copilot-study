import { useCallback, useMemo } from "react";

import type { TaskEditLeaseIdentityPayload } from "../../../../api/requestTypes";
import { useWorkflowEditSessionLock } from "../../../../stores/workflowEditSessionLock";

type WorkflowTimerAuthorityOptions = {
  interactionEnabled?: boolean;
  trackingEnabled?: boolean;
  wallClockEnabled?: boolean;
};

export type WorkflowTimerAuthority = {
  interactionEnabled: boolean;
  leaseIdentity: TaskEditLeaseIdentityPayload | null;
  trackingEnabled: boolean;
  wallClockEnabled: boolean;
};

export type WorkflowEditBlockReason =
  | "local_lock_unavailable"
  | "server_lease_blocked"
  | "server_lease_failed"
  | "server_lease_pending"
  | null;

export type WorkflowEditAuthority = {
  buildTimerAuthority: (options?: WorkflowTimerAuthorityOptions) => WorkflowTimerAuthority;
  canEdit: boolean;
  canSyncDraft: boolean;
  canTakeOver: boolean;
  editBlockReason: WorkflowEditBlockReason;
  leaseIdentity: TaskEditLeaseIdentityPayload | null;
  localLeaseStatus: ReturnType<typeof useWorkflowEditSessionLock>["status"];
  serverLeaseError: string | null;
  serverLeaseStatus: ReturnType<typeof useWorkflowEditSessionLock>["serverLeaseStatus"];
  takeOver: ReturnType<typeof useWorkflowEditSessionLock>["takeOver"];
};

export function useWorkflowEditAuthority(options: {
  fallbackAuthenticatedUserId?: string | null;
  isAdminView: boolean;
  leaseRequired?: boolean;
  serverCanEdit: boolean;
  taskId: string;
  taskWorkArtifactId: string | null;
  workflowCanEdit: boolean;
}): WorkflowEditAuthority {
  const lockEnabled =
    Boolean((options.workflowCanEdit && options.serverCanEdit) || options.leaseRequired) &&
    !options.isAdminView;
  const lock = useWorkflowEditSessionLock({
    enabled: lockEnabled,
    fallbackAuthenticatedUserId: options.fallbackAuthenticatedUserId,
    taskId: options.taskId,
    taskWorkArtifactId: options.taskWorkArtifactId,
  });
  const localLockOwned = !lockEnabled || lock.status === "owned";
  const serverLeaseOwned = !lockEnabled || lock.serverLeaseStatus === "owned";
  const leaseAvailable = lockEnabled && localLockOwned && serverLeaseOwned;
  const canEdit =
    options.workflowCanEdit &&
    options.serverCanEdit &&
    (!lockEnabled || (localLockOwned && serverLeaseOwned));
  const leaseIdentity = leaseAvailable ? lock.leaseIdentity : null;
  const editBlockReason: WorkflowEditBlockReason =
    (options.workflowCanEdit || options.leaseRequired) &&
    !options.isAdminView &&
    (options.serverCanEdit || options.leaseRequired) &&
    lockEnabled
      ? !localLockOwned
        ? "local_lock_unavailable"
        : lock.serverLeaseStatus === "pending"
          ? "server_lease_pending"
          : lock.serverLeaseStatus === "blocked"
            ? "server_lease_blocked"
            : lock.serverLeaseStatus === "failed"
              ? "server_lease_failed"
              : null
      : null;
  const canSyncDraft = Boolean(
    options.workflowCanEdit &&
      !options.isAdminView &&
      canEdit &&
      leaseIdentity,
  );

  const buildTimerAuthority = useCallback(
    (timerOptions: WorkflowTimerAuthorityOptions = {}): WorkflowTimerAuthority => ({
      interactionEnabled: canEdit && (timerOptions.interactionEnabled ?? true),
      leaseIdentity,
      trackingEnabled: canEdit && (timerOptions.trackingEnabled ?? true),
      wallClockEnabled: canEdit && (timerOptions.wallClockEnabled ?? true),
    }),
    [canEdit, leaseIdentity],
  );

  return useMemo(
    () => ({
      buildTimerAuthority,
      canEdit,
      canSyncDraft,
      canTakeOver: lock.canTakeOver,
      editBlockReason,
      leaseIdentity,
      localLeaseStatus: lock.status,
      serverLeaseError: lock.serverLeaseError,
      serverLeaseStatus: lock.serverLeaseStatus,
      takeOver: lock.takeOver,
    }),
    [
      buildTimerAuthority,
      canEdit,
      canSyncDraft,
      editBlockReason,
      leaseIdentity,
      lock.canTakeOver,
      lock.serverLeaseError,
      lock.serverLeaseStatus,
      lock.status,
      lock.takeOver,
    ],
  );
}
