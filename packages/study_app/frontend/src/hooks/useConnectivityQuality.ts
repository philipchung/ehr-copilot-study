import { useCallback, useEffect, useMemo, useRef, useState } from "react";

export type ConnectivityQualityStatus =
  | "unknown"
  | "online"
  | "degraded"
  | "server_unreachable"
  | "offline";

export type ConnectivityQuality = ConnectivityQualityStatus;

export type ConnectivityProbeResult = {
  completedAt: number;
  latencyMs: number | null;
  ok: boolean;
  readinessStatus: "ok" | "degraded" | "unavailable" | null;
  statusCode: number | null;
  timedOut: boolean;
};

export type ConnectivityQualityState = {
  apiReachable: boolean | null;
  browserOnline: boolean;
  consecutiveFailures: number;
  description: string;
  label: string;
  lastLatencyMs: number | null;
  lastProbeAt: number | null;
  lastSuccessfulProbeAt: number | null;
  probe: () => Promise<void>;
  quality: ConnectivityQualityStatus;
  recentFailureCount: number;
  recentProbeCount: number;
  recentProbes: ConnectivityProbeResult[];
  refresh: () => void;
  serverReachable: boolean | null;
  status: ConnectivityQualityStatus;
};

export type UseConnectivityQualityOptions = {
  degradedRecentFailureThreshold?: number;
  enabled?: boolean;
  healthUrl?: string;
  intervalMs?: number;
  rollingWindowSize?: number;
  serverUnreachableFailureThreshold?: number;
  slowLatencyMs?: number;
  timeoutMs?: number;
};

export const CONNECTIVITY_QUALITY_DEFAULTS = {
  degradedRecentFailureThreshold: 2,
  healthUrl: "/api/health/readiness",
  intervalMs: 30_000,
  rollingWindowSize: 5,
  serverUnreachableFailureThreshold: 2,
  slowLatencyMs: 1_500,
  timeoutMs: 5_000,
} as const;

type ConnectivitySnapshot = Omit<
  ConnectivityQualityState,
  "probe" | "refresh"
>;

function isBrowserOnline() {
  return typeof navigator === "undefined" ? true : navigator.onLine;
}

function connectivityCopy(status: ConnectivityQualityStatus, lastLatencyMs: number | null) {
  if (status === "online") {
    return {
      description:
        lastLatencyMs === null
          ? "Connected to the Study App server."
          : `Connected to the Study App server. Last check: ${Math.round(lastLatencyMs)} ms.`,
      label: "Online",
    };
  }
  if (status === "degraded") {
    return {
      description:
        "Study App server is responding slowly or reporting degraded workflow readiness.",
      label: "Slow connection",
    };
  }
  if (status === "server_unreachable") {
    return {
      description:
        "Your browser is online, but the Study App server is unavailable or cannot be reached.",
      label: "Server unavailable",
    };
  }
  if (status === "offline") {
    return {
      description: "Your browser reports no internet connection.",
      label: "Offline",
    };
  }
  return {
    description: "Checking connection to the Study App server.",
    label: "Checking",
  };
}

function classifyConnectivity(options: {
  browserOnline: boolean;
  degradedRecentFailureThreshold: number;
  probes: ConnectivityProbeResult[];
  serverUnreachableFailureThreshold: number;
  slowLatencyMs: number;
}): ConnectivitySnapshot {
  const recentProbes = options.probes;
  const latest = recentProbes.at(-1) ?? null;
  const successfulProbes = recentProbes.filter((probe) => probe.ok);
  const lastSuccessfulProbe = successfulProbes.at(-1) ?? null;
  const recentFailureCount = recentProbes.filter((probe) => !probe.ok).length;
  let consecutiveFailures = 0;
  for (let index = recentProbes.length - 1; index >= 0; index -= 1) {
    if (recentProbes[index]?.ok) {
      break;
    }
    consecutiveFailures += 1;
  }

  let status: ConnectivityQualityStatus;
  if (!options.browserOnline) {
    status = "offline";
  } else if (!latest) {
    status = "unknown";
  } else if (latest.readinessStatus === "unavailable") {
    status = "server_unreachable";
  } else if (latest.readinessStatus === "degraded") {
    status = "degraded";
  } else if (!latest.ok) {
    status =
      consecutiveFailures >= options.serverUnreachableFailureThreshold
        ? "server_unreachable"
        : "degraded";
  } else if (
    latest.latencyMs !== null &&
    latest.latencyMs >= options.slowLatencyMs
  ) {
    status = "degraded";
  } else if (recentFailureCount >= options.degradedRecentFailureThreshold) {
    status = "degraded";
  } else {
    status = "online";
  }

  const copy = connectivityCopy(status, latest?.latencyMs ?? null);
  const apiReachable =
    status === "unknown" ? null : status === "offline" ? false : Boolean(latest?.ok);

  return {
    apiReachable,
    browserOnline: options.browserOnline,
    consecutiveFailures,
    description: copy.description,
    label: copy.label,
    lastLatencyMs: latest?.latencyMs ?? null,
    lastProbeAt: latest?.completedAt ?? null,
    lastSuccessfulProbeAt: lastSuccessfulProbe?.completedAt ?? null,
    quality: status,
    recentFailureCount,
    recentProbeCount: recentProbes.length,
    recentProbes,
    serverReachable: apiReachable,
    status,
  };
}

function buildInitialSnapshot(browserOnline: boolean): ConnectivitySnapshot {
  return classifyConnectivity({
    browserOnline,
    probes: [],
    degradedRecentFailureThreshold:
      CONNECTIVITY_QUALITY_DEFAULTS.degradedRecentFailureThreshold,
    serverUnreachableFailureThreshold:
      CONNECTIVITY_QUALITY_DEFAULTS.serverUnreachableFailureThreshold,
    slowLatencyMs: CONNECTIVITY_QUALITY_DEFAULTS.slowLatencyMs,
  });
}

async function readinessStatusFromResponse(
  response: Response,
): Promise<ConnectivityProbeResult["readinessStatus"]> {
  try {
    const body = (await response.clone().json()) as { status?: unknown };
    if (body.status === "ok" || body.status === "degraded" || body.status === "unavailable") {
      return body.status;
    }
  } catch {
    // Older deployments or non-JSON failures still classify from HTTP success/failure.
  }
  return response.ok ? "ok" : null;
}

export function useConnectivityQuality(
  options: UseConnectivityQualityOptions = {},
): ConnectivityQualityState {
  const enabled = options.enabled ?? true;
  const degradedRecentFailureThreshold =
    options.degradedRecentFailureThreshold ??
    CONNECTIVITY_QUALITY_DEFAULTS.degradedRecentFailureThreshold;
  const healthUrl = options.healthUrl ?? CONNECTIVITY_QUALITY_DEFAULTS.healthUrl;
  const intervalMs = options.intervalMs ?? CONNECTIVITY_QUALITY_DEFAULTS.intervalMs;
  const rollingWindowSize =
    options.rollingWindowSize ?? CONNECTIVITY_QUALITY_DEFAULTS.rollingWindowSize;
  const serverUnreachableFailureThreshold =
    options.serverUnreachableFailureThreshold ??
    CONNECTIVITY_QUALITY_DEFAULTS.serverUnreachableFailureThreshold;
  const slowLatencyMs = options.slowLatencyMs ?? CONNECTIVITY_QUALITY_DEFAULTS.slowLatencyMs;
  const timeoutMs = options.timeoutMs ?? CONNECTIVITY_QUALITY_DEFAULTS.timeoutMs;
  const probesRef = useRef<ConnectivityProbeResult[]>([]);
  const inFlightRef = useRef(false);
  const mountedRef = useRef(true);
  const abortControllerRef = useRef<AbortController | null>(null);
  const [browserOnline, setBrowserOnline] = useState(() => isBrowserOnline());
  const [snapshot, setSnapshot] = useState<ConnectivitySnapshot>(() =>
    buildInitialSnapshot(isBrowserOnline()),
  );

  const updateSnapshot = useCallback(
    (nextBrowserOnline: boolean) => {
      if (!mountedRef.current) {
        return;
      }
      setBrowserOnline(nextBrowserOnline);
      setSnapshot(
        classifyConnectivity({
          browserOnline: nextBrowserOnline,
          degradedRecentFailureThreshold,
          probes: probesRef.current,
          serverUnreachableFailureThreshold,
          slowLatencyMs,
        }),
      );
    },
    [degradedRecentFailureThreshold, serverUnreachableFailureThreshold, slowLatencyMs],
  );

  const recordProbe = useCallback(
    (probeResult: ConnectivityProbeResult) => {
      probesRef.current = [...probesRef.current, probeResult].slice(-rollingWindowSize);
      updateSnapshot(isBrowserOnline());
    },
    [rollingWindowSize, updateSnapshot],
  );

  const probe = useCallback(async () => {
    if (!enabled) {
      return;
    }
    if (!isBrowserOnline()) {
      updateSnapshot(false);
      return;
    }
    if (inFlightRef.current) {
      return;
    }
    inFlightRef.current = true;
    const controller = new AbortController();
    abortControllerRef.current = controller;
    const startedAt = performance.now();
    let timedOut = false;
    const timeoutId = window.setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, timeoutMs);
    try {
      const response = await fetch(healthUrl, {
        cache: "no-store",
        signal: controller.signal,
      });
      if (!mountedRef.current) {
        return;
      }
      recordProbe({
        completedAt: Date.now(),
        latencyMs: Math.max(0, Math.round(performance.now() - startedAt)),
        ok: response.ok,
        readinessStatus: await readinessStatusFromResponse(response),
        statusCode: response.status,
        timedOut: false,
      });
    } catch {
      if (!mountedRef.current) {
        return;
      }
      recordProbe({
        completedAt: Date.now(),
        latencyMs: null,
        ok: false,
        readinessStatus: null,
        statusCode: null,
        timedOut,
      });
    } finally {
      window.clearTimeout(timeoutId);
      if (abortControllerRef.current === controller) {
        abortControllerRef.current = null;
      }
      inFlightRef.current = false;
    }
  }, [enabled, healthUrl, recordProbe, timeoutMs, updateSnapshot]);

  const refresh = useCallback(() => {
    void probe();
  }, [probe]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      abortControllerRef.current?.abort();
      abortControllerRef.current = null;
    };
  }, []);

  useEffect(() => {
    updateSnapshot(isBrowserOnline());
    if (!enabled) {
      return undefined;
    }
    void probe();
    const handleOnline = () => {
      updateSnapshot(true);
      void probe();
    };
    const handleOffline = () => updateSnapshot(false);
    const handleFocus = () => {
      void probe();
    };
    const interval = window.setInterval(() => {
      void probe();
    }, intervalMs);
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    window.addEventListener("focus", handleFocus);
    return () => {
      window.clearInterval(interval);
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
      window.removeEventListener("focus", handleFocus);
    };
  }, [enabled, intervalMs, probe, updateSnapshot]);

  return useMemo(
    () => ({
      ...snapshot,
      browserOnline,
      probe,
      refresh,
    }),
    [browserOnline, probe, refresh, snapshot],
  );
}
