import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CasesPage } from "./CasesPage";

const retryQueriesMock = vi.fn();
const useAdminCasesPageControllerMock = vi.fn();

vi.mock("../../components/common/PageScaffold", () => ({
  ErrorState: (props: { message: string; onRetry?: () => unknown }) => (
    <div>
      <div>{props.message}</div>
      {props.onRetry ? (
        <button type="button" onClick={() => void props.onRetry?.()}>
          Retry
        </button>
      ) : null}
    </div>
  ),
  LoadingState: (props: { label?: string }) => <div>Loading {props.label ?? "..."}</div>,
}));

vi.mock("../../components/common/SessionVerificationErrorState", () => ({
  SessionVerificationErrorState: (props: { onRetry?: () => unknown }) => (
    <div>
      <div>Unable to verify your session.</div>
      {props.onRetry ? (
        <button type="button" onClick={() => void props.onRetry?.()}>
          Retry
        </button>
      ) : null}
      <button type="button">Log Out</button>
    </div>
  ),
}));

vi.mock("../../retryQueries", () => ({
  retryQueries: (...args: unknown[]) => retryQueriesMock(...args),
}));

vi.mock("./cases/useAdminCasesPageController", () => ({
  useAdminCasesPageController: () => useAdminCasesPageControllerMock(),
}));

vi.mock("./cases/AdminCasesExplorerView", () => ({
  AdminCasesExplorerView: () => <div data-testid="cases-explorer-view">Cases explorer</div>,
}));

vi.mock("./cases/AdminCasesAssignmentsView", () => ({
  AdminCasesAssignmentsView: () => <div data-testid="cases-assignments-view">Cases assignments</div>,
}));

function createController(overrides: Record<string, unknown> = {}) {
  return {
    auth: {
      isLoading: false,
      isError: false,
      isAuthenticated: true,
      refetch: vi.fn(),
    },
    explorer: {
      casesQuery: {
        data: { items: [] },
        isError: false,
        isLoading: false,
      },
    },
    workspaceKey: "browse",
    view: "cases",
    workspace: {
      mode: "live",
      previewSurface: {
        actions: [],
        kind: "idle",
        message: "",
        title: "",
        errorMessage: null,
        isActionable: false,
        retry: vi.fn(),
        assignmentPlanState: null,
        state: "idle",
      },
      retrySharedData: vi.fn(),
      sharedError: false,
      sharedLoading: false,
    },
    ...overrides,
  };
}

describe("CasesPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useAdminCasesPageControllerMock.mockReturnValue(createController());
  });

  it("renders auth and shared loading states before the split views", () => {
    useAdminCasesPageControllerMock.mockReturnValue(
      createController({
        auth: {
          isAuthenticated: true,
          isError: false,
          isLoading: true,
          refetch: vi.fn(),
        },
      }),
    );

    render(<CasesPage />);

    expect(screen.getByText("Loading admin cases")).toBeInTheDocument();
  });

  it("renders the auth error state and retries session verification", () => {
    const refetch = vi.fn();
    useAdminCasesPageControllerMock.mockReturnValue(
      createController({
        auth: {
          isAuthenticated: false,
          isError: true,
          isLoading: false,
          refetch,
        },
      }),
    );

    render(<CasesPage />);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(screen.getByText("Unable to verify your session.")).toBeInTheDocument();
    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it("returns null for unauthenticated sessions", () => {
    useAdminCasesPageControllerMock.mockReturnValue(
      createController({
        auth: {
          isAuthenticated: false,
          isError: false,
          isLoading: false,
          refetch: vi.fn(),
        },
      }),
    );

    const { container } = render(<CasesPage />);

    expect(container).toBeEmptyDOMElement();
  });

  it("renders the shared admin cases error state and retries shared queries", () => {
    const retrySharedData = vi.fn();
    useAdminCasesPageControllerMock.mockReturnValue(
      createController({
        workspace: {
          retrySharedData,
          sharedError: true,
          sharedLoading: false,
        },
      }),
    );

    render(<CasesPage />);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(screen.getByText("Unable to load the admin cases explorer.")).toBeInTheDocument();
    expect(retrySharedData).toHaveBeenCalledTimes(1);
  });

  it("treats preview bootstrap loading as a page-level loading state", () => {
    useAdminCasesPageControllerMock.mockReturnValue(
      createController({
        workspaceKey: "planner",
        workspace: {
          mode: "preview",
          previewSurface: {
            actions: [],
            kind: "loading_assignment_plan",
            message: "Loading the Assignment Plan snapshot for the selected source.",
            title: "Loading Assignment Plan preview",
            errorMessage: null,
            isActionable: false,
            retry: vi.fn(),
            assignmentPlanState: null,
            stage: "assignment_plan",
            state: "loading",
          },
          retrySharedData: vi.fn(),
          sharedError: false,
          sharedLoading: false,
        },
      }),
    );

    render(<CasesPage />);

    expect(screen.getByText("Loading Assignment Plan preview")).toBeInTheDocument();
    expect(
      screen.getByText("Loading the Assignment Plan snapshot for the selected source."),
    ).toBeInTheDocument();
  });

  it("renders a hard-stop error when preview bootstrap fails", () => {
    const retry = vi.fn(async () => undefined);
    useAdminCasesPageControllerMock.mockReturnValue(
      createController({
        workspaceKey: "planner",
        workspace: {
          mode: "preview",
          previewSurface: {
            actions: [{ kind: "retry_assignment_plan", label: "Retry preview", run: retry }],
            kind: "refresh_failed",
            message: "Unable to initialize the preview workspace. preview unavailable",
            title: "Preview failed to load",
            error: new Error("preview unavailable"),
            errorMessage: "Unable to initialize the preview workspace. preview unavailable",
            isActionable: false,
            retry,
            assignmentPlanState: null,
            stage: "assignment_plan",
            state: "error",
          },
          retrySharedData: vi.fn(),
          sharedError: false,
          sharedLoading: false,
        },
      }),
    );

    render(<CasesPage />);
    fireEvent.click(screen.getByRole("button", { name: "Retry preview" }));

    expect(
      screen.getByText("Unable to initialize the preview workspace. preview unavailable"),
    ).toBeInTheDocument();
    expect(retry).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId("cases-explorer-view")).not.toBeInTheDocument();
  });

  it("branches to the assignments surface for non-case views", () => {
    useAdminCasesPageControllerMock.mockReturnValue(
      createController({
        workspaceKey: "planner",
        view: "task",
      }),
    );

    render(<CasesPage />);

    expect(screen.getByTestId("cases-assignments-view")).toBeInTheDocument();
    expect(screen.queryByTestId("cases-explorer-view")).not.toBeInTheDocument();
  });

  it("keeps rendering preview content when the preview surface is stale", () => {
    useAdminCasesPageControllerMock.mockReturnValue(
      createController({
        workspaceKey: "planner",
        view: "task",
        workspace: {
          mode: "preview",
          previewSurface: {
            actions: [],
            kind: "refresh_failed",
            message: "Preview refresh failed. refresh failed",
            title: "Preview refresh failed",
            error: new Error("refresh failed"),
            errorMessage: "Preview refresh failed. refresh failed",
            isActionable: false,
            retry: vi.fn(),
            assignmentPlanState: { publish_preview: { issues: [] }, working_draft: {} },
            state: "stale",
          },
          retrySharedData: vi.fn(),
          sharedError: false,
          sharedLoading: false,
        },
      }),
    );

    render(<CasesPage />);

    expect(screen.getByTestId("cases-assignments-view")).toBeInTheDocument();
  });

  it("retries cases queries from the explorer error state", () => {
    const casesQuery = {
      data: undefined,
      isError: true,
      isLoading: false,
    };
    useAdminCasesPageControllerMock.mockReturnValue(
      createController({
        explorer: {
          casesQuery,
        },
      }),
    );

    render(<CasesPage />);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(retryQueriesMock).toHaveBeenCalledWith(casesQuery);
  });

  it("renders the explorer surface when the cases view is active", () => {
    render(<CasesPage />);

    expect(screen.getByTestId("cases-explorer-view")).toBeInTheDocument();
    expect(screen.queryByTestId("cases-assignments-view")).not.toBeInTheDocument();
  });
});
