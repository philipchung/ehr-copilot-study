import { QueryClientProvider } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { queryKeys } from "../../api/queryKeys";
import { localBrowserStorage } from "../../browserStorage";
import { createTestQueryClient } from "../../test/queryClient";
import type {
  NewCaseContextResponse,
  RaterDashboardResponse,
} from "../../api/workflows";
import { DashboardPage } from "./DashboardPage";

const getMyDashboardMock = vi.fn();
const getNewCaseContextMock = vi.fn();
const deleteCaseMock = vi.fn();
const useProtectedPageMock = vi.fn();
const authRefetchMock = vi.fn().mockResolvedValue(undefined);
const DASHBOARD_SELECTED_BLOCK_STORAGE_KEY =
  "study-app:rater-dashboard:selected-block-id";

function buildHref(props: {
  to: string;
  params?: Record<string, string>;
  search?: Record<string, string | undefined>;
}) {
  let href = props.to;
  for (const [key, value] of Object.entries(props.params ?? {})) {
    href = href.replace(`$${key}`, value);
  }
  const searchParams = new URLSearchParams();
  for (const [key, value] of Object.entries(props.search ?? {})) {
    if (value) {
      searchParams.set(key, value);
    }
  }
  const query = searchParams.toString();
  return query ? `${href}?${query}` : href;
}

vi.mock("@tanstack/react-router", () => ({
  useLocation: (args?: {
    select?: (location: {
      pathname: string;
      href: string;
      state: object;
    }) => unknown;
  }) => {
    const location = {
      pathname: "/",
      href: "/",
      state: {},
    };
    return args?.select ? args.select(location) : location;
  },
  Link: (props: {
    to: string;
    params?: Record<string, string>;
    search?: Record<string, string | undefined>;
    children: ReactNode;
    className?: string;
    "data-dashboard-nav-index"?: number;
    "data-dashboard-nav-item"?: string;
    "data-dashboard-nav-role"?: string;
    "data-dashboard-nav-section"?: string;
    "data-testid"?: string;
    "data-tutorial-anchor"?: string;
    "aria-label"?: string;
    tabIndex?: number;
  }) => (
    <a
      href={buildHref(props)}
      className={props.className}
      data-dashboard-nav-index={props["data-dashboard-nav-index"]}
      data-dashboard-nav-item={props["data-dashboard-nav-item"]}
      data-dashboard-nav-role={props["data-dashboard-nav-role"]}
      data-dashboard-nav-section={props["data-dashboard-nav-section"]}
      data-testid={props["data-testid"]}
      data-tutorial-anchor={props["data-tutorial-anchor"]}
      aria-label={props["aria-label"]}
      tabIndex={props.tabIndex}
    >
      {props.children}
    </a>
  ),
}));

vi.mock("../../api/workflows", async () => {
  const actual = await vi.importActual<typeof import("../../api/workflows")>(
    "../../api/workflows",
  );
  return {
    ...actual,
    getMyDashboard: (...args: unknown[]) => getMyDashboardMock(...args),
    getNewCaseContext: (...args: unknown[]) => getNewCaseContextMock(...args),
    deleteCase: (...args: unknown[]) => deleteCaseMock(...args),
  };
});

vi.mock("../../hooks/useProtectedPage", () => ({
  useProtectedPage: () => useProtectedPageMock(),
}));

vi.mock("../../components/HelpTip", () => ({
  HelpTip: () => null,
}));

vi.mock("../../components/common/PageScaffold", () => ({
  PageLayout: (props: {
    title: string;
    headerActions?: ReactNode;
    children?: ReactNode;
  }) => (
    <section>
      <h1>{props.title}</h1>
      {props.headerActions}
      {props.children}
    </section>
  ),
  LoadingState: (props: { label?: string }) => (
    <div>Loading {props.label ?? "..."}</div>
  ),
  ErrorState: (props: {
    message: string;
    onRetry?: () => unknown;
    retryLabel?: string;
  }) => (
    <div>
      <div>{props.message}</div>
      {props.onRetry ? (
        <button type="button" onClick={() => void props.onRetry?.()}>
          {props.retryLabel ?? "Retry"}
        </button>
      ) : null}
    </div>
  ),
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

vi.mock("../../workflowNotices", () => ({
  consumeWorkflowNotice: () => null,
}));

function buildDashboardResponse(): RaterDashboardResponse {
  const counts = (completed: number, pending: number, overdue = 0) => ({
    completed,
    pending,
    overdue,
  });
  const selectedBlockId = "block-1";
  return {
    anes_a_intake: {
      completed_case_count: 0,
      is_open: true,
      current_block: null,
      goal_case_count: 250,
      goal_pause_goal_case_count: null,
      message: "Anes-A intake is open.",
      reason: "open",
      resume_allowed: true,
    },
    selected_block_id: selectedBlockId,
    blocks: [
      {
        id: "block-1",
        block_id: "BLOCK-1",
        display_label: "Block 1",
        start_at: "2030-03-03T08:00:00Z",
        end_at: "2030-03-09T07:59:59Z",
        intake_enabled: true,
        is_current_block: true,
        phase: "phase_1_active",
        pending_correction_count: 0,
        counts: {
          A: counts(2, 1),
          B: counts(1, 1),
          C: counts(1, 0),
          D: counts(0, 1),
          total: counts(4, 3),
        },
      },
      {
        id: "block-2",
        block_id: "BLOCK-2",
        display_label: "Block 2",
        start_at: "2030-03-10T08:00:00Z",
        end_at: "2030-03-16T07:59:59Z",
        intake_enabled: false,
        is_current_block: false,
        phase: "phase_2_active",
        pending_correction_count: 0,
        counts: {
          A: counts(1, 0),
          B: counts(2, 0),
          C: counts(0, 1),
          D: counts(1, 0),
          total: counts(4, 1),
        },
      },
    ],
    pending_tasks: [
      {
        task_id: "TASK-A-1001",
        task_uuid: "task-a-1001",
        case_id: "CASE-1001",
        case_uuid: "case-1001",
        case_display_name: "Pat Morgan",
        correction_request_id: null,
        subset_selected: false,
        role: "A",
        status: "task_in_progress",
        task_step: "manual_chart_review",
        workflow_step_id: "workflow-step-a-manual",
        work_kind: "standard",
        workstream_id: "workstream-1",
      },
    ],
    completed_tasks: [],
    overall_totals: {
      A: counts(3, 1),
      B: counts(3, 1),
      C: counts(1, 1),
      D: counts(1, 1),
      total: counts(8, 4),
    },
    personal_goal_progress: {
      roles: [
        {
          workflow_role: "A",
          label: "Anes-A",
          completed_case_count: 2,
          goal_case_count: 20,
          goal_met: false,
          remaining_case_count: 18,
          is_disabled: false,
        },
      ],
      total_completed_case_count: 2,
      total_goal_case_count: 20,
      total_goal_met: false,
      total_remaining_case_count: 18,
    },
  };
}

function withSubsetTask(
  response: RaterDashboardResponse,
): RaterDashboardResponse {
  return {
    ...response,
    pending_tasks: response.pending_tasks.map((task) =>
      task.task_id === "TASK-A-1001"
        ? ({ ...task, subset_selected: true } as typeof task)
        : task,
    ),
  };
}

function withCorrectionTask(
  response: RaterDashboardResponse,
): RaterDashboardResponse {
  return {
    ...response,
    pending_tasks: response.pending_tasks.map((task) =>
      task.task_id === "TASK-A-1001"
        ? ({
            ...task,
            correction_request_id: "correction-request-1",
            work_kind: "rater_correction",
          } as typeof task)
        : task,
    ),
  };
}

function withBlockAnesACount(
  response: RaterDashboardResponse,
  blockId: string,
  completed: number,
  pending: number,
): RaterDashboardResponse {
  return {
    ...response,
    blocks: response.blocks.map((block) =>
      block.id === blockId
        ? {
            ...block,
            counts: {
              ...block.counts,
              A: {
                ...block.counts.A,
                completed,
                pending,
              },
            },
          }
        : block,
    ),
  };
}

function withEmptyBlockOneAndBlockTwoCorrection(
  response: RaterDashboardResponse,
): RaterDashboardResponse {
  return {
    ...response,
    blocks: response.blocks.map((block) => {
      if (block.id === "block-1") {
        return {
          ...block,
          pending_correction_count: 0,
          counts: {
            A: { ...block.counts.A, pending: 0 },
            B: { ...block.counts.B, pending: 0 },
            C: { ...block.counts.C, pending: 0 },
            D: { ...block.counts.D, pending: 0 },
            total: { ...block.counts.total, pending: 0 },
          },
        };
      }
      if (block.id === "block-2") {
        return {
          ...block,
          pending_correction_count: 1,
          counts: {
            ...block.counts,
            C: { ...block.counts.C, pending: 1 },
            total: { ...block.counts.total, pending: 1 },
          },
        };
      }
      return block;
    }),
  };
}

function buildBlockTwoCorrectionTask(): RaterDashboardResponse["pending_tasks"][number] {
  return {
    task_id: "TASK-C-2001",
    task_uuid: "task-c-2001",
    case_id: "CASE-2001",
    case_uuid: "case-2001",
    case_display_name: "Jamie Lee",
    correction_request_id: "correction-request-2001",
    subset_selected: true,
    role: "C",
    status: "task_assigned",
    task_step: "utility_questionnaire",
    workflow_step_id: "workflow-step-c-questionnaire",
    work_kind: "rater_correction",
    workstream_id: "workstream-2",
  };
}

function buildCurrentIntakeBlockContext(
  blockId = "block-1",
  overrides: Partial<NewCaseContextResponse["anes_a_intake"]> = {},
): NewCaseContextResponse {
  return buildNewCaseContextResponse({
    anes_a_intake: {
      completed_case_count: 0,
      is_open: true,
      goal_case_count: 250,
      goal_pause_goal_case_count: null,
      message: "Anes-A intake is open.",
      reason: "open",
      resume_allowed: true,
      current_block: {
        id: blockId,
        block_id: blockId === "block-1" ? "BLOCK-1" : "BLOCK-2",
        display_label: blockId === "block-1" ? "Block 1" : "Block 2",
        start_at:
          blockId === "block-1"
            ? "2030-03-03T08:00:00Z"
            : "2030-03-10T08:00:00Z",
        end_at:
          blockId === "block-1"
            ? "2030-03-09T07:59:59Z"
            : "2030-03-16T07:59:59Z",
        phase: "phase_1_active",
        intake_enabled: true,
      },
      ...overrides,
    },
  });
}

function buildNewCaseContextResponse(
  overrides: Partial<NewCaseContextResponse> = {},
): NewCaseContextResponse {
  return {
    anes_a_intake: {
      completed_case_count: 0,
      is_open: true,
      current_block: null,
      goal_case_count: 250,
      goal_pause_goal_case_count: null,
      message: "Anes-A intake is open.",
      reason: "open",
      resume_allowed: true,
    },
    specialty_counts: {},
    last_anes_a_case_created_at: null,
    last_anes_a_case_created_at_local_display: null,
    show_repeat_anes_a_case_reminder: false,
    ...overrides,
  };
}

function buildQueryClient() {
  return createTestQueryClient();
}

function renderPage(queryClient = buildQueryClient()) {
  return render(
    <QueryClientProvider client={queryClient}>
      <DashboardPage />
    </QueryClientProvider>,
  );
}

function hideBlockTableView() {
  const blockTable = screen.getByTestId("dashboard-blocks-table");
  const tableView = blockTable.closest<HTMLElement>(
    ".dashboard-blocks-table-view",
  );
  if (!tableView) {
    throw new Error("Expected dashboard block table view wrapper");
  }
  tableView.style.display = "none";
}

function hideBlockCardView() {
  screen.getByTestId("dashboard-blocks-card-view").style.display = "none";
}

describe("DashboardPage help drawer", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localBrowserStorage.clear();
    Object.defineProperty(window, "localStorage", {
      configurable: true,
      value: {
        getItem: vi.fn(() => null),
        setItem: vi.fn(),
        removeItem: vi.fn(),
        clear: vi.fn(),
      },
    });
    useProtectedPageMock.mockReturnValue({
      isLoading: false,
      isAuthenticated: true,
      isError: false,
      refetch: authRefetchMock,
      data: { id: "user-1" },
    });
    getNewCaseContextMock.mockResolvedValue(buildNewCaseContextResponse());
    getMyDashboardMock.mockImplementation(
      (requestedBlockId?: string | null) => {
        const base = buildDashboardResponse();
        if (requestedBlockId === "block-2") {
          return Promise.resolve({
            ...base,
            selected_block_id: "block-2",
            pending_tasks: [
              {
                task_id: "TASK-B-2001",
                task_uuid: "task-b-2001",
                case_id: "CASE-2001",
                case_uuid: "case-2001",
                case_display_name: "Jamie Lee",
                subset_selected: false,
                role: "B",
                status: "task_assigned",
                task_step: "plan",
                workflow_step_id: "workflow-step-b-plan",
                workstream_id: "workstream-2",
              },
            ],
            completed_tasks: [
              {
                task_id: "TASK-A-2002",
                task_uuid: "task-a-2002",
                case_id: "CASE-2002",
                case_uuid: "case-2002",
                case_display_name: "Riley Chen",
                subset_selected: true,
                role: "A",
                status: "task_locked",
                task_step: "submitted",
                workflow_step_id: "workflow-step-a-submitted",
                workstream_id: "workstream-2",
              },
            ],
          });
        }
        return Promise.resolve(base);
      },
    );
    deleteCaseMock.mockResolvedValue(undefined);
  });

  it("opens the dashboard help drawer and links to the dashboard tutorial", async () => {
    renderPage();

    const toggle = await screen.findByRole("button", {
      name: "Show Task Dashboard Help",
    });
    expect(toggle).toBeInTheDocument();

    fireEvent.click(toggle);

    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: "Close Task Dashboard Help" }),
      ).toBeInTheDocument();
    });
    expect(screen.getByLabelText("Task Dashboard Help")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Open matching Tutorial section" }),
    ).toHaveAttribute("href", "/tutorial/dashboard?step=dashboard_overview");
    expect(screen.getByText("Dashboard Overview")).toBeInTheDocument();
    expect(screen.getByText("Pending and Completed Tasks")).toBeInTheDocument();
  });

  it("renders a retryable session error when auth verification fails", () => {
    useProtectedPageMock.mockReturnValue({
      data: null,
      isAuthenticated: false,
      isError: true,
      isLoading: false,
      refetch: authRefetchMock,
    });

    renderPage();

    expect(
      screen.getByText("Unable to verify your session."),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(authRefetchMock).toHaveBeenCalledTimes(1);
  });

  it("renders a retryable dashboard error when no data is available", async () => {
    getMyDashboardMock.mockRejectedValue(new Error("Dashboard unavailable"));

    renderPage();

    expect(
      await screen.findByText("Unable to load dashboard."),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    await waitFor(() => {
      expect(getMyDashboardMock).toHaveBeenCalledTimes(2);
    });
  });

  it("keeps rendering stale dashboard data instead of switching to a full-screen error", async () => {
    const queryClient = buildQueryClient();
    queryClient.setQueryData(
      queryKeys.tasks.raterDashboard("user-1", null),
      buildDashboardResponse(),
    );
    getMyDashboardMock.mockRejectedValue(new Error("Dashboard unavailable"));

    renderPage(queryClient);

    expect(await screen.findByText("Pat Morgan")).toBeInTheDocument();
    expect(
      screen.queryByText("Unable to load dashboard."),
    ).not.toBeInTheDocument();
  });

  it("renders subset badges on dashboard tasks", async () => {
    getMyDashboardMock.mockResolvedValue(
      withSubsetTask(buildDashboardResponse()),
    );

    renderPage();

    const taskLink = await screen.findByTestId("assigned-task-A-TASK-A-1001");

    expect(within(taskLink).getByText("Subset Case")).toBeInTheDocument();
    expect(taskLink).toHaveAccessibleName(
      "Pat Morgan · CASE-1001 · In Progress · Manual Chart Review & Plan · Subset Case",
    );
  });

  it("renders correction badges on dashboard tasks", async () => {
    getMyDashboardMock.mockResolvedValue(
      withCorrectionTask(buildDashboardResponse()),
    );

    renderPage();

    const taskLink = await screen.findByTestId("assigned-task-A-TASK-A-1001");

    expect(within(taskLink).getByText("Correction")).toBeInTheDocument();
    expect(taskLink).toHaveAccessibleName(/Correction/);
  });

  it("renders compact task role rails with counts and role-specific empty states", async () => {
    renderPage();

    const pendingAnesAButton = await screen.findByRole("button", {
      name: "Anes-A, 1 pending task",
    });
    expect(pendingAnesAButton).toHaveAttribute("aria-pressed", "true");
    expect(pendingAnesAButton).toHaveAttribute("tabindex", "0");
    expect(
      screen.getByTestId("assigned-task-A-TASK-A-1001"),
    ).toBeInTheDocument();

    const pendingAnesBButton = screen.getByRole("button", {
      name: "Anes-B, 0 pending tasks",
    });
    expect(pendingAnesBButton).toHaveAttribute("aria-pressed", "false");
    expect(pendingAnesBButton).toHaveAttribute("tabindex", "-1");
    fireEvent.click(pendingAnesBButton);

    expect(pendingAnesBButton).toHaveAttribute("aria-pressed", "true");
    expect(pendingAnesBButton).toHaveAttribute("tabindex", "0");
    expect(screen.getByText("No assigned Anes-B tasks.")).toBeInTheDocument();
    expect(
      screen.queryByTestId("assigned-task-A-TASK-A-1001"),
    ).not.toBeInTheDocument();

    expect(
      screen.getByRole("button", { name: "Anes-A, 0 completed tasks" }),
    ).toHaveAttribute("aria-pressed", "true");
    expect(
      screen.getByText("No completed tasks in this block yet."),
    ).toBeInTheDocument();
  });

  it("updates the selected block and preserves overall totals", async () => {
    renderPage();

    expect(
      await screen.findByTestId("dashboard-block-overall-total-row"),
    ).toBeInTheDocument();
    expect(screen.getByTestId("dashboard-block-card-block-1")).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByTestId("dashboard-block-card-block-1")).toHaveAttribute(
      "aria-expanded",
      "true",
    );

    fireEvent.click(screen.getByTestId("dashboard-block-card-block-2"));

    await waitFor(() => {
      expect(getMyDashboardMock).toHaveBeenCalledWith("block-2");
    });
    await waitFor(() => {
      expect(
        screen.getByTestId("dashboard-block-card-block-2"),
      ).toHaveAttribute("aria-pressed", "true");
    });
    expect(window.localStorage.setItem).toHaveBeenCalledWith(
      DASHBOARD_SELECTED_BLOCK_STORAGE_KEY,
      JSON.stringify("block-2"),
    );
    expect(screen.getByTestId("dashboard-block-card-block-2")).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(
      screen.queryByTestId("dashboard-block-card-details-block-1"),
    ).not.toBeInTheDocument();
    expect(
      screen.getByTestId("dashboard-block-card-details-block-2"),
    ).toBeInTheDocument();
    expect(await screen.findByText("Jamie Lee")).toBeInTheDocument();
    expect(screen.getByText("Riley Chen")).toBeInTheDocument();
    const completedSubsetTaskLink = screen.getByRole("link", {
      name: "Riley Chen · CASE-2002 · completed · Anes-A · Subset Case",
    });
    expect(completedSubsetTaskLink).toBeInTheDocument();
    expect(
      Array.from(
        completedSubsetTaskLink.querySelectorAll(
          ".task-dashboard-task-badges .assignment-preview-status-badge",
        ),
      ).map((badge) => badge.textContent),
    ).toEqual(["Subset Case", "Completed"]);
    expect(
      screen.getByTestId("dashboard-block-overall-total-card"),
    ).toBeInTheDocument();
  });

  it("exposes dashboard keyboard navigation metadata on mobile block cards", async () => {
    renderPage();

    const blockOneCard = await screen.findByTestId(
      "dashboard-block-card-block-1",
    );
    const blockTwoCard = screen.getByTestId("dashboard-block-card-block-2");

    expect(blockOneCard).toHaveAttribute("data-dashboard-nav-item", "block");
    expect(blockOneCard).toHaveAttribute(
      "data-dashboard-nav-section",
      "blocks",
    );
    expect(blockOneCard).toHaveAttribute("data-dashboard-nav-index", "0");
    expect(blockOneCard).toHaveAttribute("data-dashboard-nav-selected", "true");

    expect(blockTwoCard).toHaveAttribute("data-dashboard-nav-item", "block");
    expect(blockTwoCard).toHaveAttribute(
      "data-dashboard-nav-section",
      "blocks",
    );
    expect(blockTwoCard).toHaveAttribute("data-dashboard-nav-index", "1");
    expect(blockTwoCard).toHaveAttribute(
      "data-dashboard-nav-selected",
      "false",
    );
  });

  it("starts dashboard keyboard navigation at the selected block before moving to pending tasks", async () => {
    renderPage();

    const pendingTaskLink = await screen.findByTestId(
      "assigned-task-A-TASK-A-1001",
    );
    const pendingAnesAButton = screen.getByRole("button", {
      name: "Anes-A, 1 pending task",
    });
    const pendingAnesBButton = screen.getByRole("button", {
      name: "Anes-B, 0 pending tasks",
    });
    const completedAnesAButton = screen.getByRole("button", {
      name: "Anes-A, 0 completed tasks",
    });
    const blockOneRow = screen.getByTestId("dashboard-block-row-block-1");
    const blockTwoRow = screen.getByTestId("dashboard-block-row-block-2");
    hideBlockCardView();
    const originalGetBoundingClientRect =
      HTMLElement.prototype.getBoundingClientRect;
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
      function (this: HTMLElement) {
        const testId = this.getAttribute("data-testid");
        const rectByTestId: Record<string, DOMRectInit> = {
          "dashboard-block-row-block-1": {
            x: 100,
            y: 100,
            width: 700,
            height: 40,
          },
          "dashboard-block-row-block-2": {
            x: 100,
            y: 155,
            width: 700,
            height: 40,
          },
          "assigned-task-A-TASK-A-1001": {
            x: 100,
            y: 300,
            width: 340,
            height: 48,
          },
        };
        const rect = testId ? rectByTestId[testId] : null;
        if (rect) {
          return DOMRect.fromRect(rect);
        }
        return originalGetBoundingClientRect.call(this);
      },
    );

    expect(pendingTaskLink).toHaveAttribute("tabindex", "-1");
    expect(blockOneRow).toHaveAttribute("tabindex", "0");
    expect(blockTwoRow).toHaveAttribute("tabindex", "-1");

    fireEvent.keyDown(document, { key: "Tab" });

    expect(blockOneRow).toHaveFocus();

    fireEvent.keyDown(blockOneRow, { key: "Tab" });

    expect(pendingAnesAButton).toHaveFocus();

    fireEvent.keyDown(pendingAnesAButton, { key: "Tab" });
    expect(completedAnesAButton).toHaveFocus();

    fireEvent.keyDown(completedAnesAButton, { key: "Tab" });
    const helpHandle = screen.getByRole("button", {
      name: "Show Task Dashboard Help",
    });
    expect(helpHandle).toHaveFocus();

    fireEvent.keyDown(helpHandle, { key: "Tab" });
    await waitFor(() => expect(blockOneRow).toHaveFocus());

    fireEvent.keyDown(blockOneRow, { key: "Tab", shiftKey: true });
    await waitFor(() => expect(helpHandle).toHaveFocus());

    completedAnesAButton.focus();
    fireEvent.keyDown(completedAnesAButton, { key: "Tab", shiftKey: true });
    expect(pendingAnesAButton).toHaveFocus();

    fireEvent.keyDown(pendingAnesAButton, { key: "Tab", shiftKey: true });
    expect(blockOneRow).toHaveFocus();

    pendingTaskLink.focus();

    fireEvent.keyDown(pendingTaskLink, { key: "ArrowLeft" });
    expect(pendingAnesAButton).toHaveFocus();

    fireEvent.keyDown(pendingAnesAButton, { key: "ArrowRight" });
    expect(pendingTaskLink).toHaveFocus();

    pendingTaskLink.focus();
    fireEvent.keyDown(pendingTaskLink, { key: "ArrowRight" });
    expect(pendingTaskLink).toHaveFocus();

    fireEvent.keyDown(pendingTaskLink, { key: "ArrowLeft" });
    expect(pendingAnesAButton).toHaveFocus();

    fireEvent.click(pendingAnesBButton);
    pendingAnesBButton.focus();
    fireEvent.keyDown(pendingAnesBButton, { key: "ArrowRight" });
    expect(pendingAnesBButton).toHaveFocus();

    fireEvent.click(pendingAnesAButton);
    pendingAnesAButton.focus();
    fireEvent.keyDown(pendingAnesAButton, { key: "ArrowUp" });
    expect(blockTwoRow).toHaveFocus();

    pendingTaskLink.focus();
    fireEvent.keyDown(pendingTaskLink, { key: "ArrowUp" });

    expect(blockTwoRow).toHaveFocus();
    expect(blockOneRow).not.toHaveFocus();

    fireEvent.keyDown(blockTwoRow, { key: "Enter" });

    await waitFor(() => {
      expect(getMyDashboardMock).toHaveBeenCalledWith("block-2");
    });
  });

  it("moves between Anes role task lists at task list boundaries", async () => {
    getMyDashboardMock.mockResolvedValue({
      ...buildDashboardResponse(),
      pending_tasks: [],
      completed_tasks: [
        {
          task_id: "TASK-A-4001",
          task_uuid: "task-a-4001",
          case_id: "CASE-4001",
          case_uuid: "case-4001",
          case_display_name: "Riley Chen",
          subset_selected: false,
          role: "A",
          status: "task_locked",
          task_step: "submitted",
          workflow_step_id: "workflow-step-a-submitted",
          workstream_id: "workstream-4",
        },
        {
          task_id: "TASK-B-4002",
          task_uuid: "task-b-4002",
          case_id: "CASE-4002",
          case_uuid: "case-4002",
          case_display_name: "Jamie Lee",
          subset_selected: false,
          role: "B",
          status: "task_locked",
          task_step: "submitted",
          workflow_step_id: "workflow-step-b-submitted",
          workstream_id: "workstream-4",
        },
      ],
    });

    renderPage();

    const anesACompletedTask = await screen.findByRole("link", {
      name: "Riley Chen · CASE-4001 · completed · Anes-A",
    });
    expect(
      screen.getByRole("button", { name: "Anes-A, 1 completed task" }),
    ).toHaveAttribute("aria-pressed", "true");

    fireEvent.keyDown(anesACompletedTask, { key: "ArrowDown" });

    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: "Anes-B, 1 completed task" }),
      ).toHaveAttribute("aria-pressed", "true");
    });
    const anesBCompletedTask = screen.getByRole("link", {
      name: "Jamie Lee · CASE-4002 · completed · Anes-B",
    });
    expect(anesBCompletedTask).toHaveFocus();

    fireEvent.keyDown(anesBCompletedTask, { key: "ArrowUp" });

    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: "Anes-A, 1 completed task" }),
      ).toHaveAttribute("aria-pressed", "true");
    });
    expect(
      screen.getByRole("link", {
        name: "Riley Chen · CASE-4001 · completed · Anes-A",
      }),
    ).toHaveFocus();
  });

  it("moves between pending and completed panels at role and task boundaries", async () => {
    getMyDashboardMock.mockResolvedValue({
      ...buildDashboardResponse(),
      pending_tasks: [
        {
          task_id: "TASK-D-5001",
          task_uuid: "task-d-5001",
          case_id: "CASE-5001",
          case_uuid: "case-5001",
          case_display_name: "Taylor Kim",
          subset_selected: false,
          role: "D",
          status: "task_assigned",
          task_step: "plan",
          workflow_step_id: "workflow-step-d-plan",
          workstream_id: "workstream-5",
        },
      ],
      completed_tasks: [
        {
          task_id: "TASK-A-5002",
          task_uuid: "task-a-5002",
          case_id: "CASE-5002",
          case_uuid: "case-5002",
          case_display_name: "Casey Smith",
          subset_selected: false,
          role: "A",
          status: "task_locked",
          task_step: "submitted",
          workflow_step_id: "workflow-step-a-submitted",
          workstream_id: "workstream-5",
        },
      ],
    });

    renderPage();

    const pendingAnesDButton = await screen.findByRole("button", {
      name: "Anes-D, 1 pending task",
    });
    const pendingAnesDTask = screen.getByRole("link", {
      name: "Taylor Kim · CASE-5001 · Assigned · Plan",
    });
    const completedAnesAButton = screen.getByRole("button", {
      name: "Anes-A, 1 completed task",
    });
    const completedAnesATask = screen.getByRole("link", {
      name: "Casey Smith · CASE-5002 · completed · Anes-A",
    });

    pendingAnesDButton.focus();
    fireEvent.keyDown(pendingAnesDButton, { key: "ArrowDown" });

    expect(completedAnesAButton).toHaveFocus();

    fireEvent.keyDown(completedAnesAButton, { key: "ArrowUp" });
    expect(pendingAnesDButton).toHaveFocus();

    pendingAnesDTask.focus();
    fireEvent.keyDown(pendingAnesDTask, { key: "ArrowDown" });

    await waitFor(() => {
      expect(completedAnesATask).toHaveFocus();
    });

    fireEvent.keyDown(completedAnesATask, { key: "ArrowUp" });

    await waitFor(() => {
      expect(pendingAnesDTask).toHaveFocus();
    });
  });

  it("starts mobile dashboard keyboard navigation at the selected card and reaches pending tasks", async () => {
    renderPage();

    const pendingTaskLink = await screen.findByTestId(
      "assigned-task-A-TASK-A-1001",
    );
    const pendingAnesAButton = screen.getByRole("button", {
      name: "Anes-A, 1 pending task",
    });
    const blockOneRow = screen.getByTestId("dashboard-block-row-block-1");
    const blockOneCard = screen.getByTestId("dashboard-block-card-block-1");
    const blockTwoCard = screen.getByTestId("dashboard-block-card-block-2");
    hideBlockTableView();

    expect(blockOneCard).toHaveAttribute("tabindex", "0");
    expect(blockTwoCard).toHaveAttribute("tabindex", "-1");

    fireEvent.keyDown(document, { key: "Tab" });

    expect(blockOneCard).toHaveFocus();
    expect(blockOneRow).not.toHaveFocus();

    fireEvent.keyDown(blockOneCard, { key: "ArrowDown" });
    expect(blockTwoCard).toHaveFocus();

    fireEvent.keyDown(blockTwoCard, { key: "ArrowDown" });
    expect(pendingAnesAButton).toHaveFocus();

    blockOneCard.focus();
    fireEvent.keyDown(blockOneCard, { key: "Tab" });
    expect(pendingAnesAButton).toHaveFocus();

    fireEvent.keyDown(pendingAnesAButton, { key: "ArrowRight" });
    expect(pendingTaskLink).toHaveFocus();
  });

  it("keeps empty pending task sections in dashboard keyboard navigation", async () => {
    getMyDashboardMock.mockResolvedValue({
      ...buildDashboardResponse(),
      pending_tasks: [],
      completed_tasks: [
        {
          task_id: "TASK-C-3001",
          task_uuid: "task-c-3001",
          case_id: "CASE-3001",
          case_uuid: "case-3001",
          case_display_name: "Alex Park",
          subset_selected: false,
          role: "C",
          status: "task_locked",
          task_step: "submitted",
          workflow_step_id: "workflow-step-c-submitted",
          workstream_id: "workstream-3",
        },
      ],
    });
    renderPage();

    await screen.findByRole("link", {
      name: "Alex Park · CASE-3001 · completed · Anes-C",
    });
    const pendingAnesAButton = screen.getByRole("button", {
      name: "Anes-A, 0 pending tasks",
    });
    const blockOneRow = screen.getByTestId("dashboard-block-row-block-1");
    const blockTwoRow = screen.getByTestId("dashboard-block-row-block-2");
    hideBlockCardView();

    fireEvent.keyDown(document, { key: "Tab" });
    expect(blockOneRow).toHaveFocus();

    fireEvent.keyDown(blockOneRow, { key: "ArrowDown" });
    expect(blockTwoRow).toHaveFocus();

    fireEvent.keyDown(blockTwoRow, { key: "ArrowDown" });
    expect(pendingAnesAButton).toHaveFocus();

    fireEvent.keyDown(pendingAnesAButton, { key: "ArrowUp" });
    expect(blockTwoRow).toHaveFocus();
  });

  it("shows compact block progress with pending chips only on block rows and cards", async () => {
    renderPage();

    const blockRow = await screen.findByTestId("dashboard-block-row-block-1");
    expect(blockRow).toHaveTextContent("2 / 3");
    expect(blockRow).not.toHaveTextContent("67%");
    expect(
      within(blockRow).getByLabelText("3 pending tasks in this block"),
    ).toHaveAttribute("title", "3 pending tasks in this block");
    expect(within(blockRow).getByText("2 / 3")).toHaveAttribute(
      "title",
      "Completed: 2\nAssigned: 3\nCompletion: 67%\nPending: 1\nOverdue: 0",
    );

    const blockCard = screen.getByTestId("dashboard-block-card-block-1");
    expect(
      within(blockCard).getByLabelText("3 pending tasks in this block"),
    ).toHaveTextContent("3");
    expect(blockCard).not.toHaveTextContent("67%");

    expect(
      within(
        screen.getByTestId("dashboard-block-overall-total-row"),
      ).queryByLabelText(/pending .* in this block/),
    ).not.toBeInTheDocument();
    expect(
      within(
        screen.getByTestId("dashboard-block-overall-total-card"),
      ).queryByLabelText(/pending .* in this block/),
    ).not.toBeInTheDocument();
  });

  it("restores the previously selected block after dashboard remount", async () => {
    vi.mocked(window.localStorage.getItem).mockImplementation((key) =>
      key === DASHBOARD_SELECTED_BLOCK_STORAGE_KEY
        ? JSON.stringify("block-2")
        : null,
    );

    renderPage();

    await waitFor(() => {
      expect(getMyDashboardMock).toHaveBeenCalledWith("block-2");
    });
    expect(await screen.findByText("Jamie Lee")).toBeInTheDocument();
    expect(screen.getByTestId("dashboard-block-card-block-2")).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("auto-selects a pending correction block when the persisted selected block has no pending tasks", async () => {
    vi.mocked(window.localStorage.getItem).mockImplementation((key) =>
      key === DASHBOARD_SELECTED_BLOCK_STORAGE_KEY
        ? JSON.stringify("block-1")
        : null,
    );
    getMyDashboardMock.mockImplementation((requestedBlockId?: string | null) => {
      const base = withEmptyBlockOneAndBlockTwoCorrection(
        buildDashboardResponse(),
      );
      if (requestedBlockId === "block-2") {
        return Promise.resolve({
          ...base,
          selected_block_id: "block-2",
          pending_tasks: [buildBlockTwoCorrectionTask()],
        });
      }
      return Promise.resolve({
        ...base,
        selected_block_id: "block-1",
        pending_tasks: [],
      });
    });

    renderPage();

    await waitFor(() => {
      expect(getMyDashboardMock).toHaveBeenCalledWith("block-1");
    });
    await waitFor(() => {
      expect(getMyDashboardMock).toHaveBeenCalledWith("block-2");
    });
    expect(await screen.findByText("Jamie Lee")).toBeInTheDocument();
    expect(screen.getByText("Correction")).toBeInTheDocument();
    expect(screen.getByTestId("dashboard-block-card-block-2")).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(window.localStorage.setItem).toHaveBeenCalledWith(
      DASHBOARD_SELECTED_BLOCK_STORAGE_KEY,
      JSON.stringify("block-2"),
    );
  });

  it("auto-selects a pending correction block when the default selected block has no pending tasks", async () => {
    getMyDashboardMock.mockImplementation((requestedBlockId?: string | null) => {
      const base = withEmptyBlockOneAndBlockTwoCorrection(
        buildDashboardResponse(),
      );
      if (requestedBlockId === "block-2") {
        return Promise.resolve({
          ...base,
          selected_block_id: "block-2",
          pending_tasks: [buildBlockTwoCorrectionTask()],
        });
      }
      return Promise.resolve({
        ...base,
        selected_block_id: "block-1",
        pending_tasks: [],
      });
    });

    renderPage();

    await waitFor(() => {
      expect(getMyDashboardMock).toHaveBeenCalledWith(null);
    });
    await waitFor(() => {
      expect(getMyDashboardMock).toHaveBeenCalledWith("block-2");
    });
    expect(await screen.findByText("Jamie Lee")).toBeInTheDocument();
    expect(screen.getByTestId("dashboard-block-card-block-2")).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("does not auto-select a correction block when the selected block still has pending work", async () => {
    getMyDashboardMock.mockResolvedValue({
      ...withEmptyBlockOneAndBlockTwoCorrection(buildDashboardResponse()),
      blocks: withEmptyBlockOneAndBlockTwoCorrection(
        buildDashboardResponse(),
      ).blocks.map((block) =>
        block.id === "block-1"
          ? {
              ...block,
              counts: {
                ...block.counts,
                A: { ...block.counts.A, pending: 1 },
                total: { ...block.counts.total, pending: 1 },
              },
            }
          : block,
      ),
      selected_block_id: "block-1",
      pending_tasks: buildDashboardResponse().pending_tasks,
    });

    renderPage();

    expect(await screen.findByText("Pat Morgan")).toBeInTheDocument();
    expect(screen.getByTestId("dashboard-block-card-block-1")).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await waitFor(() => {
      expect(getMyDashboardMock).toHaveBeenCalledTimes(1);
    });
    expect(getMyDashboardMock).not.toHaveBeenCalledWith("block-2");
  });

  it("does not override a user-selected empty block with another block's pending correction", async () => {
    vi.mocked(window.localStorage.getItem).mockImplementation((key) =>
      key === DASHBOARD_SELECTED_BLOCK_STORAGE_KEY
        ? JSON.stringify("block-1")
        : null,
    );
    getMyDashboardMock.mockImplementation((requestedBlockId?: string | null) => {
      const base = withEmptyBlockOneAndBlockTwoCorrection(
        buildDashboardResponse(),
      );
      if (requestedBlockId === "block-1") {
        return Promise.resolve({
          ...base,
          selected_block_id: "block-1",
          pending_tasks: [],
        });
      }
      return Promise.resolve({
        ...base,
        selected_block_id: "block-2",
        pending_tasks: [buildBlockTwoCorrectionTask()],
      });
    });

    renderPage();

    await waitFor(() => {
      expect(getMyDashboardMock).toHaveBeenCalledWith("block-2");
    });
    expect(await screen.findByText("Jamie Lee")).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("dashboard-block-card-block-1"));

    await waitFor(() => {
      expect(getMyDashboardMock).toHaveBeenCalledWith("block-1");
    });
    await waitFor(() => {
      expect(screen.getByTestId("dashboard-block-card-block-1")).toHaveAttribute(
        "aria-pressed",
        "true",
      );
    });
    expect(
      screen.getByText("No assigned tasks in this block."),
    ).toBeInTheDocument();
    expect(
      getMyDashboardMock.mock.calls.filter(([blockId]) => blockId === "block-2"),
    ).toHaveLength(1);
  });

  it("shows an Anes-A contribution nudge when the current intake block has no Anes-A contribution", async () => {
    getNewCaseContextMock.mockResolvedValue(
      buildCurrentIntakeBlockContext("block-1"),
    );
    getMyDashboardMock.mockResolvedValue(
      withBlockAnesACount(buildDashboardResponse(), "block-1", 0, 0),
    );

    renderPage();

    expect(
      await screen.findByText(
        "Contribute one of your assigned patient cases to the study!",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByTestId("dashboard-anes-a-nudge-popover"),
    ).toHaveAttribute("aria-label", "Anes-A case contribution reminder");
  });

  it("does not show the Anes-A nudge after any pending Anes-A contribution in the current intake block", async () => {
    getNewCaseContextMock.mockResolvedValue(
      buildCurrentIntakeBlockContext("block-1"),
    );
    getMyDashboardMock.mockResolvedValue(
      withBlockAnesACount(buildDashboardResponse(), "block-1", 0, 1),
    );

    renderPage();

    await screen.findByRole("link", { name: "Create new Anes-A case" });
    await waitFor(() => {
      expect(
        screen.queryByTestId("dashboard-anes-a-nudge-popover"),
      ).not.toBeInTheDocument();
    });
  });

  it("does not show the Anes-A nudge after any completed Anes-A contribution in the current intake block", async () => {
    getNewCaseContextMock.mockResolvedValue(
      buildCurrentIntakeBlockContext("block-1"),
    );
    getMyDashboardMock.mockResolvedValue(
      withBlockAnesACount(buildDashboardResponse(), "block-1", 1, 0),
    );

    renderPage();

    await screen.findByRole("link", { name: "Create new Anes-A case" });
    await waitFor(() => {
      expect(
        screen.queryByTestId("dashboard-anes-a-nudge-popover"),
      ).not.toBeInTheDocument();
    });
  });

  it("uses the current intake block rather than the selected dashboard block for the Anes-A nudge", async () => {
    vi.mocked(window.localStorage.getItem).mockImplementation((key) =>
      key === DASHBOARD_SELECTED_BLOCK_STORAGE_KEY
        ? JSON.stringify("block-2")
        : null,
    );
    getNewCaseContextMock.mockResolvedValue(
      buildCurrentIntakeBlockContext("block-1"),
    );
    getMyDashboardMock.mockResolvedValue({
      ...withBlockAnesACount(
        withBlockAnesACount(buildDashboardResponse(), "block-1", 0, 0),
        "block-2",
        1,
        0,
      ),
      selected_block_id: "block-2",
    });

    renderPage();

    await waitFor(() => {
      expect(getMyDashboardMock).toHaveBeenCalledWith("block-2");
    });
    expect(
      await screen.findByText(
        "Contribute one of your assigned patient cases to the study!",
      ),
    ).toBeInTheDocument();
    expect(screen.getByTestId("dashboard-block-card-block-2")).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("shows the Anes-A nudge even when the overall Anes-A goal is already met", async () => {
    getNewCaseContextMock.mockResolvedValue(
      buildCurrentIntakeBlockContext("block-1"),
    );
    getMyDashboardMock.mockResolvedValue({
      ...withBlockAnesACount(buildDashboardResponse(), "block-1", 0, 0),
      personal_goal_progress: {
        roles: [
          {
            workflow_role: "A",
            label: "Anes-A",
            completed_case_count: 9,
            goal_case_count: 8,
            goal_met: true,
            remaining_case_count: 0,
            is_disabled: false,
          },
        ],
        total_completed_case_count: 9,
        total_goal_case_count: 8,
        total_goal_met: true,
        total_remaining_case_count: 0,
      },
    });

    renderPage();

    expect(
      await screen.findByTestId("dashboard-anes-a-nudge-popover"),
    ).toBeInTheDocument();
  });

  it("persists Anes-A nudge dismissal per user and current intake block", async () => {
    getNewCaseContextMock.mockResolvedValue(
      buildCurrentIntakeBlockContext("block-1"),
    );
    getMyDashboardMock.mockResolvedValue(
      withBlockAnesACount(buildDashboardResponse(), "block-1", 0, 0),
    );

    const { unmount } = renderPage();

    expect(
      await screen.findByTestId("dashboard-anes-a-nudge-popover"),
    ).toBeInTheDocument();
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Dismiss Anes-A case reminder",
      }),
    );

    const dismissalKey =
      "study-app:dashboard:anes-a-nudge-dismissed:user-1:block-1";
    expect(localBrowserStorage.getString(dismissalKey)).toBe("true");
    await waitFor(() => {
      expect(
        screen.queryByTestId("dashboard-anes-a-nudge-popover"),
      ).not.toBeInTheDocument();
    });

    unmount();
    renderPage();

    await screen.findByRole("link", { name: "Create new Anes-A case" });
    await waitFor(() => {
      expect(
        screen.queryByTestId("dashboard-anes-a-nudge-popover"),
      ).not.toBeInTheDocument();
    });
  });

  it("keeps the new-case CTA visible and opens a warning modal when intake is paused", async () => {
    getNewCaseContextMock.mockResolvedValue({
      ...buildNewCaseContextResponse(),
      anes_a_intake: {
        is_open: false,
        current_block: {
          id: "block-12",
          block_id: "BLOCK-12",
          display_label: "Block 12",
          start_at: "2030-03-17T08:00:00Z",
          end_at: "2030-03-24T07:59:59Z",
          phase: "phase_1_active",
          intake_enabled: false,
        },
      },
    } as NewCaseContextResponse);

    renderPage();

    fireEvent.click(
      await screen.findByRole("button", { name: "Create new Anes-A case" }),
    );
    expect(
      screen.queryByTestId("dashboard-anes-a-nudge-popover"),
    ).not.toBeInTheDocument();

    expect(
      await screen.findByRole("dialog", { name: "New Cases Creation Blocked" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Admin has blocked the ability to add new cases to the current block. Please reach out to study admin for questions.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: "Create new Anes-A case" }),
    ).not.toBeInTheDocument();
  });
});
