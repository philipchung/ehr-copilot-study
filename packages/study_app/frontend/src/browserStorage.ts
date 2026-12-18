type BrowserStorageKind = "local" | "session";

export type BrowserStorage = {
  getString: (key: string) => string | null;
  setString: (key: string, value: string) => boolean;
  remove: (key: string) => void;
  clear: () => void;
  keys: () => string[];
  getJson: <TValue>(key: string) => TValue | null;
  setJson: (key: string, value: unknown) => boolean;
};

function createBrowserStorage(kind: BrowserStorageKind): BrowserStorage {
  const memoryFallback = new Map<string, string>();

  function resolveStorage(): Storage | null {
    if (typeof window === "undefined") {
      return null;
    }
    try {
      return kind === "local" ? window.localStorage : window.sessionStorage;
    } catch {
      return null;
    }
  }

  const getString = (key: string) => {
    const storage = resolveStorage();
    if (storage) {
      try {
        const value = storage.getItem(key);
        if (typeof value === "string") {
          memoryFallback.set(key, value);
          return value;
        }
      } catch {
        return memoryFallback.get(key) ?? null;
      }
    }
    return memoryFallback.get(key) ?? null;
  };

  const setString = (key: string, value: string) => {
    memoryFallback.set(key, value);
    const storage = resolveStorage();
    if (!storage) {
      return false;
    }
    try {
      storage.setItem(key, value);
      return true;
    } catch {
      // Fall back to in-memory storage for the current session.
      return false;
    }
  };

  const remove = (key: string) => {
    memoryFallback.delete(key);
    const storage = resolveStorage();
    if (!storage) {
      return;
    }
    try {
      storage.removeItem(key);
    } catch {
      // Ignore browser storage failures and rely on the in-memory fallback.
    }
  };

  const clear = () => {
    memoryFallback.clear();
    const storage = resolveStorage();
    if (!storage) {
      return;
    }
    try {
      storage.clear();
    } catch {
      // Ignore browser storage failures and rely on the in-memory fallback.
    }
  };

  const keys = () => {
    const keySet = new Set(memoryFallback.keys());
    const storage = resolveStorage();
    if (!storage) {
      return Array.from(keySet);
    }
    try {
      for (let index = 0; index < storage.length; index += 1) {
        const key = storage.key(index);
        if (key) {
          keySet.add(key);
        }
      }
    } catch {
      return Array.from(keySet);
    }
    return Array.from(keySet);
  };

  return {
    getString,
    setString,
    remove,
    clear,
    keys,
    getJson: <TValue>(key: string) => {
      const stored = getString(key);
      if (stored === null) {
        return null;
      }
      try {
        return JSON.parse(stored) as TValue;
      } catch {
        remove(key);
        return null;
      }
    },
    setJson: (key: string, value: unknown) => {
      try {
        return setString(key, JSON.stringify(value));
      } catch {
        // Ignore values that cannot be serialized.
        return false;
      }
    },
  };
}

export const localBrowserStorage = createBrowserStorage("local");
export const sessionBrowserStorage = createBrowserStorage("session");
