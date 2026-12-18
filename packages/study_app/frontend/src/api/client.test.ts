import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, ReliabilityCause, ReliabilityClass, apiFetch, extractValidationErrorMessages } from "./client";

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("extractValidationErrorMessages", () => {
  it("formats FastAPI validation entries with body-relative locations", () => {
    expect(
      extractValidationErrorMessages({
        detail: [
          {
            loc: ["body", "personal_goal_anes_b_cases"],
            msg: "Input should be greater than or equal to 0",
          },
          {
            loc: ["body", "items", 0, "count"],
            msg: "Field required",
          },
        ],
      }),
    ).toEqual([
      "personal_goal_anes_b_cases: Input should be greater than or equal to 0",
      "items.0.count: Field required",
    ]);
  });

  it("returns an empty list for non-validation bodies", () => {
    expect(extractValidationErrorMessages(null)).toEqual([]);
    expect(extractValidationErrorMessages({ detail: "bad request" })).toEqual([]);
  });
});

describe("apiFetch", () => {
  function mockJsonResponse(body: unknown) {
    return new Response(JSON.stringify(body), {
      headers: { "Content-Type": "application/json" },
      status: 200,
    });
  }

  it("preserves caller headers while defaulting credentials and content type", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(mockJsonResponse({ ok: true }));

    await apiFetch("/api/example", {
      headers: {
        "X-Custom": "caller",
      },
    });

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/example",
      expect.objectContaining({
        credentials: "include",
        headers: expect.any(Headers),
      }),
    );
    const headers = fetchMock.mock.calls[0]?.[1]?.headers as Headers;
    expect(headers.get("Content-Type")).toBe("application/json");
    expect(headers.get("X-Custom")).toBe("caller");
    expect(headers.has("X-Study-App-CSRF")).toBe(false);
  });

  it("adds CSRF only for mutating requests and does not overwrite existing headers", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(mockJsonResponse({ ok: true }));

    await apiFetch("/api/example", {
      method: "POST",
      headers: new Headers({
        "content-type": "text/plain",
        "x-study-app-csrf": "caller-token",
      }),
      body: "payload",
    });

    const headers = fetchMock.mock.calls[0]?.[1]?.headers as Headers;
    expect(headers.get("Content-Type")).toBe("text/plain");
    expect(headers.get("X-Study-App-CSRF")).toBe("caller-token");
  });

  it("classifies timeout failures", async () => {
    vi.useFakeTimers();
    vi.spyOn(globalThis, "fetch").mockImplementation(
      (_path, init) =>
        new Promise((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => {
            reject(new DOMException("The operation was aborted.", "AbortError"));
          });
        }),
    );

    const request = apiFetch("/api/slow", {
      timeoutMs: 50,
      operationLabel: "Saving draft",
    });
    const assertion = expect(request).rejects.toMatchObject({
      status: 0,
      causeCode: ReliabilityCause.Timeout,
      classCode: ReliabilityClass.Timeout,
      retryable: true,
      timedOut: true,
      detail: "Saving draft timed out after 50ms. Ensure the API server is running and reachable.",
    });
    await vi.advanceTimersByTimeAsync(50);

    await assertion;
  });

  it("classifies fetch failures as retryable network errors", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));

    await expect(apiFetch("/api/offline")).rejects.toMatchObject({
      status: 0,
      causeCode: ReliabilityCause.NetworkFailure,
      classCode: ReliabilityClass.Network,
      retryable: true,
      timedOut: false,
      detail: "Failed to fetch. Ensure the API server is running and reachable.",
    });
  });

  it.each([
    [401, ReliabilityCause.Unauthorized, ReliabilityClass.Auth, false],
    [409, ReliabilityCause.Conflict, ReliabilityClass.Conflict, false],
    [429, ReliabilityCause.RateLimited, ReliabilityClass.RateLimit, true],
    [503, ReliabilityCause.ServerError, ReliabilityClass.Server, true],
  ])("classifies HTTP %i responses", async (status, causeCode, classCode, retryable) => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ detail: `status ${status}` }), {
        status,
        headers: { "Content-Type": "application/json" },
      }),
    );

    await expect(apiFetch("/api/status")).rejects.toMatchObject({
      status,
      causeCode,
      classCode,
      retryable,
      timedOut: false,
      detail: `status ${status}`,
    });
  });

  it("classifies validation response bodies", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          detail: [{ loc: ["body", "name"], msg: "Field required" }],
        }),
        {
          status: 422,
          headers: { "Content-Type": "application/json" },
        },
      ),
    );

    await expect(apiFetch("/api/validation")).rejects.toMatchObject({
      status: 422,
      causeCode: ReliabilityCause.ValidationFailed,
      classCode: ReliabilityClass.Validation,
      retryable: false,
      timedOut: false,
      detail: "name: Field required",
      body: {
        detail: [{ loc: ["body", "name"], msg: "Field required" }],
      },
    });
  });

  it("keeps existing ApiError constructor callers working", () => {
    const error = new ApiError(409, "conflict");

    expect(error).toMatchObject({
      status: 409,
      detail: "conflict",
      body: null,
      causeCode: ReliabilityCause.Unknown,
      classCode: ReliabilityClass.Unknown,
      retryable: false,
      timedOut: false,
    });
  });

  it("allows reliabilityPolicy to override retryability", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ detail: "too many requests" }), {
        status: 429,
        headers: { "Content-Type": "application/json" },
      }),
    );

    await expect(
      apiFetch("/api/rate-limited", {
        reliabilityPolicy: {
          [ReliabilityCause.RateLimited]: { retryable: false },
        },
      }),
    ).rejects.toMatchObject({
      causeCode: ReliabilityCause.RateLimited,
      retryable: false,
    });
  });
});
