export const ReliabilityClass = {
  Auth: "auth",
  Conflict: "conflict",
  RateLimit: "rate_limit",
  Server: "server",
  Network: "network",
  Timeout: "timeout",
  Validation: "validation",
  Client: "client",
  Unknown: "unknown",
} as const;

export type ReliabilityClass = (typeof ReliabilityClass)[keyof typeof ReliabilityClass];

export const ReliabilityCause = {
  Unauthorized: "auth.unauthorized",
  Conflict: "request.conflict",
  RateLimited: "request.rate_limited",
  ServerError: "server.error",
  NetworkFailure: "network.failure",
  Timeout: "network.timeout",
  ValidationFailed: "request.validation_failed",
  BadRequest: "request.bad_request",
  ClientError: "request.client_error",
  Unknown: "unknown",
} as const;

export type ReliabilityCause = (typeof ReliabilityCause)[keyof typeof ReliabilityCause];

export type ReliabilityClassification = {
  causeCode: ReliabilityCause;
  classCode: ReliabilityClass;
  retryable: boolean;
  timedOut: boolean;
};

export type ReliabilityPolicy =
  | Partial<Record<ReliabilityCause, Partial<Pick<ReliabilityClassification, "retryable">>>>
  | ((classification: ReliabilityClassification) => Partial<Pick<ReliabilityClassification, "retryable">> | undefined);

export function classifyApiStatus(status: number, hasValidationBody = false): ReliabilityClassification {
  if (status === 401) {
    return {
      causeCode: ReliabilityCause.Unauthorized,
      classCode: ReliabilityClass.Auth,
      retryable: false,
      timedOut: false,
    };
  }
  if (status === 409) {
    return {
      causeCode: ReliabilityCause.Conflict,
      classCode: ReliabilityClass.Conflict,
      retryable: false,
      timedOut: false,
    };
  }
  if (status === 429) {
    return {
      causeCode: ReliabilityCause.RateLimited,
      classCode: ReliabilityClass.RateLimit,
      retryable: true,
      timedOut: false,
    };
  }
  if (status >= 500) {
    return {
      causeCode: ReliabilityCause.ServerError,
      classCode: ReliabilityClass.Server,
      retryable: true,
      timedOut: false,
    };
  }
  if (hasValidationBody) {
    return {
      causeCode: ReliabilityCause.ValidationFailed,
      classCode: ReliabilityClass.Validation,
      retryable: false,
      timedOut: false,
    };
  }
  if (status === 400) {
    return {
      causeCode: ReliabilityCause.BadRequest,
      classCode: ReliabilityClass.Client,
      retryable: false,
      timedOut: false,
    };
  }
  if (status >= 400) {
    return {
      causeCode: ReliabilityCause.ClientError,
      classCode: ReliabilityClass.Client,
      retryable: false,
      timedOut: false,
    };
  }
  return {
    causeCode: ReliabilityCause.Unknown,
    classCode: ReliabilityClass.Unknown,
    retryable: false,
    timedOut: false,
  };
}

export function classifyFetchFailure(timedOut: boolean): ReliabilityClassification {
  if (timedOut) {
    return {
      causeCode: ReliabilityCause.Timeout,
      classCode: ReliabilityClass.Timeout,
      retryable: true,
      timedOut: true,
    };
  }
  return {
    causeCode: ReliabilityCause.NetworkFailure,
    classCode: ReliabilityClass.Network,
    retryable: true,
    timedOut: false,
  };
}

export function applyReliabilityPolicy(
  classification: ReliabilityClassification,
  policy?: ReliabilityPolicy,
): ReliabilityClassification {
  if (!policy) {
    return classification;
  }
  const override = typeof policy === "function" ? policy(classification) : policy[classification.causeCode];
  return {
    ...classification,
    ...override,
  };
}
