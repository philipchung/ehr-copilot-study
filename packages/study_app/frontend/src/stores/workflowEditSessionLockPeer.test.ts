import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const TAB_INSTANCE_STORAGE_KEY = "study-app:workflow-edit-tab-instance-id:v1";

type BroadcastListener = (event: { data: unknown }) => void;

class FakeBroadcastChannel {
  static instances: FakeBroadcastChannel[] = [];

  listeners = new Set<BroadcastListener>();
  messages: unknown[] = [];

  constructor(public name: string) {
    FakeBroadcastChannel.instances.push(this);
  }

  addEventListener(_type: "message", listener: BroadcastListener) {
    this.listeners.add(listener);
  }

  removeEventListener(_type: "message", listener: BroadcastListener) {
    this.listeners.delete(listener);
  }

  postMessage(message: unknown) {
    this.messages.push(message);
  }

  dispatch(message: unknown) {
    this.listeners.forEach((listener) => listener({ data: message }));
  }
}

const originalBroadcastChannel = globalThis.BroadcastChannel;

describe("workflow edit tab live-peer handshake", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.resetModules();
    window.localStorage.clear();
    window.sessionStorage.clear();
    FakeBroadcastChannel.instances = [];
    Object.defineProperty(globalThis, "BroadcastChannel", {
      configurable: true,
      value: FakeBroadcastChannel,
      writable: true,
    });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.resetModules();
    Object.defineProperty(globalThis, "BroadcastChannel", {
      configurable: true,
      value: originalBroadcastChannel,
      writable: true,
    });
  });

  it("keeps a reload's tab instance id when no live peer responds", async () => {
    window.sessionStorage.setItem(TAB_INSTANCE_STORAGE_KEY, "tab-reload");
    const lock = await import("./workflowEditSessionLock");

    lock.beginWorkflowEditTabInstanceHandshake();
    await vi.advanceTimersByTimeAsync(100);

    expect(lock.getWorkflowEditTabInstanceId()).toBe("tab-reload");
    expect(FakeBroadcastChannel.instances[0]?.messages).toContainEqual(
      expect.objectContaining({
        tabInstanceId: "tab-reload",
        type: "workflow-edit-tab-instance-probe",
      }),
    );
  });

  it("rotates a duplicated sessionStorage tab instance id when a live peer responds", async () => {
    window.sessionStorage.setItem(TAB_INSTANCE_STORAGE_KEY, "tab-duplicated");
    const lock = await import("./workflowEditSessionLock");
    const initialTabInstanceId = lock.getWorkflowEditTabInstanceId();

    lock.beginWorkflowEditTabInstanceHandshake();
    FakeBroadcastChannel.instances[0]?.dispatch({
      tabInstanceId: initialTabInstanceId,
      tabRuntimeId: "runtime-existing-peer",
      targetTabRuntimeId: lock.getWorkflowEditTabRuntimeId(),
      type: "workflow-edit-tab-instance-peer",
    });

    expect(lock.getWorkflowEditTabInstanceId()).toMatch(/^tab-/);
    expect(lock.getWorkflowEditTabInstanceId()).not.toBe(initialTabInstanceId);
  });
});
