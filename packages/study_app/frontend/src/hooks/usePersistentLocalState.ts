import { useEffect, useState } from "react";

import { localBrowserStorage } from "../browserStorage";

export function usePersistentLocalState<TValue>(
  storageKey: string,
  initializer: () => TValue,
) {
  const [value, setValue] = useState<TValue>(() => {
    const stored = localBrowserStorage.getJson<TValue>(storageKey);
    return stored ?? initializer();
  });

  useEffect(() => {
    localBrowserStorage.setJson(storageKey, value);
  }, [storageKey, value]);

  return [value, setValue] as const;
}
