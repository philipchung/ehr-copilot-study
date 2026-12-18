import { afterEach, describe, expect, it, vi } from "vitest";

import { localBrowserStorage, sessionBrowserStorage } from "./browserStorage";

const originalLocalStorageDescriptor = Object.getOwnPropertyDescriptor(window, "localStorage");
const originalSessionStorageDescriptor = Object.getOwnPropertyDescriptor(window, "sessionStorage");

function restoreStorageDescriptors() {
  if (originalLocalStorageDescriptor) {
    Object.defineProperty(window, "localStorage", originalLocalStorageDescriptor);
  }
  if (originalSessionStorageDescriptor) {
    Object.defineProperty(window, "sessionStorage", originalSessionStorageDescriptor);
  }
}

afterEach(() => {
  restoreStorageDescriptors();
  vi.restoreAllMocks();
});

describe("browserStorage", () => {
  it("falls back to in-memory local storage when browser storage access throws", () => {
    Object.defineProperty(window, "localStorage", {
      configurable: true,
      get() {
        throw new DOMException("Blocked", "SecurityError");
      },
    });

    expect(() => {
      localBrowserStorage.setString("browser-storage:test:local", "value");
    }).not.toThrow();

    expect(
      localBrowserStorage.getString("browser-storage:test:local"),
    ).toBe("value");

    expect(() => {
      localBrowserStorage.remove("browser-storage:test:local");
    }).not.toThrow();
    expect(
      localBrowserStorage.getString("browser-storage:test:local"),
    ).toBeNull();
  });

  it("clears the in-memory fallback even when browser storage access throws", () => {
    Object.defineProperty(window, "sessionStorage", {
      configurable: true,
      get() {
        throw new DOMException("Blocked", "SecurityError");
      },
    });

    sessionBrowserStorage.setString("browser-storage:test:session", "value");
    expect(
      sessionBrowserStorage.getString("browser-storage:test:session"),
    ).toBe("value");

    expect(() => {
      sessionBrowserStorage.clear();
    }).not.toThrow();
    expect(
      sessionBrowserStorage.getString("browser-storage:test:session"),
    ).toBeNull();
  });

  it("lists keys from the in-memory fallback when browser storage access throws", () => {
    Object.defineProperty(window, "sessionStorage", {
      configurable: true,
      get() {
        throw new DOMException("Blocked", "SecurityError");
      },
    });

    sessionBrowserStorage.setString("browser-storage:test:key-a", "value-a");
    sessionBrowserStorage.setString("browser-storage:test:key-b", "value-b");

    expect(sessionBrowserStorage.keys().sort()).toEqual([
      "browser-storage:test:key-a",
      "browser-storage:test:key-b",
    ]);
  });

  it("drops malformed JSON values instead of throwing", () => {
    const removeItem = vi.fn();

    Object.defineProperty(window, "sessionStorage", {
      configurable: true,
      value: {
        getItem: vi.fn(() => "{invalid"),
        setItem: vi.fn(),
        removeItem,
      } satisfies Pick<Storage, "getItem" | "setItem" | "removeItem">,
    });

    expect(
      sessionBrowserStorage.getJson("browser-storage:test:session"),
    ).toBeNull();
    expect(removeItem).toHaveBeenCalledWith("browser-storage:test:session");
  });
});
