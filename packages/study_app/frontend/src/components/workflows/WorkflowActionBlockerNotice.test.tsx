import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { WorkflowActionBlockerNotice } from "./WorkflowActionBlockerNotice";

describe("WorkflowActionBlockerNotice", () => {
  it("renders resolution diagnostics and explicit recovery actions", async () => {
    const retry = vi.fn();
    const refresh = vi.fn();
    render(
      <WorkflowActionBlockerNotice
        blocker={{
          title: "Timer sync did not complete",
          message: "Locally stored timer activity could not sync to the server.",
          resolutionKind: "local_discard_confirmation",
          resolutionMessage: "The server rejected this timer activity as obsolete.",
          details: ["timer-batch-1: Reason: http_422"],
          actions: [
            { label: "Retry sync", onClick: retry, variant: "primary" },
            { label: "Refresh status", onClick: refresh },
          ],
        }}
      />,
    );

    expect(screen.getByText("The server rejected this timer activity as obsolete.")).toBeInTheDocument();
    expect(screen.getByText("timer-batch-1: Reason: http_422")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Retry sync" }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Refresh status" })).not.toBeDisabled();
    });
    fireEvent.click(screen.getByRole("button", { name: "Refresh status" }));

    expect(retry).toHaveBeenCalledTimes(1);
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("requires confirmation before running discard actions", () => {
    const discard = vi.fn();
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    render(
      <WorkflowActionBlockerNotice
        blocker={{
          title: "Draft sync did not complete",
          message: "The local draft could not be synced.",
          resolutionKind: "local_discard_confirmation",
          actions: [
            {
              label: "Discard local copy",
              onClick: discard,
              confirmMessage: "Discard local copy?",
              variant: "danger",
            },
          ],
        }}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Discard local copy" }));
    expect(discard).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Discard local copy" }));
    expect(discard).toHaveBeenCalledTimes(1);
    confirmSpy.mockRestore();
  });

  it("keeps recovery actions safe when the server is still unreachable", async () => {
    const refresh = vi.fn(async () => {
      throw new Error("Failed to fetch");
    });
    const consoleErrorSpy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    render(
      <WorkflowActionBlockerNotice
        blocker={{
          title: "Study App server unavailable",
          message: "Your work remains saved in this browser.",
          actions: [
            { label: "Refresh status", onClick: refresh, variant: "primary" },
          ],
        }}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Refresh status" }));

    expect(refresh).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Refresh status..." })).toBeDisabled();
    expect(
      await screen.findByText(
        "Refresh status did not complete. Try again when Study App is reachable.",
      ),
    ).toHaveAttribute("role", "alert");
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Refresh status" })).not.toBeDisabled();
    });
    consoleErrorSpy.mockRestore();
  });

  it("shows support-required guidance when no safe local resolution exists", () => {
    render(
      <WorkflowActionBlockerNotice
        blocker={{
          title: "Draft sync did not complete",
          message: "The local draft could not be synced.",
          resolutionKind: "support_required",
          details: ["draft-batch-1: Reason: draft_cache_malformed"],
        }}
      />,
    );

    expect(screen.getByText(/Support required/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Discard local copy" })).not.toBeInTheDocument();
  });
});
