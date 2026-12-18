import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  cancelRaterCorrection,
  requestRaterCorrection,
} from "../../api/admin";
import { invalidateTaskGraph } from "../../api/queryInvalidation";
import { queryKeys } from "../../api/queryKeys";
import { renderWithQueryClient } from "../../test/render";
import type { RaterCorrectionTarget } from "./raterCorrectionActions";
import { useRaterCorrectionController } from "./useRaterCorrectionController";

const toastMocks = vi.hoisted(() => ({
  error: vi.fn(),
  success: vi.fn(),
}));

vi.mock("../../api/admin", async () => {
  const actual = await vi.importActual<typeof import("../../api/admin")>(
    "../../api/admin",
  );
  return {
    ...actual,
    cancelRaterCorrection: vi.fn(),
    requestRaterCorrection: vi.fn(),
  };
});

vi.mock("../../api/queryInvalidation", () => ({
  invalidateTaskGraph: vi.fn(),
}));

vi.mock("../../components/common/ToastProvider", () => ({
  formatActionErrorToast: (
    _action: string,
    error: unknown,
    fallbackMessage: string,
  ) => (error instanceof Error && error.message.trim() ? error.message : fallbackMessage),
  useToast: () => toastMocks,
}));

const requestRaterCorrectionMock = vi.mocked(requestRaterCorrection);
const cancelRaterCorrectionMock = vi.mocked(cancelRaterCorrection);
const invalidateTaskGraphMock = vi.mocked(invalidateTaskGraph);

const requestTarget: NonNullable<RaterCorrectionTarget> = {
  action: "open",
  assigneeDisplayName: "Jordan Patel",
  caseDisplayName: "CASE001 · Example",
  caseId: "CASE001",
  role: "B",
  taskId: "TASK-B-1",
};

function ControllerProbe(props: {
  target?: NonNullable<RaterCorrectionTarget>;
}) {
  const controller = useRaterCorrectionController();
  const target = props.target ?? requestTarget;

  return (
    <div>
      <button type="button" onClick={() => controller.open(target)}>
        Open controller
      </button>
      <span data-testid="current-target">
        {controller.target?.taskId ?? "none"}
      </span>
      <span data-testid="pending">{String(controller.isPending)}</span>
      {controller.dialog}
    </div>
  );
}

function renderProbe(
  props: { target?: NonNullable<RaterCorrectionTarget> } = {},
) {
  const { queryClient } = renderWithQueryClient(
    <ControllerProbe target={props.target} />,
  );
  const invalidateQueriesSpy = vi.spyOn(queryClient, "invalidateQueries");

  return { invalidateQueriesSpy, queryClient };
}

function openDialog() {
  fireEvent.click(screen.getByRole("button", { name: "Open controller" }));
}

function reasonField() {
  return screen.getByPlaceholderText("Correction reason");
}

describe("useRaterCorrectionController", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    requestRaterCorrectionMock.mockResolvedValue({} as never);
    cancelRaterCorrectionMock.mockResolvedValue({} as never);
    invalidateTaskGraphMock.mockResolvedValue(undefined);
  });

  it("requests a rater correction with a trimmed reason and refreshes admin detail surfaces", async () => {
    const { invalidateQueriesSpy } = renderProbe();

    openDialog();
    expect(
      screen.getByRole("dialog", { name: "Request Rater Correction" }),
    ).toBeInTheDocument();
    fireEvent.change(reasonField(), {
      target: { value: "  wrong patient entered  " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Request Correction" }));

    await waitFor(() => {
      expect(requestRaterCorrectionMock).toHaveBeenCalledWith(
        "TASK-B-1",
        "wrong patient entered",
      );
    });
    await waitFor(() => {
      expect(toastMocks.success).toHaveBeenCalledWith(
        "Rater correction requested.",
      );
    });

    expect(invalidateTaskGraphMock).toHaveBeenCalledWith(expect.anything(), {
      caseId: "CASE001",
      clearTaskContext: true,
      taskId: "TASK-B-1",
    });
    expect(invalidateQueriesSpy).toHaveBeenCalledWith({
      queryKey: queryKeys.adminWorkspace.caseDetailRoot(),
    });
    expect(invalidateQueriesSpy).toHaveBeenCalledWith({
      queryKey: queryKeys.adminWorkspace.taskDetailRoot(),
    });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByTestId("current-target")).toHaveTextContent("none");
  });

  it("cancels an open rater correction request", async () => {
    renderProbe({
      target: {
        ...requestTarget,
        action: "cancel",
        role: "D",
        taskId: "TASK-D-4",
      },
    });

    openDialog();
    expect(
      screen.getByRole("dialog", { name: "Cancel Rater Correction" }),
    ).toBeInTheDocument();
    fireEvent.change(reasonField(), {
      target: { value: " correction no longer needed " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Cancel Correction" }));

    await waitFor(() => {
      expect(cancelRaterCorrectionMock).toHaveBeenCalledWith(
        "TASK-D-4",
        "correction no longer needed",
      );
    });
    expect(toastMocks.success).toHaveBeenCalledWith(
      "Rater correction canceled.",
    );
  });

  it("requires a non-empty reason and resets the dialog on close", () => {
    renderProbe();

    openDialog();
    const submitButton = screen.getByRole("button", {
      name: "Request Correction",
    });
    expect(submitButton).toBeDisabled();

    fireEvent.change(reasonField(), { target: { value: "  " } });
    expect(submitButton).toBeDisabled();

    fireEvent.change(reasonField(), { target: { value: "reason" } });
    expect(submitButton).toBeEnabled();

    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    openDialog();
    expect(reasonField()).toHaveValue("");
  });

  it("shows the formatted error toast when the mutation fails", async () => {
    requestRaterCorrectionMock.mockRejectedValueOnce(new Error("Backend denied correction"));
    renderProbe();

    openDialog();
    fireEvent.change(reasonField(), { target: { value: "reason" } });
    fireEvent.click(screen.getByRole("button", { name: "Request Correction" }));

    await waitFor(() => {
      expect(toastMocks.error).toHaveBeenCalledWith("Backend denied correction");
    });
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Backend denied correction",
    );
  });
});
