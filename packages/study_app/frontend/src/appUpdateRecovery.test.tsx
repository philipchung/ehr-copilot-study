import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import {
  isChunkLoadError,
  loadRouteComponentWithChunkRecovery,
  recoverChunkLoadError,
} from "./appUpdateRecovery";
import { type BrowserStorage } from "./browserStorage";

function healthFetch(codeRevision: string) {
  return vi.fn(async () => ({
    ok: true,
    json: async () => ({
      runtime: {
        code_revision: codeRevision,
      },
    }),
  })) as unknown as typeof fetch;
}

function failedHealthFetch() {
  return vi.fn(async () => ({
    ok: false,
    json: async () => ({}),
  })) as unknown as typeof fetch;
}

type TestRecoveryStorage = Pick<BrowserStorage, "getString" | "setString"> & {
  clear: ReturnType<typeof vi.fn>;
};

function memoryStorage(): TestRecoveryStorage {
  const values = new Map<string, string>();
  return {
    clear: vi.fn(() => values.clear()),
    getString: vi.fn((key: string) => values.get(key) ?? null),
    setString: vi.fn((key: string, value: string) => {
      values.set(key, value);
      return true;
    }),
  };
}

function chunkLoadError() {
  return new TypeError(
    "error loading dynamically imported module: https://study.example.org/assets/TaskDetailPage-old.js",
  );
}

function recoveryLocation(reload = vi.fn()) {
  return {
    pathname: "/tasks/TASK-1",
    reload,
    search: "?view=plan",
  };
}

describe("appUpdateRecovery", () => {
  it("identifies dynamic import chunk load errors", () => {
    expect(isChunkLoadError(chunkLoadError())).toBe(true);
    expect(isChunkLoadError(new Error("Loading chunk 12 failed."))).toBe(true);
    expect(isChunkLoadError(new Error("Rendered more hooks than expected."))).toBe(false);
  });

  it("reloads once when a stale chunk error sees a newer deployed revision", async () => {
    const reload = vi.fn();
    const storage = memoryStorage();

    const result = await recoverChunkLoadError(chunkLoadError(), {
      buildRevision: "old-revision",
      fetch: healthFetch("new-revision"),
      location: recoveryLocation(reload),
      sessionStorage: storage,
    });

    expect(result).toEqual({
      handled: true,
      reloadAttempted: true,
      reason: "revision_changed",
    });
    expect(reload).toHaveBeenCalledTimes(1);
    expect(storage.setString).toHaveBeenCalledWith(
      "study-app:chunk-load-reload:v1:old-revision:/tasks/TASK-1?view=plan",
      "attempted",
    );
    expect(storage.clear).not.toHaveBeenCalled();
  });

  it("does not loop when the same stale chunk already attempted a reload", async () => {
    const reload = vi.fn();
    const storage = memoryStorage();
    storage.setString(
      "study-app:chunk-load-reload:v1:old-revision:/tasks/TASK-1?view=plan",
      "attempted",
    );

    const result = await recoverChunkLoadError(chunkLoadError(), {
      buildRevision: "old-revision",
      fetch: healthFetch("new-revision"),
      location: recoveryLocation(reload),
      sessionStorage: storage,
    });

    expect(result).toEqual({
      handled: true,
      reloadAttempted: false,
      reason: "reload_already_attempted",
    });
    expect(reload).not.toHaveBeenCalled();
    expect(storage.clear).not.toHaveBeenCalled();
  });

  it("shows a recovery component after repeated chunk recovery failure", async () => {
    const storage = memoryStorage();
    storage.setString(
      "study-app:chunk-load-reload:v1:old-revision:/tasks/TASK-1?view=plan",
      "attempted",
    );

    const loaded = await loadRouteComponentWithChunkRecovery(
      async () => {
        throw chunkLoadError();
      },
      {
        buildRevision: "old-revision",
        fetch: healthFetch("new-revision"),
        location: recoveryLocation(),
        sessionStorage: storage,
      },
    );

    const LoadedComponent = loaded.default;
    render(<LoadedComponent />);

    expect(screen.getByRole("alert")).toHaveTextContent("App update required");
    expect(screen.getByRole("button", { name: "Refresh page" })).toBeInTheDocument();
  });

  it("falls back without reload when the health revision cannot be confirmed", async () => {
    const reload = vi.fn();

    const result = await recoverChunkLoadError(chunkLoadError(), {
      buildRevision: "old-revision",
      fetch: failedHealthFetch(),
      location: recoveryLocation(reload),
      sessionStorage: memoryStorage(),
    });

    expect(result).toEqual({
      handled: true,
      reloadAttempted: false,
      reason: "health_check_failed",
    });
    expect(reload).not.toHaveBeenCalled();
  });

  it("falls back without reload when a one-shot reload guard cannot be stored", async () => {
    const reload = vi.fn();
    const storage = memoryStorage();
    vi.mocked(storage.setString).mockImplementation(() => {
      throw new Error("sessionStorage unavailable");
    });

    const result = await recoverChunkLoadError(chunkLoadError(), {
      buildRevision: "old-revision",
      fetch: healthFetch("new-revision"),
      location: recoveryLocation(reload),
      sessionStorage: storage,
    });

    expect(result).toEqual({
      handled: true,
      reloadAttempted: false,
      reason: "reload_unavailable",
    });
    expect(reload).not.toHaveBeenCalled();
  });

  it("preserves ordinary route errors for the existing error boundary", async () => {
    await expect(
      loadRouteComponentWithChunkRecovery(
        async () => {
          throw new Error("Rendered more hooks than expected.");
        },
        {
          buildRevision: "old-revision",
          fetch: healthFetch("new-revision"),
          location: recoveryLocation(),
          sessionStorage: memoryStorage(),
        },
      ),
    ).rejects.toThrow("Rendered more hooks than expected.");
  });
});
