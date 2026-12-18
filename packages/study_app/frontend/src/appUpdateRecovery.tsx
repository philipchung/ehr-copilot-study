import { lazy, type ComponentType, type LazyExoticComponent } from "react";

import { sessionBrowserStorage, type BrowserStorage } from "./browserStorage";

const CHUNK_RELOAD_STORAGE_PREFIX = "study-app:chunk-load-reload:v1";
const UNKNOWN_REVISION = "unknown";

export const FRONTEND_BUILD_REVISION = normalizeRevision(
  import.meta.env.VITE_STUDY_APP_CODE_REVISION,
);

type HealthzPayload = {
  runtime?: {
    code_revision?: unknown;
  };
};

export type ChunkLoadRecoveryResult =
  | {
      handled: false;
      reloadAttempted: false;
      reason: "not_chunk_load_error";
    }
  | {
      handled: true;
      reloadAttempted: boolean;
      reason:
        | "health_check_failed"
        | "reload_already_attempted"
        | "reload_unavailable"
        | "revision_changed"
        | "revision_not_comparable"
        | "revision_unchanged";
    };

export type ChunkLoadRecoveryEnvironment = {
  buildRevision?: string;
  fetch?: typeof fetch;
  location?: Pick<Location, "pathname" | "reload" | "search">;
  sessionStorage?: Pick<BrowserStorage, "getString" | "setString">;
};

export function isChunkLoadError(error: unknown) {
  const message = errorMessage(error).toLowerCase();
  return (
    message.includes("dynamically imported module") ||
    (message.includes("loading chunk") && message.includes("failed")) ||
    (message.includes("failed to fetch") &&
      message.includes("/assets/") &&
      message.includes(".js"))
  );
}

export async function recoverChunkLoadError(
  error: unknown,
  environment: ChunkLoadRecoveryEnvironment = {},
): Promise<ChunkLoadRecoveryResult> {
  if (!isChunkLoadError(error)) {
    return {
      handled: false,
      reloadAttempted: false,
      reason: "not_chunk_load_error",
    };
  }

  const buildRevision = normalizeRevision(
    environment.buildRevision ?? FRONTEND_BUILD_REVISION,
  );
  const deployedRevision = await fetchDeployedRevision(environment.fetch ?? globalFetch());
  if (!deployedRevision) {
    return {
      handled: true,
      reloadAttempted: false,
      reason: "health_check_failed",
    };
  }
  if (buildRevision === UNKNOWN_REVISION || deployedRevision === UNKNOWN_REVISION) {
    return {
      handled: true,
      reloadAttempted: false,
      reason: "revision_not_comparable",
    };
  }
  if (deployedRevision === buildRevision) {
    return {
      handled: true,
      reloadAttempted: false,
      reason: "revision_unchanged",
    };
  }

  const location = environment.location ?? globalLocation();
  if (!location) {
    return {
      handled: true,
      reloadAttempted: false,
      reason: "reload_unavailable",
    };
  }

  const storage = environment.sessionStorage ?? sessionBrowserStorage;
  const storageKey = chunkReloadStorageKey(buildRevision, location);
  if (storage.getString(storageKey) === "attempted") {
    return {
      handled: true,
      reloadAttempted: false,
      reason: "reload_already_attempted",
    };
  }
  let guardPersisted = false;
  try {
    guardPersisted = storage.setString(storageKey, "attempted");
  } catch {
    guardPersisted = false;
  }
  if (!guardPersisted) {
    return {
      handled: true,
      reloadAttempted: false,
      reason: "reload_unavailable",
    };
  }
  location.reload();
  return {
    handled: true,
    reloadAttempted: true,
    reason: "revision_changed",
  };
}

export async function loadRouteComponentWithChunkRecovery(
  loader: () => Promise<{ default: ComponentType }>,
  environment?: ChunkLoadRecoveryEnvironment,
): Promise<{ default: ComponentType }> {
  try {
    return await loader();
  } catch (error) {
    const recovery = await recoverChunkLoadError(error, environment);
    if (!recovery.handled) {
      throw error;
    }
    return {
      default: recovery.reloadAttempted
        ? AppUpdateReloadingView
        : AppUpdateRecoveryView,
    };
  }
}

export function lazyRouteComponent(
  loader: () => Promise<{ default: ComponentType }>,
): LazyExoticComponent<ComponentType> {
  return lazy(() => loadRouteComponentWithChunkRecovery(loader));
}

export function AppUpdateRecoveryView() {
  return (
    <main className="app-update-recovery" role="alert">
      <h1>App update required</h1>
      <p>Refresh this page to load the current app version.</p>
      <button type="button" onClick={() => globalLocation()?.reload()}>
        Refresh page
      </button>
    </main>
  );
}

export function AppUpdateReloadingView() {
  return (
    <main className="app-update-recovery" role="status">
      <h1>Updating app</h1>
      <p>The app was updated. This page is refreshing now.</p>
    </main>
  );
}

function errorMessage(error: unknown) {
  if (error instanceof Error) {
    return error.message;
  }
  return typeof error === "string" ? error : "";
}

function normalizeRevision(value: unknown) {
  return typeof value === "string" && value.trim() ? value.trim() : UNKNOWN_REVISION;
}

async function fetchDeployedRevision(fetchImpl: typeof fetch | null) {
  if (!fetchImpl) {
    return null;
  }
  try {
    const response = await fetchImpl(`/healthz?ts=${Date.now()}`, {
      cache: "no-store",
      credentials: "same-origin",
      headers: {
        accept: "application/json",
      },
    });
    if (!response.ok) {
      return null;
    }
    const payload = (await response.json()) as HealthzPayload;
    return normalizeRevision(payload.runtime?.code_revision);
  } catch {
    return null;
  }
}

function chunkReloadStorageKey(
  buildRevision: string,
  location: Pick<Location, "pathname" | "search">,
) {
  return `${CHUNK_RELOAD_STORAGE_PREFIX}:${buildRevision}:${location.pathname}${location.search}`;
}

function globalFetch() {
  return typeof fetch === "function" ? fetch.bind(globalThis) : null;
}

function globalLocation() {
  return typeof window !== "undefined" ? window.location : null;
}
