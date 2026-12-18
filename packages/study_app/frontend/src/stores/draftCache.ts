import { del, entries, get, keys, set } from "idb-keyval";

export const DRAFT_SESSION_CACHE_KEY_PREFIX = "study_app:draft-session:";
export const NEW_CASE_DRAFT_CACHE_KEY_PREFIX = "study_app:new_case:";

type CachedDraftEnvelope<T> = {
  savedAt: number;
  value: T;
};

export async function loadDraftCache<T>(key: string): Promise<T | undefined> {
  const cached = await get<CachedDraftEnvelope<T> | T>(key);
  if (!cached) {
    return undefined;
  }
  if (typeof cached === "object" && cached !== null && "savedAt" in cached && "value" in cached) {
    const envelope = cached as CachedDraftEnvelope<T>;
    return envelope.value;
  }
  return cached as T;
}

export async function saveDraftCache<T>(key: string, value: T): Promise<void> {
  await set(key, { savedAt: Date.now(), value } satisfies CachedDraftEnvelope<T>);
}

export async function clearDraftCache(key: string): Promise<void> {
  await del(key);
}

export async function listDraftCacheEntries(): Promise<Array<[string, unknown]>> {
  const cachedEntries = await entries<IDBValidKey, unknown>();
  return cachedEntries.flatMap(([key, value]) =>
    typeof key === "string" &&
    (key.startsWith(DRAFT_SESSION_CACHE_KEY_PREFIX) ||
      key.startsWith(NEW_CASE_DRAFT_CACHE_KEY_PREFIX))
      ? [[key, value] as [string, unknown]]
      : [],
  );
}

export async function clearAllDraftCaches(): Promise<void> {
  const cachedKeys = await keys<IDBValidKey>();
  await Promise.all(
    cachedKeys.map((key) => {
      if (
        typeof key !== "string" ||
        (!key.startsWith(DRAFT_SESSION_CACHE_KEY_PREFIX) &&
          !key.startsWith(NEW_CASE_DRAFT_CACHE_KEY_PREFIX))
      ) {
        return Promise.resolve();
      }
      return del(key);
    }),
  );
}
