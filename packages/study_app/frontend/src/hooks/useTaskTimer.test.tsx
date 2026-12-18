import { act, fireEvent, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { getTaskContext, recordTaskActivity } from "../api/workflows";
import { setAuthenticatedClientUserId } from "../stores/clientIdentity";
import {
  clearTaskTimerEventQueue,
  readQueuedTaskTimerEventsForCommand,
} from "../stores/taskTimerEventQueue";
import {
  TASK_TIMER_HEARTBEAT_INTERVAL_MS,
  TASK_TIMER_IDLE_TIMEOUT_MS,
  TASK_TIMER_MOUNT_POLICIES,
} from "./taskTimerPolicy";
import { useTaskTimer } from "./useTaskTimer";

vi.mock("../api/workflows", () => ({
  getTaskContext: vi.fn(async (taskId: string) => ({
    current_work_artifact: {
      id: "artifact-1",
      status: "active",
    },
    task: {
      id: taskId,
    },
  })),
  recordTaskActivity: vi.fn(
    async () => null as unknown as Awaited<ReturnType<typeof recordTaskActivity>>,
  ),
}));

describe("useTaskTimer", () => {
  const activityWriteResult = (): Awaited<ReturnType<typeof recordTaskActivity>> =>
    null as unknown as Awaited<ReturnType<typeof recordTaskActivity>>;

  const createDeferred = <T,>() => {
    let resolve!: (value: T | PromiseLike<T>) => void;
    let reject!: (reason?: unknown) => void;
    const promise = new Promise<T>((res, rej) => {
      resolve = res;
      reject = rej;
    });
    return { promise, resolve, reject };
  };

  const nonHeartbeatActivityCalls = () =>
    vi
      .mocked(recordTaskActivity)
      .mock.calls.filter((call) => call[1].metadata?.timer_event !== "heartbeat");

  const heartbeatActivityCalls = () =>
    vi
      .mocked(recordTaskActivity)
      .mock.calls.filter((call) => call[1].metadata?.timer_event === "heartbeat");

  const setDocumentHidden = (value: boolean) => {
    Object.defineProperty(document, "hidden", {
      configurable: true,
      value,
    });
  };

  const setNavigatorOnline = (value: boolean) => {
    Object.defineProperty(navigator, "onLine", {
      configurable: true,
      value,
    });
  };

  const flushPromises = async () => {
    for (let index = 0; index < 5; index += 1) {
      await Promise.resolve();
    }
  };

  const defaultLeaseIdentity = {
    client_device_id: "device-test",
    client_session_id: "session-test",
    tab_instance_id: "tab-test",
    task_work_artifact_id: "artifact-1",
  };

  const withArtifact = (options: Parameters<typeof useTaskTimer>[3] = {}) => ({
    leaseIdentity: defaultLeaseIdentity,
    taskWorkArtifactId: "artifact-1",
    ...options,
  });

  beforeEach(async () => {
    vi.useFakeTimers();
    await clearTaskTimerEventQueue();
    vi.mocked(getTaskContext).mockClear();
    vi.mocked(getTaskContext).mockImplementation(async (taskId: string) => ({
      current_work_artifact: {
        id: "artifact-1",
        status: "active",
      },
      task: {
        id: taskId,
      },
    } as Awaited<ReturnType<typeof getTaskContext>>));
    vi.mocked(recordTaskActivity).mockClear();
    window.sessionStorage.clear();
    setAuthenticatedClientUserId("user-test");
    setNavigatorOnline(true);
    setDocumentHidden(false);
  });

  afterEach(() => {
    setNavigatorOnline(true);
    setDocumentHidden(false);
  });

  it("pauses a visible focused task after the idle grace period and resumes on activity", async () => {
    const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(TASK_TIMER_IDLE_TIMEOUT_MS - 1);
    });

    expect(result.current.isRunning).toBe(true);
    expect(nonHeartbeatActivityCalls()).toHaveLength(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(false);
    expect(nonHeartbeatActivityCalls()).toHaveLength(2);
    expect(nonHeartbeatActivityCalls()[1]?.[1].metadata).toEqual({
      reason: "idle_timeout",
    });

    await act(async () => {
      fireEvent.pointerDown(document.body);
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(true);
    expect(nonHeartbeatActivityCalls()).toHaveLength(3);
    expect(nonHeartbeatActivityCalls()[2]?.[1].event_type).toBe("TASK_RESUMED");
    expect(nonHeartbeatActivityCalls()[2]?.[1].metadata).toEqual({
      reason: "user_activity",
    });
    unmount();
  });

  it("resumes a visible idle-paused task when the user clicks a blank page area", async () => {
    const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
      await vi.advanceTimersByTimeAsync(TASK_TIMER_IDLE_TIMEOUT_MS);
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(false);

    await act(async () => {
      fireEvent.mouseDown(document.body);
      fireEvent.mouseUp(document.body);
      fireEvent.click(document.body);
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(true);
    expect(nonHeartbeatActivityCalls().at(-1)?.[1].event_type).toBe("TASK_RESUMED");
    expect(nonHeartbeatActivityCalls().at(-1)?.[1].metadata).toEqual({
      reason: "user_activity",
    });
    unmount();
  });

  it("keeps running when the user scrolls within the page", async () => {
    const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
    });

    const scroller = document.createElement("div");
    document.body.appendChild(scroller);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(TASK_TIMER_IDLE_TIMEOUT_MS - 5_000);
      fireEvent.scroll(scroller);
      await Promise.resolve();
      await vi.advanceTimersByTimeAsync(4_999);
    });

    expect(result.current.isRunning).toBe(true);
    expect(nonHeartbeatActivityCalls()).toHaveLength(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(true);
    expect(nonHeartbeatActivityCalls()).toHaveLength(1);

    scroller.remove();
    unmount();
  });

  it("keeps running when the user scrolls the wheel within the page", async () => {
    const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(TASK_TIMER_IDLE_TIMEOUT_MS - 5_000);
      fireEvent.wheel(document.body);
      await Promise.resolve();
      await vi.advanceTimersByTimeAsync(4_999);
    });

    expect(result.current.isRunning).toBe(true);
    expect(nonHeartbeatActivityCalls()).toHaveLength(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(true);
    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    unmount();
  });

  it("keeps running during composition input activity", async () => {
    const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
    });

    const input = document.createElement("input");
    document.body.appendChild(input);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(TASK_TIMER_IDLE_TIMEOUT_MS - 5_000);
      input.dispatchEvent(new Event("compositionupdate", { bubbles: true }));
      await Promise.resolve();
      await vi.advanceTimersByTimeAsync(4_999);
    });

    expect(result.current.isRunning).toBe(true);
    expect(nonHeartbeatActivityCalls()).toHaveLength(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(true);
    expect(nonHeartbeatActivityCalls()).toHaveLength(1);

    input.remove();
    unmount();
  });

  it("keeps running during passive mouse movement and active pointer movement", async () => {
    const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(TASK_TIMER_IDLE_TIMEOUT_MS - 5_000);
      fireEvent.mouseMove(window);
      await Promise.resolve();
      await vi.advanceTimersByTimeAsync(4_999);
    });

    expect(result.current.isRunning).toBe(true);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(true);
    expect(nonHeartbeatActivityCalls()).toHaveLength(1);

    await act(async () => {
      fireEvent.pointerMove(window, { buttons: 1 });
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(true);
    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    unmount();
  });

  it("pauses after window blur for the grace period and resumes on focus", async () => {
    const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
    });

    await act(async () => {
      window.dispatchEvent(new Event("blur"));
      await Promise.resolve();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    expect(result.current.isRunning).toBe(true);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(TASK_TIMER_IDLE_TIMEOUT_MS + 1);
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(2);
    expect(result.current.isRunning).toBe(false);
    expect(nonHeartbeatActivityCalls()[1]?.[1].metadata).toEqual({
      reason: "window_blur_timeout",
    });

    await act(async () => {
      window.dispatchEvent(new Event("focus"));
      await Promise.resolve();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(3);
    expect(nonHeartbeatActivityCalls()[2]?.[1].event_type).toBe("TASK_RESUMED");
    expect(nonHeartbeatActivityCalls()[2]?.[1].metadata).toEqual({
      reason: "window_focus",
    });
    expect(result.current.isRunning).toBe(true);
    unmount();
  });

  it("cancels the blur grace pause when the window regains focus", async () => {
    const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
    });

    await act(async () => {
      window.dispatchEvent(new Event("blur"));
      await vi.advanceTimersByTimeAsync(TASK_TIMER_IDLE_TIMEOUT_MS - 1);
      window.dispatchEvent(new Event("focus"));
      await Promise.resolve();
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2);
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(true);
    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    unmount();
  });

  it("emits a heartbeat every 10 seconds while running and stops after blur pause", async () => {
    const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(TASK_TIMER_HEARTBEAT_INTERVAL_MS - 1);
    });

    expect(heartbeatActivityCalls()).toHaveLength(0);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });

    expect(heartbeatActivityCalls()).toHaveLength(1);
    expect(heartbeatActivityCalls()[0]?.[1].event_type).toBe("TASK_HEARTBEAT");
    expect(heartbeatActivityCalls()[0]?.[1].metadata).toEqual({
      reason: "timer_heartbeat",
      timer_event: "heartbeat",
    });

    await act(async () => {
      window.dispatchEvent(new Event("blur"));
      await vi.advanceTimersByTimeAsync(TASK_TIMER_HEARTBEAT_INTERVAL_MS);
    });

    expect(heartbeatActivityCalls()).toHaveLength(2);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(TASK_TIMER_IDLE_TIMEOUT_MS + 1);
    });

    const heartbeatCountAfterPause = heartbeatActivityCalls().length;
    expect(result.current.isRunning).toBe(false);
    expect(nonHeartbeatActivityCalls().at(-1)?.[1].metadata).toEqual({
      reason: "window_blur_timeout",
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(TASK_TIMER_HEARTBEAT_INTERVAL_MS * 2);
    });

    expect(heartbeatActivityCalls()).toHaveLength(heartbeatCountAfterPause);
    unmount();
  });

  it("pauses after the document is hidden for the grace period and resumes when visible", async () => {
    const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
    });

    await act(async () => {
      setDocumentHidden(true);
      document.dispatchEvent(new Event("visibilitychange"));
      await Promise.resolve();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    expect(result.current.isRunning).toBe(true);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(TASK_TIMER_IDLE_TIMEOUT_MS);
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(2);
    expect(result.current.isRunning).toBe(false);
    expect(nonHeartbeatActivityCalls()[1]?.[1].metadata).toEqual({
      reason: "document_hidden_timeout",
    });

    await act(async () => {
      setDocumentHidden(false);
      document.dispatchEvent(new Event("visibilitychange"));
      await Promise.resolve();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(3);
    expect(result.current.isRunning).toBe(true);
    expect(nonHeartbeatActivityCalls()[2]?.[1].event_type).toBe("TASK_RESUMED");
    expect(nonHeartbeatActivityCalls()[2]?.[1].metadata).toEqual({
      reason: "document_visible",
    });
    unmount();
  });

  it("cancels the hidden grace pause when the document becomes visible again", async () => {
    const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
    });

    await act(async () => {
      setDocumentHidden(true);
      document.dispatchEvent(new Event("visibilitychange"));
      await Promise.resolve();
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(TASK_TIMER_IDLE_TIMEOUT_MS - 1);
      setDocumentHidden(false);
      document.dispatchEvent(new Event("visibilitychange"));
      await Promise.resolve();
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2);
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(true);
    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    unmount();
  });

  it("resumes after a hidden auto-pause when the user scrolls within the page", async () => {
    const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
    });

    await act(async () => {
      setDocumentHidden(true);
      document.dispatchEvent(new Event("visibilitychange"));
      await Promise.resolve();
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(TASK_TIMER_IDLE_TIMEOUT_MS + 1);
      await Promise.resolve();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(2);
    expect(result.current.isRunning).toBe(false);

    const scroller = document.createElement("div");
    document.body.appendChild(scroller);

    await act(async () => {
      fireEvent.scroll(scroller);
      await Promise.resolve();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(3);
    expect(result.current.isRunning).toBe(true);
    expect(nonHeartbeatActivityCalls()[2]?.[1].event_type).toBe("TASK_RESUMED");
    expect(nonHeartbeatActivityCalls()[2]?.[1].metadata).toEqual({
      reason: "user_activity",
    });

    scroller.remove();
    unmount();
  });

  it("resumes after a hidden auto-pause when the user scrolls the wheel within the page", async () => {
    const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
    });

    await act(async () => {
      setDocumentHidden(true);
      document.dispatchEvent(new Event("visibilitychange"));
      await vi.advanceTimersByTimeAsync(TASK_TIMER_IDLE_TIMEOUT_MS + 1);
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(false);

    await act(async () => {
      fireEvent.wheel(document.body);
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(true);
    expect(nonHeartbeatActivityCalls()).toHaveLength(3);
    expect(nonHeartbeatActivityCalls()[2]?.[1].event_type).toBe("TASK_RESUMED");
    expect(nonHeartbeatActivityCalls()[2]?.[1].metadata).toEqual({
      reason: "user_activity",
    });
    unmount();
  });

  it("keeps a manual pause paused on wheel activity dispatched to window", async () => {
    const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
      await result.current.pause({ reason: "manual_pause" });
    });

    await act(async () => {
      fireEvent.wheel(window);
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(false);
    expect(nonHeartbeatActivityCalls()).toHaveLength(2);
    unmount();
  });

  it("automatically resumes when a control receives focus after a hidden auto-pause", async () => {
    const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
    });

    act(() => {
      setDocumentHidden(true);
      document.dispatchEvent(new Event("visibilitychange"));
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(TASK_TIMER_IDLE_TIMEOUT_MS + 1_000);
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(2);
    const button = document.createElement("button");
    document.body.appendChild(button);

    await act(async () => {
      fireEvent.focusIn(button);
      await Promise.resolve();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(3);
    expect(result.current.isRunning).toBe(true);
    expect(nonHeartbeatActivityCalls()[2]?.[1].event_type).toBe("TASK_RESUMED");

    button.remove();
    unmount();
  });

  it("keeps a manual pause paused when the user interacts again", async () => {
    const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
      await result.current.pause({ reason: "manual_pause" });
    });

    await act(async () => {
      fireEvent.click(document.body);
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(false);
    expect(nonHeartbeatActivityCalls()).toHaveLength(2);
    unmount();
  });

  it.each(["paste", "cut", "drop"] as const)(
    "keeps a manual pause paused on %s activity",
    async (eventName) => {
      const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

      await act(async () => {
        await result.current.start();
        await result.current.pause({ reason: "manual_pause" });
      });

      await act(async () => {
        document.body.dispatchEvent(new Event(eventName, { bubbles: true }));
        await Promise.resolve();
      });

      expect(result.current.isRunning).toBe(false);
      expect(nonHeartbeatActivityCalls()).toHaveLength(2);
      unmount();
      vi.mocked(recordTaskActivity).mockClear();
    },
  );

  it("freezes active time locally when interaction is blocked without emitting a pause", async () => {
    const { result, rerender, unmount } = renderHook(
      ({ interactionEnabled }) =>
        useTaskTimer("task-1", 0, 0, withArtifact({
          interactionEnabled,
          trackingEnabled: true,
          wallClockEnabled: true,
        })),
      {
        initialProps: {
          interactionEnabled: true,
        },
      },
    );

    await act(async () => {
      await result.current.start();
      await vi.advanceTimersByTimeAsync(2_000);
    });

    const frozenActiveSeconds = result.current.systemActiveSeconds;
    vi.mocked(recordTaskActivity).mockClear();

    rerender({ interactionEnabled: false });

    expect(result.current.isRunning).toBe(false);
    expect(result.current.isSuspended).toBe(true);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5_000);
    });

    expect(result.current.systemActiveSeconds).toBe(frozenActiveSeconds);
    expect(vi.mocked(recordTaskActivity)).not.toHaveBeenCalled();
    unmount();
  });

  it("silently resumes after a blocked interaction dismisses a transient blocker", async () => {
    const { result, rerender, unmount } = renderHook(
      ({ interactionEnabled }) =>
        useTaskTimer("task-1", 0, 0, withArtifact({
          interactionEnabled,
          trackingEnabled: true,
          wallClockEnabled: true,
        })),
      {
        initialProps: {
          interactionEnabled: true,
        },
      },
    );

    await act(async () => {
      await result.current.start();
    });

    vi.mocked(recordTaskActivity).mockClear();

    rerender({ interactionEnabled: false });

    await act(async () => {
      fireEvent.click(document.body);
      await Promise.resolve();
    });

    rerender({ interactionEnabled: true });

    await act(async () => {
      await Promise.resolve();
      await vi.advanceTimersByTimeAsync(1_000);
    });

    expect(result.current.isRunning).toBe(true);
    expect(result.current.isSuspended).toBe(false);
    expect(result.current.systemActiveSeconds).toBeGreaterThan(0);
    expect(vi.mocked(recordTaskActivity)).not.toHaveBeenCalled();
    unmount();
  });

  it("waits for the next eligible interaction to resume after a blocker clears with no blocked interaction", async () => {
    const { result, rerender, unmount } = renderHook(
      ({ interactionEnabled }) =>
        useTaskTimer("task-1", 0, 0, withArtifact({
          interactionEnabled,
          trackingEnabled: true,
          wallClockEnabled: true,
        })),
      {
        initialProps: {
          interactionEnabled: true,
        },
      },
    );

    await act(async () => {
      await result.current.start();
    });

    vi.mocked(recordTaskActivity).mockClear();

    rerender({ interactionEnabled: false });
    rerender({ interactionEnabled: true });

    expect(result.current.isRunning).toBe(false);
    expect(result.current.isSuspended).toBe(false);

    await act(async () => {
      fireEvent.click(document.body);
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(true);
    expect(vi.mocked(recordTaskActivity)).not.toHaveBeenCalled();
    unmount();
  });

  it("stopTracking suppresses view_unmounted fallback", async () => {
    const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
    });

    act(() => {
      result.current.stopTracking();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(1);

    vi.mocked(recordTaskActivity).mockClear();

    await act(async () => {
      unmount();
      await Promise.resolve();
    });

    expect(vi.mocked(recordTaskActivity)).not.toHaveBeenCalled();
  });

  it("stops the local timer immediately when stopTracking is called", async () => {
    const { result } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
    });

    act(() => {
      result.current.stopTracking();
    });

    expect(result.current.isRunning).toBe(false);
    expect(result.current.isSuspended).toBe(false);
  });

  it("serializes overlapping activity writes", async () => {
    const { result } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));
    const startDeferred = createDeferred<Awaited<ReturnType<typeof recordTaskActivity>>>();
    const pauseDeferred = createDeferred<Awaited<ReturnType<typeof recordTaskActivity>>>();
    vi.mocked(recordTaskActivity)
      .mockImplementationOnce(() => startDeferred.promise)
      .mockImplementationOnce(() => pauseDeferred.promise);

    await act(async () => {
      void result.current.start();
    });

    act(() => {
      void result.current.pause({ reason: "manual_pause" });
    });

    await act(async () => {
      startDeferred.resolve(activityWriteResult());
      await startDeferred.promise;
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(2);
    expect(nonHeartbeatActivityCalls()[0]?.[1].event_type).toBe("TASK_STARTED");
    expect(nonHeartbeatActivityCalls()[1]?.[1].event_type).toBe("TASK_PAUSED");
    expect(nonHeartbeatActivityCalls()[1]?.[1].metadata).toEqual({
      reason: "manual_pause",
    });

    await act(async () => {
      pauseDeferred.resolve(activityWriteResult());
      await pauseDeferred.promise;
    });
  });

  it("preserves in-flight activity writes when terminal tracking stops before final flush", async () => {
    const { result } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));
    const startDeferred = createDeferred<Awaited<ReturnType<typeof recordTaskActivity>>>();
    vi.mocked(recordTaskActivity).mockImplementationOnce(() => startDeferred.promise);

    await act(async () => {
      void result.current.start();
      await flushPromises();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(1);

    act(() => {
      result.current.stopTracking();
    });

    let flushResolved = false;
    const flushPromise = result.current.flushPendingEvents().then(() => {
      flushResolved = true;
    });
    await flushPromises();

    expect(flushResolved).toBe(false);

    await act(async () => {
      startDeferred.resolve(activityWriteResult());
      await startDeferred.promise;
      await flushPromise;
    });

    expect(flushResolved).toBe(true);
    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
  });

  it("can resume local tracking after a failed terminal submit attempt", async () => {
    const { result } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
    });

    act(() => {
      result.current.suspendTrackingForTerminalSubmit({ finalizesWorkflow: true });
    });

    expect(result.current.isRunning).toBe(false);

    act(() => {
      result.current.resumeTrackingAfterTerminalSubmitFailure();
    });

    expect(result.current.isRunning).toBe(true);
  });

  it("does not auto-resume from user activity while terminal submit is suspended", async () => {
    const { result } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
    });

    act(() => {
      result.current.suspendTrackingForTerminalSubmit({ finalizesWorkflow: true });
    });

    expect(result.current.isRunning).toBe(false);
    vi.mocked(recordTaskActivity).mockClear();

    await act(async () => {
      fireEvent.pointerDown(document.body);
      await flushPromises();
    });

    expect(result.current.isRunning).toBe(false);
    expect(nonHeartbeatActivityCalls()).toHaveLength(0);
  });

  it("queues timer events offline with client metadata and flushes them on focus", async () => {
    setNavigatorOnline(false);
    const { result, unmount } = renderHook(() =>
      useTaskTimer("task-1", 0, 0, withArtifact()),
    );

    await act(async () => {
      await result.current.start();
      await flushPromises();
    });

    expect(vi.mocked(recordTaskActivity)).not.toHaveBeenCalled();

    await act(async () => {
      setNavigatorOnline(true);
      window.dispatchEvent(new Event("focus"));
      await flushPromises();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    const queuedPayload = nonHeartbeatActivityCalls()[0]?.[1];
    expect(queuedPayload.event_type).toBe("TASK_STARTED");
    expect(queuedPayload).toMatchObject({
      task_work_artifact_id: "artifact-1",
      client_sequence: expect.any(Number),
      client_occurred_at: expect.any(String),
      client_id: expect.any(String),
      client_session_id: expect.any(String),
      client_sent_at: expect.any(String),
    });
    unmount();
  });

  it("queues manual pause while offline and applies the local pause immediately", async () => {
    const { result, unmount } = renderHook(() =>
      useTaskTimer("task-1", 0, 0, withArtifact()),
    );

    await act(async () => {
      await result.current.start();
    });

    expect(result.current.isRunning).toBe(true);
    vi.mocked(recordTaskActivity).mockClear();
    setNavigatorOnline(false);

    await act(async () => {
      await result.current.pause({ reason: "manual_pause" });
      await flushPromises();
    });

    expect(result.current.isRunning).toBe(false);
    expect(vi.mocked(recordTaskActivity)).not.toHaveBeenCalled();

    await expect(
      readQueuedTaskTimerEventsForCommand({
        taskId: "task-1",
        taskWorkArtifactId: "artifact-1",
      }),
    ).rejects.toThrow("Timer event queue read failed");

    await act(async () => {
      setNavigatorOnline(true);
      window.dispatchEvent(new Event("focus"));
      await flushPromises();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    expect(nonHeartbeatActivityCalls()[0]?.[1].event_type).toBe("TASK_PAUSED");
    unmount();
  });

  it("queues manual resume while offline and applies the local resume immediately", async () => {
    const { result, unmount } = renderHook(() =>
      useTaskTimer("task-1", 0, 0, withArtifact()),
    );

    await act(async () => {
      await result.current.start();
      await result.current.pause({ reason: "manual_pause" });
    });

    expect(result.current.isRunning).toBe(false);
    vi.mocked(recordTaskActivity).mockClear();
    setNavigatorOnline(false);

    await act(async () => {
      await result.current.resume({ reason: "manual_resume" });
      await flushPromises();
    });

    expect(result.current.isRunning).toBe(true);
    expect(vi.mocked(recordTaskActivity)).not.toHaveBeenCalled();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_000);
    });

    expect(result.current.systemActiveSeconds).toBeGreaterThan(0);

    await expect(
      readQueuedTaskTimerEventsForCommand({
        taskId: "task-1",
        taskWorkArtifactId: "artifact-1",
      }),
    ).rejects.toThrow("Timer event queue read failed");

    await act(async () => {
      setNavigatorOnline(true);
      window.dispatchEvent(new Event("focus"));
      await flushPromises();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    expect(nonHeartbeatActivityCalls()[0]?.[1].event_type).toBe("TASK_RESUMED");
    unmount();
  });

  it("fails closed without queueing or sending active timer events when the work artifact is missing", async () => {
    setNavigatorOnline(false);
    const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0));

    await act(async () => {
      await result.current.start();
      await result.current.markQuestionnaireStarted();
      await vi.advanceTimersByTimeAsync(TASK_TIMER_HEARTBEAT_INTERVAL_MS);
      await flushPromises();
    });

    expect(result.current.isRunning).toBe(false);
    expect(vi.mocked(recordTaskActivity)).not.toHaveBeenCalled();

    await act(async () => {
      unmount();
      setNavigatorOnline(true);
      renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));
      await flushPromises();
    });

    expect(vi.mocked(recordTaskActivity)).not.toHaveBeenCalled();
  });

  it("flushes queued timer events when a timer hook becomes ready again", async () => {
    setNavigatorOnline(false);
    const offlineHook = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await offlineHook.result.current.start();
      offlineHook.result.current.stopTracking();
      await flushPromises();
    });
    offlineHook.unmount();

    expect(vi.mocked(recordTaskActivity)).not.toHaveBeenCalled();

    await act(async () => {
      setNavigatorOnline(true);
      renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));
      await flushPromises();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    expect(nonHeartbeatActivityCalls()[0]?.[1].event_type).toBe("TASK_STARTED");
  });

  it("hard-stops tracking when trackingEnabled becomes false", async () => {
    const { result, rerender, unmount } = renderHook(
      ({ trackingEnabled }) =>
        useTaskTimer("task-1", 0, 0, withArtifact({
          interactionEnabled: trackingEnabled,
          trackingEnabled,
          wallClockEnabled: trackingEnabled,
        })),
      {
        initialProps: {
          trackingEnabled: true,
        },
      },
    );

    await act(async () => {
      await result.current.start();
      await vi.advanceTimersByTimeAsync(2_000);
    });

    const frozenRawSeconds = result.current.rawElapsedSeconds;
    const frozenActiveSeconds = result.current.systemActiveSeconds;
    vi.mocked(recordTaskActivity).mockClear();

    rerender({ trackingEnabled: false });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5_000);
    });

    expect(result.current.isRunning).toBe(false);
    expect(result.current.isSuspended).toBe(false);
    expect(result.current.rawElapsedSeconds).toBe(frozenRawSeconds);
    expect(result.current.systemActiveSeconds).toBe(frozenActiveSeconds);
    expect(vi.mocked(recordTaskActivity)).not.toHaveBeenCalled();
    unmount();
  });

  it("does not reopen after stopTracking until the task id changes", async () => {
    const { result, rerender } = renderHook(
      ({ taskId }) => useTaskTimer(taskId, 0, 0, withArtifact()),
      {
        initialProps: {
          taskId: "task-1",
        },
      },
    );

    await act(async () => {
      await result.current.start();
    });
    act(() => {
      result.current.stopTracking();
    });

    vi.mocked(recordTaskActivity).mockClear();

    await act(async () => {
      await result.current.start();
      await result.current.resume();
      result.current.touch();
      await result.current.markQuestionnaireStarted();
    });

    expect(result.current.isRunning).toBe(false);
    expect(vi.mocked(recordTaskActivity)).not.toHaveBeenCalled();

    rerender({ taskId: "task-2" });

    await act(async () => {
      await result.current.start();
    });

    expect(result.current.isRunning).toBe(true);
    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    expect(nonHeartbeatActivityCalls()[0]?.[1].event_type).toBe("TASK_STARTED");
  });

  it("ignores stale completions after the task id changes", async () => {
    const deferred = createDeferred<Awaited<ReturnType<typeof recordTaskActivity>>>();
    vi.mocked(recordTaskActivity).mockImplementationOnce(() => deferred.promise);
    const { result, rerender } = renderHook(
      ({ taskId }) => useTaskTimer(taskId, 0, 0, withArtifact()),
      {
        initialProps: {
          taskId: "task-1",
        },
      },
    );

    await act(async () => {
      void result.current.start();
    });

    rerender({ taskId: "task-2" });

    await act(async () => {
      deferred.resolve(activityWriteResult());
      await deferred.promise;
      await result.current.start();
    });

    expect(nonHeartbeatActivityCalls().at(-1)?.[0]).toBe("task-2");
  });

  it("records a pause when the active timer view unmounts", async () => {
    const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
    });

    await act(async () => {
      unmount();
      await Promise.resolve();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(2);
    expect(nonHeartbeatActivityCalls()[1]?.[1].metadata).toEqual({
      reason: "view_unmounted",
    });
  });

  it("does not record a view_unmounted pause for lease identity rerenders", async () => {
    const { result, rerender, unmount } = renderHook(
      ({ leaseGeneration }) =>
        useTaskTimer("task-1", 0, 0, withArtifact({
          leaseIdentity: {
            ...defaultLeaseIdentity,
            lease_generation: leaseGeneration,
          },
        })),
      {
        initialProps: {
          leaseGeneration: 1,
        },
      },
    );

    await act(async () => {
      await result.current.start();
    });

    vi.mocked(recordTaskActivity).mockClear();

    rerender({ leaseGeneration: 2 });

    await act(async () => {
      await flushPromises();
    });

    expect(vi.mocked(recordTaskActivity)).not.toHaveBeenCalled();
    await act(async () => {
      unmount();
      await Promise.resolve();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    expect(nonHeartbeatActivityCalls()[0]?.[1].metadata).toEqual({
      reason: "view_unmounted",
    });
  });

  it("records a pause when the page is hidden for navigation or bfcache", async () => {
    const { result, unmount } = renderHook(() => useTaskTimer("task-1", 0, 0, withArtifact()));

    await act(async () => {
      await result.current.start();
    });

    await act(async () => {
      window.dispatchEvent(new PageTransitionEvent("pagehide"));
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(false);
    expect(nonHeartbeatActivityCalls()).toHaveLength(2);
    expect(nonHeartbeatActivityCalls()[1]?.[1].metadata).toEqual({
      reason: "pagehide",
    });
    unmount();
  });

  it("rebases total time once when openedAt arrives after mount", async () => {
    vi.setSystemTime(new Date("2030-03-15T08:00:10Z"));

    const { result, rerender } = renderHook(
      ({ openedAt }) =>
        useTaskTimer("task-1", 5, 0, withArtifact({
          openedAt,
        })),
      {
        initialProps: {
          openedAt: null as string | null,
        },
      },
    );

    expect(result.current.rawElapsedSeconds).toBe(5);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_000);
    });

    expect(result.current.rawElapsedSeconds).toBe(7);

    rerender({ openedAt: "2030-03-15T08:00:00Z" });
    expect(result.current.rawElapsedSeconds).toBe(12);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
    });

    expect(result.current.rawElapsedSeconds).toBe(13);

    rerender({ openedAt: "2030-03-15T08:00:00Z" });
    expect(result.current.rawElapsedSeconds).toBe(13);
  });

  it("uses a local wall-clock anchor when server openedAt is ahead of the browser clock", async () => {
    vi.setSystemTime(new Date("2026-05-12T17:00:00Z"));

    const { result, unmount } = renderHook(() =>
      useTaskTimer("task-future-opened", 0, 0, withArtifact({
        openedAt: "2026-05-17T17:00:00Z",
        startedAt: "2026-05-17T17:00:00Z",
      })),
    );

    expect(result.current.rawElapsedSeconds).toBe(0);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_000);
    });

    expect(result.current.rawElapsedSeconds).toBe(2);
    unmount();
  });

  it("prefers the real elapsed timer anchor over future study-clock openedAt", async () => {
    vi.setSystemTime(new Date("2026-05-12T17:00:00Z"));

    const { result, unmount } = renderHook(() =>
      useTaskTimer("task-real-anchor", 0, 0, withArtifact({
        elapsedTimerAnchorAt: "2026-05-12T16:59:50Z",
        openedAt: "2026-05-17T17:00:00Z",
        startedAt: "2026-05-17T17:00:00Z",
      })),
    );

    expect(result.current.rawElapsedSeconds).toBe(0);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
    });

    expect(result.current.rawElapsedSeconds).toBe(11);
    unmount();
  });

  it("keeps total time at least as large as active time under simulated study-clock anchors", async () => {
    vi.setSystemTime(new Date("2026-05-12T17:00:00Z"));

    const { result, unmount } = renderHook(() =>
      useTaskTimer("task-future-active", 0, 75, withArtifact({
        openedAt: "2026-05-17T17:00:00Z",
        startedAt: "2026-05-17T17:00:00Z",
      })),
    );

    expect(result.current.rawElapsedSeconds).toBe(75);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
    });

    expect(result.current.rawElapsedSeconds).toBeGreaterThanOrEqual(
      result.current.systemActiveSeconds,
    );
    unmount();
  });

  it("does not emit questionnaire-start activity when server state already recorded it", async () => {
    const { result } = renderHook(() =>
      useTaskTimer("task-1", 0, 0, withArtifact({
        questionnaireStartedAt: "2026-04-01T08:00:00Z",
      })),
    );

    await act(async () => {
      await result.current.markQuestionnaireStarted();
    });

    expect(vi.mocked(recordTaskActivity)).not.toHaveBeenCalled();
  });

  it("adds timing step metadata to active timer events", async () => {
    const { result } = renderHook(() =>
      useTaskTimer("task-1", 0, 0, withArtifact({
        timingStepKey: "manual_chart_review",
      })),
    );

    await act(async () => {
      await result.current.start();
      await result.current.markCurrentTimingStep();
    });

    expect(nonHeartbeatActivityCalls()[0]?.[1]).toMatchObject({
      event_type: "TASK_STARTED",
      metadata: {
        timing_step_key: "manual_chart_review",
      },
    });
    expect(nonHeartbeatActivityCalls()[1]?.[1]).toMatchObject({
      event_type: "TASK_HEARTBEAT",
      metadata: {
        reason: "timing_step_checkpoint",
        timer_event: "step_checkpoint",
        timing_step_key: "manual_chart_review",
      },
    });
  });

  it("emits a timing step boundary when the active timing step changes", async () => {
    const { result, rerender } = renderHook(
      ({ timingStepKey }) =>
        useTaskTimer("task-1", 0, 0, withArtifact({
          timingStepKey,
        })),
      {
        initialProps: {
          timingStepKey: "manual_chart_review",
        },
      },
    );

    await act(async () => {
      await result.current.start();
    });
    vi.mocked(recordTaskActivity).mockClear();

    await act(async () => {
      rerender({ timingStepKey: "chat_ehr_chart_review" });
      await flushPromises();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    expect(nonHeartbeatActivityCalls()[0]?.[1]).toMatchObject({
      event_type: "TASK_HEARTBEAT",
      metadata: {
        next_timing_step_key: "chat_ehr_chart_review",
        reason: "timing_step_boundary",
        timer_event: "step_boundary",
        timing_step_key: "manual_chart_review",
      },
    });
  });

  it("emits TASK_RESUMED instead of TASK_STARTED when startedAt is already present", async () => {
    const { result } = renderHook(() =>
      useTaskTimer("task-1", 0, 0, withArtifact({
        startedAt: "2026-04-01T07:00:00Z",
      })),
    );

    await act(async () => {
      await result.current.start();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    expect(nonHeartbeatActivityCalls()[0]?.[1].event_type).toBe("TASK_RESUMED");
  });

  it("emits TASK_STARTED when strict timing evidence is missing client-authored start evidence", async () => {
    const { result } = renderHook(() =>
      useTaskTimer("task-1", 0, 12, withArtifact({
        startedAt: "2026-04-01T07:00:00Z",
        timingEvidence: {
          contract: "requires_task_plan_interval",
          has_client_authored_task_started: false,
          status: "missing",
        },
      })),
    );

    await act(async () => {
      await result.current.start();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    expect(nonHeartbeatActivityCalls()[0]?.[1].event_type).toBe("TASK_STARTED");
  });

  it("emits TASK_RESUMED when backend timing evidence has a client-authored task start", async () => {
    const { result } = renderHook(() =>
      useTaskTimer("task-1", 0, 12, withArtifact({
        startedAt: "2026-04-01T07:00:00Z",
        timingEvidence: {
          contract: "requires_task_plan_interval",
          has_client_authored_task_started: true,
          status: "complete",
        },
      })),
    );

    await act(async () => {
      await result.current.start();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    expect(nonHeartbeatActivityCalls()[0]?.[1].event_type).toBe("TASK_RESUMED");
  });

  it("emits TASK_RESUMED for explicit legacy server-start timing evidence", async () => {
    const { result } = renderHook(() =>
      useTaskTimer("task-1", 0, 12, withArtifact({
        startedAt: "2026-04-01T07:00:00Z",
        timingEvidence: {
          contract: "legacy_exported_server_start_v1",
          has_client_authored_task_started: false,
          status: "satisfied",
        },
      })),
    );

    await act(async () => {
      await result.current.start();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    expect(nonHeartbeatActivityCalls()[0]?.[1].event_type).toBe("TASK_RESUMED");
  });

  it("emits TASK_RESUMED for accepted legacy server-start timing evidence", async () => {
    const { result } = renderHook(() =>
      useTaskTimer("task-1", 0, 12, withArtifact({
        startedAt: "2026-04-01T07:00:00Z",
        timingEvidence: {
          contract: "legacy_server_start_accepted_v1",
          has_client_authored_task_started: false,
          status: "satisfied",
        },
      })),
    );

    await act(async () => {
      await result.current.start();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    expect(nonHeartbeatActivityCalls()[0]?.[1].event_type).toBe("TASK_RESUMED");
  });

  it("emits TASK_RESUMED for strict missing evidence after this browser already started the artifact", async () => {
    const timingEvidence = {
      contract: "requires_task_plan_interval",
      has_client_authored_task_started: false,
      status: "missing",
    };
    const firstMount = renderHook(() =>
      useTaskTimer("task-1", 0, 0, withArtifact({
        timingEvidence,
      })),
    );

    await act(async () => {
      await firstMount.result.current.start();
    });

    expect(nonHeartbeatActivityCalls()[0]?.[1].event_type).toBe("TASK_STARTED");
    act(() => {
      firstMount.result.current.stopTracking();
    });
    firstMount.unmount();
    vi.mocked(recordTaskActivity).mockClear();

    const secondMount = renderHook(() =>
      useTaskTimer("task-1", 0, 20, withArtifact({
        startedAt: "2026-04-01T07:00:00Z",
        timingEvidence,
      })),
    );

    await act(async () => {
      await secondMount.result.current.start();
    });

    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    expect(nonHeartbeatActivityCalls()[0]?.[1].event_type).toBe("TASK_RESUMED");
    secondMount.unmount();
  });

  it("can start a fresh timer on mount with the fresh-task mount policy", async () => {
    const { result } = renderHook(() =>
      useTaskTimer("task-1", 0, 0, withArtifact({
        mountPolicy: TASK_TIMER_MOUNT_POLICIES.START_FRESH_TASK,
      })),
    );

    await act(async () => {
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(true);
    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    expect(nonHeartbeatActivityCalls()[0]?.[1].event_type).toBe("TASK_STARTED");
  });

  it("adopts a server-running timer on mount without writing a duplicate resume event", async () => {
    const { result } = renderHook(() =>
      useTaskTimer("task-server-resume", 0, 0, withArtifact({
        mountPolicy: TASK_TIMER_MOUNT_POLICIES.RESUME_SERVER_STARTED_TASK,
        startedAt: "2026-04-01T07:00:00Z",
        timerState: "running",
      })),
    );

    await act(async () => {
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(true);
    expect(vi.mocked(recordTaskActivity)).not.toHaveBeenCalled();
  });

  it("does not auto-resume from durable startedAt when the server marks the timer paused", async () => {
    const { result } = renderHook(() =>
      useTaskTimer("task-old-started", 0, 0, withArtifact({
        mountPolicy: TASK_TIMER_MOUNT_POLICIES.RESUME_SERVER_STARTED_TASK,
        startedAt: "2026-04-01T07:00:00Z",
        timerState: "paused",
      })),
    );

    await act(async () => {
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(false);
    expect(vi.mocked(recordTaskActivity)).not.toHaveBeenCalled();
  });

  it("does not auto-resume a server-started timer while timer interaction is blocked", async () => {
    const { result } = renderHook(() =>
      useTaskTimer("task-blocked-server-resume", 0, 0, withArtifact({
        interactionEnabled: false,
        mountPolicy: TASK_TIMER_MOUNT_POLICIES.RESUME_SERVER_STARTED_TASK,
        startedAt: "2026-04-01T07:00:00Z",
        timerState: "running",
        trackingEnabled: true,
      })),
    );

    await act(async () => {
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(false);
    expect(vi.mocked(recordTaskActivity)).not.toHaveBeenCalled();
  });

  it("does not auto-resume an old started task after the server reports it paused", async () => {
    const remount = renderHook(() =>
      useTaskTimer("task-paused-remount", 0, 0, withArtifact({
        mountPolicy: TASK_TIMER_MOUNT_POLICIES.RESUME_SERVER_STARTED_TASK,
        startedAt: "2026-04-01T07:00:00Z",
        timerState: "paused",
      })),
    );

    await act(async () => {
      await Promise.resolve();
    });

    expect(remount.result.current.isRunning).toBe(false);
    expect(vi.mocked(recordTaskActivity)).not.toHaveBeenCalled();
  });

  it("resumes a paused started task when the user clicks blank page space", async () => {
    const { result, unmount } = renderHook(() =>
      useTaskTimer("task-paused-click", 0, 20, withArtifact({
        startedAt: "2026-04-01T07:00:00Z",
        timerState: "paused",
      })),
    );

    await act(async () => {
      await Promise.resolve();
    });

    expect(result.current.isRunning).toBe(false);
    vi.mocked(recordTaskActivity).mockClear();

    await act(async () => {
      fireEvent.pointerDown(document.body);
      await flushPromises();
    });

    expect(result.current.isRunning).toBe(true);
    expect(nonHeartbeatActivityCalls()).toHaveLength(1);
    expect(nonHeartbeatActivityCalls()[0]?.[1].event_type).toBe("TASK_RESUMED");
    expect(nonHeartbeatActivityCalls()[0]?.[1].metadata).toEqual({
      reason: "user_activity",
    });
    unmount();
  });

  it("preserves started state across remounts even when elapsed counters remain zero", async () => {
    const { result, rerender } = renderHook(
      ({ startedAt, taskId }) =>
        useTaskTimer(taskId, 0, 0, withArtifact({
          startedAt,
        })),
      {
        initialProps: {
          taskId: "task-1",
          startedAt: null as string | null,
        },
      },
    );

    await act(async () => {
      await result.current.start();
    });

    vi.mocked(recordTaskActivity).mockClear();

    rerender({
      taskId: "task-2",
      startedAt: "2026-04-01T07:00:00Z",
    });

    await act(async () => {
      await result.current.start();
    });

    const emittedEvents = vi
      .mocked(recordTaskActivity)
      .mock.calls.map((call) => call[1].event_type);
    expect(emittedEvents).toContain("TASK_RESUMED");
    expect(emittedEvents).not.toContain("TASK_STARTED");
  });

  it("returns a stable timer object when inputs and timer state are unchanged", async () => {
    const { result, rerender, unmount } = renderHook(
      ({ taskId, interactive }) =>
        useTaskTimer(taskId, 0, 0, withArtifact({
          interactionEnabled: interactive,
          trackingEnabled: interactive,
          wallClockEnabled: interactive,
        })),
      {
        initialProps: {
          interactive: true,
          taskId: "task-1",
        },
      },
    );

    const initialTimer = result.current;
    rerender({ interactive: true, taskId: "task-1" });
    expect(result.current).toBe(initialTimer);

    await act(async () => {
      await result.current.start();
    });

    const runningTimer = result.current;
    rerender({ interactive: true, taskId: "task-1" });
    expect(result.current).toBe(runningTimer);
    unmount();
  });
});
