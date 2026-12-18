import {
  ReliabilityCause,
  ReliabilityClass,
  type ReliabilityClassification,
  type ReliabilityPolicy,
  applyReliabilityPolicy,
  classifyApiStatus,
  classifyFetchFailure,
} from "./reliability";

export { ReliabilityCause, ReliabilityClass };
export type { ReliabilityPolicy } from "./reliability";

type ApiErrorOptions = Partial<ReliabilityClassification>;

export class ApiError extends Error {
  status: number;
  detail: string;
  body: unknown;
  causeCode: ReliabilityCause;
  classCode: ReliabilityClass;
  retryable: boolean;
  timedOut: boolean;

  constructor(status: number, detail: string, body: unknown = null, options: ApiErrorOptions = {}) {
    super(detail);
    this.status = status;
    this.detail = detail;
    this.body = body;
    this.causeCode = options.causeCode ?? ReliabilityCause.Unknown;
    this.classCode = options.classCode ?? ReliabilityClass.Unknown;
    this.retryable = options.retryable ?? false;
    this.timedOut = options.timedOut ?? false;
  }
}

export type ApiFetchOptions = RequestInit & {
  timeoutMs?: number;
  operationLabel?: string;
  reliabilityPolicy?: ReliabilityPolicy;
};

type ValidationErrorEntry = {
  loc?: unknown;
  msg?: unknown;
};

function isValidationErrorEntry(value: unknown): value is ValidationErrorEntry {
  return Boolean(value) && typeof value === "object";
}

function formatValidationLocation(loc: unknown): string {
  if (!Array.isArray(loc) || loc.length === 0) {
    return "Request";
  }
  const bodyIndex = loc.findIndex((part) => part === "body");
  const relevantLoc = bodyIndex >= 0 ? loc.slice(bodyIndex + 1) : loc;
  const normalized = relevantLoc
    .map((part) => (typeof part === "number" ? String(part) : typeof part === "string" ? part : ""))
    .filter(Boolean)
    .join(".");
  return normalized || "Request";
}

export function extractValidationErrorMessages(body: unknown): string[] {
  if (!body || typeof body !== "object") {
    return [];
  }
  const detail = (body as { detail?: unknown }).detail;
  if (!Array.isArray(detail)) {
    return [];
  }
  return detail
    .filter(isValidationErrorEntry)
    .map((entry) => {
      const location = formatValidationLocation(entry.loc);
      const message = typeof entry.msg === "string" ? entry.msg : "Invalid value.";
      return `${location}: ${message}`;
    });
}

function formatTimeoutMessage(timeoutMs: number, operationLabel?: string): string {
  const subject = operationLabel ? `${operationLabel} timed out` : "Request timed out";
  return `${subject} after ${timeoutMs}ms. Ensure the API server is running and reachable.`;
}

function createTimeoutSignal(init: ApiFetchOptions | undefined): {
  signal: AbortSignal | undefined;
  timedOut: () => boolean;
  cleanup: () => void;
} {
  const timeoutMs = init?.timeoutMs;
  const callerSignal = init?.signal;
  if (timeoutMs === undefined) {
    return {
      signal: callerSignal ?? undefined,
      timedOut: () => false,
      cleanup: () => undefined,
    };
  }

  const controller = new AbortController();
  let didTimeOut = false;
  const timeoutId = window.setTimeout(() => {
    didTimeOut = true;
    controller.abort();
  }, timeoutMs);
  const abortFromCaller = () => controller.abort();
  callerSignal?.addEventListener("abort", abortFromCaller, { once: true });
  if (callerSignal?.aborted) {
    controller.abort();
  }

  return {
    signal: controller.signal,
    timedOut: () => didTimeOut,
    cleanup: () => {
      window.clearTimeout(timeoutId);
      callerSignal?.removeEventListener("abort", abortFromCaller);
    },
  };
}

export async function apiFetch<T>(path: string, init?: ApiFetchOptions): Promise<T> {
  const { timeoutMs, operationLabel, reliabilityPolicy, ...fetchInit } = init ?? {};
  const method = (init?.method ?? "GET").toUpperCase();
  const headers = new Headers(init?.headers);
  if (!headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (method !== "GET" && method !== "HEAD" && !headers.has("X-Study-App-CSRF")) {
    headers.set("X-Study-App-CSRF", "1");
  }
  let response: Response;
  const { signal, timedOut, cleanup } = createTimeoutSignal(init);
  try {
    response = await fetch(path, {
      ...fetchInit,
      credentials: "include",
      headers,
      signal,
    });
  } catch (error) {
    const classification = applyReliabilityPolicy(classifyFetchFailure(timedOut()), reliabilityPolicy);
    if (classification.timedOut && timeoutMs !== undefined) {
      throw new ApiError(0, formatTimeoutMessage(timeoutMs, operationLabel), null, classification);
    }
    const message =
      error instanceof Error
        ? `${error.message}. Ensure the API server is running and reachable.`
        : "Network request failed. Ensure the API server is running and reachable.";
    throw new ApiError(0, message, null, classification);
  } finally {
    cleanup();
  }

  if (!response.ok) {
    const rawText = await response.text().catch(() => "");
    let detail = `Request failed with status ${response.status}`;
    let body: unknown = null;
    if (rawText) {
      try {
        const parsed = JSON.parse(rawText) as { detail?: string };
        body = parsed;
        const validationMessages = extractValidationErrorMessages(parsed);
        if (validationMessages.length) {
          detail = validationMessages.join("; ");
        } else {
          detail = typeof parsed.detail === "string" ? parsed.detail : detail;
        }
      } catch {
        detail = rawText.trim() || detail;
      }
    }
    const classification = applyReliabilityPolicy(
      classifyApiStatus(response.status, extractValidationErrorMessages(body).length > 0),
      reliabilityPolicy,
    );
    throw new ApiError(response.status, detail, body, classification);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return response.json() as Promise<T>;
}
