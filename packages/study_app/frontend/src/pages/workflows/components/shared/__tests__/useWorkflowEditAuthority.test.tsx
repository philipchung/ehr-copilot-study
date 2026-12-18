import { renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useWorkflowEditAuthority } from "../useWorkflowEditAuthority";

const { leaseIdentity, useWorkflowEditSessionLockMock } = vi.hoisted(() => ({
  leaseIdentity: {
    client_device_id: "device-test",
    client_session_id: "session-test",
    tab_instance_id: "tab-test",
    task_work_artifact_id: "artifact-test",
  },
  useWorkflowEditSessionLockMock: vi.fn(),
}));

vi.mock("../../../../../stores/workflowEditSessionLock", () => ({
  useWorkflowEditSessionLock: useWorkflowEditSessionLockMock,
}));

function renderAuthority() {
  return renderHook(() =>
    useWorkflowEditAuthority({
      fallbackAuthenticatedUserId: "user-test",
      isAdminView: false,
      serverCanEdit: true,
      taskId: "task-test",
      taskWorkArtifactId: "artifact-test",
      workflowCanEdit: true,
    }),
  );
}

function renderLeaseRequiredAuthority() {
  return renderHook(() =>
    useWorkflowEditAuthority({
      fallbackAuthenticatedUserId: "user-test",
      isAdminView: false,
      leaseRequired: true,
      serverCanEdit: true,
      taskId: "task-test",
      taskWorkArtifactId: "artifact-test",
      workflowCanEdit: false,
    }),
  );
}

describe("useWorkflowEditAuthority", () => {
  beforeEach(() => {
    useWorkflowEditSessionLockMock.mockReset();
    useWorkflowEditSessionLockMock.mockReturnValue({
      canEdit: true,
      canTakeOver: false,
      leaseIdentity,
      serverLeaseError: null,
      serverLeaseStatus: "owned",
      status: "owned",
      takeOver: vi.fn(),
    });
  });

  it("allows editing, draft sync, and timer authority only after the server lease is owned", () => {
    const { result } = renderAuthority();

    expect(result.current.canEdit).toBe(true);
    expect(result.current.canSyncDraft).toBe(true);
    expect(result.current.editBlockReason).toBeNull();
    expect(result.current.leaseIdentity).toBe(leaseIdentity);
    expect(result.current.buildTimerAuthority()).toEqual({
      interactionEnabled: true,
      leaseIdentity,
      trackingEnabled: true,
      wallClockEnabled: true,
    });
  });

  it("blocks editing, draft sync, and timer authority while the server lease is pending", () => {
    useWorkflowEditSessionLockMock.mockReturnValue({
      canEdit: false,
      canTakeOver: false,
      leaseIdentity,
      serverLeaseError: null,
      serverLeaseStatus: "pending",
      status: "owned",
      takeOver: vi.fn(),
    });

    const { result } = renderAuthority();

    expect(result.current.canEdit).toBe(false);
    expect(result.current.canSyncDraft).toBe(false);
    expect(result.current.editBlockReason).toBe("server_lease_pending");
    expect(result.current.leaseIdentity).toBeNull();
    expect(result.current.buildTimerAuthority()).toEqual({
      interactionEnabled: false,
      leaseIdentity: null,
      trackingEnabled: false,
      wallClockEnabled: false,
    });
  });

  it("reports local lock blockers before server lease state", () => {
    useWorkflowEditSessionLockMock.mockReturnValue({
      canEdit: false,
      canTakeOver: true,
      leaseIdentity,
      serverLeaseError: null,
      serverLeaseStatus: "pending",
      status: "blocked",
      takeOver: vi.fn(),
    });

    const { result } = renderAuthority();

    expect(result.current.canEdit).toBe(false);
    expect(result.current.editBlockReason).toBe("local_lock_unavailable");
    expect(result.current.leaseIdentity).toBeNull();
  });

  it("exposes lease identity for reviewer actions without enabling draft editing", () => {
    const { result } = renderLeaseRequiredAuthority();

    expect(result.current.canEdit).toBe(false);
    expect(result.current.canSyncDraft).toBe(false);
    expect(result.current.leaseIdentity).toBe(leaseIdentity);
    expect(result.current.buildTimerAuthority()).toEqual({
      interactionEnabled: false,
      leaseIdentity,
      trackingEnabled: false,
      wallClockEnabled: false,
    });
  });

  it("does not acquire a lease for read-only workflow steps", () => {
    const { result } = renderHook(() =>
      useWorkflowEditAuthority({
        fallbackAuthenticatedUserId: "user-test",
        isAdminView: false,
        serverCanEdit: false,
        taskId: "task-test",
        taskWorkArtifactId: "artifact-test",
        workflowCanEdit: true,
      }),
    );

    expect(useWorkflowEditSessionLockMock).toHaveBeenCalledWith({
      enabled: false,
      fallbackAuthenticatedUserId: "user-test",
      taskId: "task-test",
      taskWorkArtifactId: "artifact-test",
    });
    expect(result.current.canEdit).toBe(false);
    expect(result.current.canSyncDraft).toBe(false);
    expect(result.current.editBlockReason).toBeNull();
    expect(result.current.leaseIdentity).toBeNull();
  });
});
