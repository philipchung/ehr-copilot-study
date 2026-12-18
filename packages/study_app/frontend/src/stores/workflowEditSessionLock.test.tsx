import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, ReliabilityCause, ReliabilityClass } from "../api/client";
import {
  acquireTaskEditLease,
  releaseTaskEditLease,
  renewTaskEditLease,
  takeoverTaskEditLease,
} from "../api/workflows";
import { setAuthenticatedClientUserId } from "./clientIdentity";
import { useWorkflowEditSessionLock } from "./workflowEditSessionLock";

vi.mock("../api/workflows", () => ({
  acquireTaskEditLease: vi.fn(),
  releaseTaskEditLease: vi.fn(),
  renewTaskEditLease: vi.fn(),
  takeoverTaskEditLease: vi.fn(),
}));

function editLeaseResponse(options: {
  isCurrentOwner?: boolean;
  isExpired?: boolean;
  leaseGeneration?: number;
} = {}) {
  return {
    lease: {
      acquired_at: "2026-05-11T00:00:00Z",
      is_current_owner: options.isCurrentOwner ?? true,
      is_expired: options.isExpired ?? false,
      lease_generation: options.leaseGeneration ?? 1,
    },
    task_work_artifact_id: "artifact-1",
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((promiseResolve, promiseReject) => {
    resolve = promiseResolve;
    reject = promiseReject;
  });
  return { promise, reject, resolve };
}

function setNavigatorOnline(value: boolean) {
  Object.defineProperty(navigator, "onLine", {
    configurable: true,
    value,
  });
}

async function flushPromises() {
  for (let index = 0; index < 5; index += 1) {
    await Promise.resolve();
  }
}

describe("useWorkflowEditSessionLock", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    window.localStorage.clear();
    window.sessionStorage.clear();
    setAuthenticatedClientUserId("user-test");
    setNavigatorOnline(true);
    vi.mocked(acquireTaskEditLease).mockResolvedValue(editLeaseResponse() as never);
    vi.mocked(renewTaskEditLease).mockResolvedValue(editLeaseResponse() as never);
    vi.mocked(releaseTaskEditLease).mockResolvedValue(editLeaseResponse() as never);
    vi.mocked(takeoverTaskEditLease).mockResolvedValue(editLeaseResponse() as never);
  });

  afterEach(() => {
    setNavigatorOnline(true);
    vi.useRealTimers();
  });

  it("keeps an owned server lease usable during transient renewal failures", async () => {
    const { result, unmount } = renderHook(() =>
      useWorkflowEditSessionLock({
        enabled: true,
        fallbackAuthenticatedUserId: "user-test",
        taskId: "task-1",
        taskWorkArtifactId: "artifact-1",
      }),
    );

    await act(async () => {
      await flushPromises();
    });

    expect(result.current.serverLeaseStatus).toBe("owned");

    vi.mocked(renewTaskEditLease).mockRejectedValue(
      new ApiError(0, "Network request failed.", null, {
        causeCode: ReliabilityCause.Timeout,
        classCode: ReliabilityClass.Timeout,
        retryable: true,
        timedOut: true,
      }),
    );
    vi.mocked(acquireTaskEditLease).mockRejectedValue(
      new ApiError(503, "Service temporarily unavailable.", null, {
        causeCode: ReliabilityCause.ServerError,
        classCode: ReliabilityClass.Server,
        retryable: true,
        timedOut: false,
      }),
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(15_000);
      await flushPromises();
    });

    expect(result.current.status).toBe("owned");
    expect(result.current.serverLeaseStatus).toBe("owned");
    expect(result.current.canEdit).toBe(true);
    expect(result.current.serverLeaseError).toBe(
      "Study App could not reach the server to verify edit ownership. The task is read-only until ownership can be confirmed.",
    );

    unmount();
  });

  it("fails closed when initial server lease ownership cannot be verified", async () => {
    vi.mocked(acquireTaskEditLease).mockRejectedValue(
      new ApiError(503, "Service temporarily unavailable.", null, {
        causeCode: ReliabilityCause.ServerError,
        classCode: ReliabilityClass.Server,
        retryable: true,
        timedOut: false,
      }),
    );

    const { result, unmount } = renderHook(() =>
      useWorkflowEditSessionLock({
        enabled: true,
        fallbackAuthenticatedUserId: "user-test",
        taskId: "task-1",
        taskWorkArtifactId: "artifact-1",
      }),
    );

    await act(async () => {
      await flushPromises();
    });

    expect(result.current.status).toBe("owned");
    expect(result.current.serverLeaseStatus).toBe("failed");
    expect(result.current.canEdit).toBe(false);
    expect(result.current.serverLeaseError).toBe(
      "Study App could not reach the server to verify edit ownership. The task is read-only until ownership can be confirmed.",
    );

    unmount();
  });

  it("keeps the server lease during same-tab remounts", async () => {
    const first = renderHook(() =>
      useWorkflowEditSessionLock({
        enabled: true,
        fallbackAuthenticatedUserId: "user-test",
        taskId: "task-1",
        taskWorkArtifactId: "artifact-1",
      }),
    );

    await act(async () => {
      await flushPromises();
    });

    expect(first.result.current.serverLeaseStatus).toBe("owned");
    first.unmount();

    const second = renderHook(() =>
      useWorkflowEditSessionLock({
        enabled: true,
        fallbackAuthenticatedUserId: "user-test",
        taskId: "task-1",
        taskWorkArtifactId: "artifact-1",
      }),
    );

    await act(async () => {
      await flushPromises();
      await vi.advanceTimersByTimeAsync(1_000);
      await flushPromises();
    });

    expect(second.result.current.serverLeaseStatus).toBe("owned");
    expect(releaseTaskEditLease).not.toHaveBeenCalled();

    second.unmount();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
      await flushPromises();
    });

    expect(releaseTaskEditLease).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({
        lease_acquired_at: "2026-05-11T00:00:00Z",
        lease_generation: 1,
        task_work_artifact_id: "artifact-1",
      }),
    );
  });

  it("fails closed when renew and reacquire hit a non-retryable lease error", async () => {
    const { result, unmount } = renderHook(() =>
      useWorkflowEditSessionLock({
        enabled: true,
        fallbackAuthenticatedUserId: "user-test",
        taskId: "task-1",
        taskWorkArtifactId: "artifact-1",
      }),
    );

    await act(async () => {
      await flushPromises();
    });

    expect(result.current.serverLeaseStatus).toBe("owned");

    vi.mocked(renewTaskEditLease).mockRejectedValue(
      new ApiError(400, "Lease payload is invalid.", null, {
        causeCode: ReliabilityCause.BadRequest,
        classCode: ReliabilityClass.Client,
        retryable: false,
        timedOut: false,
      }),
    );
    vi.mocked(acquireTaskEditLease).mockRejectedValue(
      new ApiError(400, "Lease payload is invalid.", null, {
        causeCode: ReliabilityCause.BadRequest,
        classCode: ReliabilityClass.Client,
        retryable: false,
        timedOut: false,
      }),
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(15_000);
      await flushPromises();
    });

    expect(result.current.serverLeaseStatus).toBe("failed");
    expect(result.current.canEdit).toBe(false);
    expect(result.current.serverLeaseError).toBe("Lease payload is invalid.");

    unmount();
  });

  it("blocks editing and withholds lease identity until takeover returns a lease generation", async () => {
    vi.mocked(acquireTaskEditLease).mockResolvedValueOnce(
      editLeaseResponse({ isCurrentOwner: false, leaseGeneration: 3 }) as never,
    );
    const takeover = deferred<ReturnType<typeof editLeaseResponse>>();
    vi.mocked(takeoverTaskEditLease).mockReturnValueOnce(takeover.promise as never);

    const { result, unmount } = renderHook(() =>
      useWorkflowEditSessionLock({
        enabled: true,
        fallbackAuthenticatedUserId: "user-test",
        taskId: "task-1",
        taskWorkArtifactId: "artifact-1",
      }),
    );

    await act(async () => {
      await flushPromises();
    });

    expect(result.current.serverLeaseStatus).toBe("blocked");
    expect(result.current.canEdit).toBe(false);
    expect(result.current.canTakeOver).toBe(true);
    expect(result.current.leaseIdentity).toBeNull();

    act(() => {
      result.current.takeOver();
    });

    expect(takeoverTaskEditLease).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({
        client_device_id: expect.any(String),
        client_session_id: expect.any(String),
        tab_instance_id: expect.any(String),
        task_work_artifact_id: "artifact-1",
      }),
    );
    expect(result.current.serverLeaseStatus).toBe("pending");
    expect(result.current.canEdit).toBe(false);
    expect(result.current.leaseIdentity).toBeNull();

    await act(async () => {
      takeover.resolve(editLeaseResponse({ leaseGeneration: 7 }));
      await flushPromises();
    });

    expect(result.current.serverLeaseStatus).toBe("owned");
    expect(result.current.canEdit).toBe(true);
    expect(result.current.leaseIdentity).toEqual(
      expect.objectContaining({
        lease_generation: 7,
        task_work_artifact_id: "artifact-1",
      }),
    );

    unmount();
  });
});
