import type { ReactNode } from "react";

import { QueryClientProvider, type QueryClient } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { createTestQueryClient } from "../test/queryClient";
import { useProtectedPage } from "./useProtectedPage";

const navigateMock = vi.fn().mockResolvedValue(undefined);

vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => navigateMock,
}));

function createQueryClient() {
  return createTestQueryClient();
}

function createWrapper(queryClient: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
  };
}

describe("useProtectedPage", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it("redirects to login after a 401 session check", async () => {
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify({ detail: "Unauthorized" }), {
        status: 401,
        headers: {
          "Content-Type": "application/json",
        },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const queryClient = createQueryClient();
    renderHook(() => useProtectedPage(), {
      wrapper: createWrapper(queryClient),
    });

    await waitFor(() => {
      expect(navigateMock).toHaveBeenCalledWith({
        to: "/login",
        replace: true,
      });
    });
  });

  it("does not redirect when the session check fails without a 401", async () => {
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify({ detail: "Server error" }), {
        status: 500,
        headers: {
          "Content-Type": "application/json",
        },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const queryClient = createQueryClient();
    const { result } = renderHook(() => useProtectedPage(), {
      wrapper: createWrapper(queryClient),
    });

    await waitFor(() => {
      expect(result.current.isError).toBe(true);
    });

    expect(navigateMock).not.toHaveBeenCalled();
  });

  it("redirects authenticated users without the required role to their home route", async () => {
    const fetchMock = vi.fn(async () =>
      new Response(
        JSON.stringify({
          id: "user-1",
          username: "rater-user",
          roles: ["rater"],
        }),
        {
          status: 200,
          headers: {
            "Content-Type": "application/json",
          },
        },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    const queryClient = createQueryClient();
    const { result } = renderHook(() => useProtectedPage({ requiredRole: "admin" }), {
      wrapper: createWrapper(queryClient),
    });

    await waitFor(() => {
      expect(navigateMock).toHaveBeenCalledWith({
        to: "/",
        replace: true,
      });
    });

    expect(result.current.hasRequiredRole).toBe(false);
    expect(result.current.isForbidden).toBe(true);
  });
});
