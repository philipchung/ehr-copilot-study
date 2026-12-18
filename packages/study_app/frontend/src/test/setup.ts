import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react/pure";
import { afterEach, vi } from "vitest";

import { localBrowserStorage, sessionBrowserStorage } from "../browserStorage";
import { cleanupTestQueryClients } from "./queryClient";

const processEnv = (
  globalThis as typeof globalThis & {
    process?: { env: Record<string, string | undefined> };
  }
).process?.env;

if (processEnv) {
  processEnv.RTL_SKIP_AUTO_CLEANUP = "true";
}

function createMemoryStorage(): Storage {
  const values = new Map<string, string>();

  return {
    get length() {
      return values.size;
    },
    clear() {
      values.clear();
    },
    getItem(key) {
      return values.get(key) ?? null;
    },
    key(index) {
      return Array.from(values.keys())[index] ?? null;
    },
    removeItem(key) {
      values.delete(key);
    },
    setItem(key, value) {
      values.set(key, value);
    },
  };
}

const localStorageMock = createMemoryStorage();
const sessionStorageMock = createMemoryStorage();

function installStorageMocks() {
  Object.defineProperty(window, "localStorage", {
    configurable: true,
    value: localStorageMock,
  });
  Object.defineProperty(window, "sessionStorage", {
    configurable: true,
    value: sessionStorageMock,
  });
}

installStorageMocks();

afterEach(async () => {
  cleanup();
  document.body.innerHTML = "";
  await cleanupTestQueryClients();
  installStorageMocks();
  localBrowserStorage.clear();
  sessionBrowserStorage.clear();

  if (vi.isFakeTimers()) {
    vi.clearAllTimers();
    vi.useRealTimers();
  }
});
