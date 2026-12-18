import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { AdminDashboardSummary, BlockSummary } from "../../api/admin";
import { renderWithQueryClient } from "../../test/render";
import {
  createPageScaffoldMock,
  createToastProviderMock,
} from "../../test/uiMocks";
import { AdminDashboardPage } from "./AdminDashboardPage";
import { buildAdminCasesLiveTaskSearch } from "./workspace";

type DashboardSummaryOverrides = Omit<Partial<AdminDashboardSummary>, "anes_a_intake" | "phase_focus"> & {
  anes_a_intake?: GoalAwareIntakeOverrides;
  phase_focus?: Partial<AdminDashboardSummary["phase_focus"]>;
};

type GoalAwareIntakeOverrides = Partial<AdminDashboardSummary["anes_a_intake"]> & {
  completed_case_count?: number;
  goal_case_count?: number;
  goal_pause_goal_case_count?: number | null;
  message?: string;
  reason?: "open" | "no_current_block" | "admin_paused" | "goal_reached" | "awaiting_admin_resume";
  resume_allowed?: boolean;
};

const getAdminDashboardMock = vi.fn();
const getAnesAIntakeControlMock = vi.fn();
const getBlockIntakeHistoryMock = vi.fn();
const listNotificationsMock = vi.fn();
const navigateMock = vi.fn();
const updateAnesAIntakeControlMock = vi.fn();
const useProtectedPageMock = vi.fn();

vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => navigateMock,
}));

vi.mock("../../api/admin", async () => {
  const actual = await vi.importActual<typeof import("../../api/admin")>("../../api/admin");
  return {
    ...actual,
    getBlockIntakeHistory: (...args: unknown[]) => getBlockIntakeHistoryMock(...args),
    getAdminDashboard: (...args: unknown[]) => getAdminDashboardMock(...args),
    getAnesAIntakeControl: (...args: unknown[]) => getAnesAIntakeControlMock(...args),
    listNotifications: (...args: unknown[]) => listNotificationsMock(...args),
    updateAnesAIntakeControl: (...args: unknown[]) => updateAnesAIntakeControlMock(...args),
  };
});

vi.mock("../../hooks/useProtectedPage", () => ({
  useProtectedPage: () => useProtectedPageMock(),
}));

vi.mock("../../components/common/PageScaffold", () => createPageScaffoldMock());

vi.mock("../../components/common/ToastProvider", () => ({
  ...createToastProviderMock(),
  formatActionErrorToast: (_action: string, error: unknown, fallbackMessage: string) =>
    error instanceof Error && error.message.trim() ? error.message : fallbackMessage,
}));

function buildAdminDashboardSummary(
  overrides: DashboardSummaryOverrides = {},
): AdminDashboardSummary {
  const basePhaseFocus: AdminDashboardSummary["phase_focus"] = {
    assignment_preview_block: null,
    assignment_preview_status: {
      blocked_count: 0,
      generated_at: null,
      is_stale: false,
      ready_count: 0,
    },
    current_phase_1_block: null,
    current_phase_1_intake_audit: null,
    future_auto_created_block_intake_default: {
      intake_enabled: true,
    },
    phase_2_focus_block: null,
  };
  const baseSummary: AdminDashboardSummary = {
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
    overview: {},
    operations: {},
    completion: {},
    data_quality: {},
    export_health: {},
    phase_focus: basePhaseFocus,
  };

  return {
    ...baseSummary,
    ...overrides,
    anes_a_intake: {
      ...baseSummary.anes_a_intake,
      ...overrides.anes_a_intake,
    },
    phase_focus: {
      ...basePhaseFocus,
      ...overrides.phase_focus,
    },
  };
}

function buildBlockSummary(overrides: Partial<BlockSummary> = {}): BlockSummary {
  return {
    accepted_version_count: 0,
    block_id: "BLOCK-1",
    close_grace_minutes: 30,
    default_view_mode: "live",
    display_label: "Block 1",
    draft_view_available: false,
    end_at: "2030-03-24T07:59:59Z",
    has_unpublished_accepted_version: false,
    id: "block-1",
    intake_enabled: true,
    latest_accepted_at: null,
    live_admin_action_counts: {
      assignment_concern_escalated: 0,
      needs_reassignment: 0,
      protocol_deviation: 0,
    },
    live_admin_intervention_count: 0,
    live_version_published_at: null,
    live_view_available: true,
    phase: "phase_1_active",
    preview_finalized_case_count: 0,
    preview_generated_at: null,
    preview_is_stale: false,
    preview_source_block_updated_at: null,
    preview_unassignable_count: 0,
    preview_warning_count: 0,
    start_at: "2030-03-17T08:00:00Z",
    ...overrides,
  };
}

function buildAnesAIntakeControl(overrides: {
  anes_a_intake?: GoalAwareIntakeOverrides;
  current_block?: BlockSummary | null;
  future_auto_created_blocks_intake_enabled?: boolean;
  intake_enabled?: boolean;
} = {}) {
  const currentBlock = overrides.current_block ?? overrides.anes_a_intake?.current_block ?? null;
  const intakeEnabled =
    overrides.intake_enabled ??
    currentBlock?.intake_enabled ??
    overrides.future_auto_created_blocks_intake_enabled ??
    true;
  return {
    anes_a_intake: {
      is_open: intakeEnabled,
      current_block: currentBlock,
      ...overrides.anes_a_intake,
    },
    current_block: currentBlock,
    future_auto_created_blocks_intake_enabled:
      overrides.future_auto_created_blocks_intake_enabled ?? intakeEnabled,
    intake_enabled: intakeEnabled,
    runtime_updated_at: "2030-05-01T12:00:00Z",
  };
}

describe("AdminDashboardPage", () => {

  beforeEach(() => {
    vi.resetAllMocks();
    useProtectedPageMock.mockReturnValue({
      data: { id: "admin-1", roles: ["admin"] },
      hasRequiredRole: true,
      isAuthenticated: true,
      isError: false,
      isForbidden: false,
      isLoading: false,
      refetch: vi.fn(),
    });
    getAnesAIntakeControlMock.mockResolvedValue(buildAnesAIntakeControl());
  });

  it("retries all critical page queries from the full-screen error state", async () => {
    getAdminDashboardMock.mockRejectedValue(new Error("Dashboard unavailable"));
    getAnesAIntakeControlMock.mockRejectedValue(new Error("Intake unavailable"));
    listNotificationsMock.mockRejectedValue(new Error("Notifications unavailable"));

    renderWithQueryClient(<AdminDashboardPage />);

    expect(await screen.findByText("Unable to load the admin dashboard.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    await waitFor(() => {
      expect(getAdminDashboardMock).toHaveBeenCalledTimes(2);
      expect(getAnesAIntakeControlMock).toHaveBeenCalledTimes(2);
      expect(listNotificationsMock).toHaveBeenCalledTimes(2);
    });
  });

  it("does not start admin queries while a forbidden redirect is in progress", () => {
    useProtectedPageMock.mockReturnValue({
      data: { id: "rater-1", roles: ["rater"] },
      hasRequiredRole: false,
      isAuthenticated: true,
      isError: false,
      isForbidden: true,
      isLoading: false,
      refetch: vi.fn(),
    });

    renderWithQueryClient(<AdminDashboardPage />);

    expect(getAdminDashboardMock).not.toHaveBeenCalled();
    expect(getAnesAIntakeControlMock).not.toHaveBeenCalled();
    expect(listNotificationsMock).not.toHaveBeenCalled();
  });

  it("shows the Anes-A intake status banner when intake is paused", async () => {
    const currentBlock = buildBlockSummary({
      id: "block-12",
      block_id: "BLOCK-12",
      display_label: "Block 12",
      start_at: "2030-03-17T08:00:00Z",
      end_at: "2030-03-24T07:59:59Z",
      phase: "phase_1_active",
      intake_enabled: false,
    });
    getAdminDashboardMock.mockResolvedValue(
      buildAdminDashboardSummary({
        anes_a_intake: {
          is_open: false,
          current_block: currentBlock,
        },
      }),
    );
    getAnesAIntakeControlMock.mockResolvedValue(
      buildAnesAIntakeControl({
        anes_a_intake: {
          is_open: false,
          current_block: currentBlock,
        },
        current_block: currentBlock,
        future_auto_created_blocks_intake_enabled: true,
        intake_enabled: true,
      }),
    );
    listNotificationsMock.mockResolvedValue([]);

    renderWithQueryClient(<AdminDashboardPage />);

    expect((await screen.findAllByText("Anes-A intake paused")).length).toBeGreaterThan(0);
    expect(screen.getByText("Current Block")).toBeInTheDocument();
    expect(screen.getByText("Intake paused")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Open Anes-A Intake" }).length).toBeGreaterThan(0);
    expect(screen.getAllByText("Block 12").length).toBeGreaterThan(0);
  });

  it("shows goal progress and prevents resume until the Component 1 goal increases", async () => {
    const currentBlock = buildBlockSummary({
      display_label: "Block 12",
      intake_enabled: true,
    });
    getAdminDashboardMock.mockResolvedValue(buildAdminDashboardSummary());
    getAnesAIntakeControlMock.mockResolvedValue(
      buildAnesAIntakeControl({
        anes_a_intake: {
          is_open: false,
          current_block: currentBlock,
          reason: "goal_reached",
          completed_case_count: 250,
          goal_case_count: 250,
          goal_pause_goal_case_count: 250,
          resume_allowed: false,
          message: "The Anes-A accrual goal has been reached.",
        },
        current_block: currentBlock,
        intake_enabled: true,
      }),
    );
    listNotificationsMock.mockResolvedValue([]);

    renderWithQueryClient(<AdminDashboardPage />);

    expect(await screen.findByText("Completed / goal: 250 / 250")).toBeInTheDocument();
    expect(screen.getByText("Reason: Accrual goal reached")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Anes-A intake cannot resume while completed cases meet or exceed the goal. Increase the Component 1 goal first.",
      ),
    ).toBeInTheDocument();
    const resumeButtons = screen.getAllByRole("button", { name: "Resume Anes-A Intake" });
    expect(resumeButtons).toHaveLength(2);
    resumeButtons.forEach((button) => expect(button).toBeDisabled());
  });

  it("makes explicit resume available after the goal increases", async () => {
    const currentBlock = buildBlockSummary({
      display_label: "Block 12",
      intake_enabled: true,
    });
    getAdminDashboardMock.mockResolvedValue(buildAdminDashboardSummary());
    getAnesAIntakeControlMock.mockResolvedValue(
      buildAnesAIntakeControl({
        anes_a_intake: {
          is_open: false,
          current_block: currentBlock,
          reason: "awaiting_admin_resume",
          completed_case_count: 250,
          goal_case_count: 300,
          goal_pause_goal_case_count: 250,
          resume_allowed: true,
          message: "The goal increased after intake paused.",
        },
        current_block: currentBlock,
        intake_enabled: true,
      }),
    );
    listNotificationsMock.mockResolvedValue([]);

    renderWithQueryClient(<AdminDashboardPage />);

    expect(await screen.findByText("Completed / goal: 250 / 300")).toBeInTheDocument();
    expect(screen.getByText("Reason: Awaiting admin resume")).toBeInTheDocument();
    expect(
      screen.getByText(
        "The Component 1 goal was increased, but intake did not reopen automatically. An admin must resume intake.",
      ),
    ).toBeInTheDocument();
    const resumeButtons = screen.getAllByRole("button", { name: "Resume Anes-A Intake" });
    resumeButtons.forEach((button) => expect(button).toBeEnabled());

    fireEvent.click(resumeButtons[0]);
    expect(
      screen.getByRole("dialog", { name: /Resume Anes-A Intake/ }),
    ).toBeInTheDocument();
  });

  it("explains that a dropped count does not replace the required goal increase", async () => {
    const currentBlock = buildBlockSummary({ intake_enabled: true });
    getAdminDashboardMock.mockResolvedValue(buildAdminDashboardSummary());
    getAnesAIntakeControlMock.mockResolvedValue(
      buildAnesAIntakeControl({
        anes_a_intake: {
          is_open: false,
          current_block: currentBlock,
          reason: "awaiting_admin_resume",
          completed_case_count: 0,
          goal_case_count: 250,
          goal_pause_goal_case_count: 250,
          resume_allowed: false,
          message: "The completed count dropped after intake paused.",
        },
        current_block: currentBlock,
        intake_enabled: true,
      }),
    );
    listNotificationsMock.mockResolvedValue([]);

    renderWithQueryClient(<AdminDashboardPage />);

    expect(
      await screen.findByText(
        "Anes-A intake paused at a goal of 250. Increase the Component 1 goal above 250 before resuming.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(/completed cases meet or exceed the goal/i),
    ).not.toBeInTheDocument();
  });

  it("shows a goal pause even when there is no current intake block", async () => {
    getAdminDashboardMock.mockResolvedValue(buildAdminDashboardSummary());
    getAnesAIntakeControlMock.mockResolvedValue(
      buildAnesAIntakeControl({
        anes_a_intake: {
          is_open: false,
          current_block: null,
          reason: "goal_reached",
          completed_case_count: 250,
          goal_case_count: 250,
          goal_pause_goal_case_count: 250,
          resume_allowed: false,
          message: "The Anes-A accrual goal has been reached.",
        },
        current_block: null,
        future_auto_created_blocks_intake_enabled: true,
        intake_enabled: true,
      }),
    );
    listNotificationsMock.mockResolvedValue([]);

    renderWithQueryClient(<AdminDashboardPage />);

    expect(await screen.findByText("No current block")).toBeInTheDocument();
    expect(screen.getByText("Reason: Accrual goal reached")).toBeInTheDocument();
    screen
      .getAllByRole("button", { name: "Resume Anes-A Intake" })
      .forEach((button) => expect(button).toBeDisabled());
  });

  it("shows the study-wide intake default copy without an operations settings deep link", async () => {
    getAdminDashboardMock.mockResolvedValue(
      buildAdminDashboardSummary({
        phase_focus: {
          assignment_preview_block: null,
          assignment_preview_status: {
            blocked_count: 0,
            generated_at: null,
            is_stale: false,
            ready_count: 0,
          },
          current_phase_1_block: null,
          current_phase_1_intake_audit: null,
          future_auto_created_block_intake_default: {
            intake_enabled: false,
          },
          phase_2_focus_block: null,
        },
      }),
    );
    getAnesAIntakeControlMock.mockResolvedValue(
      buildAnesAIntakeControl({
        future_auto_created_blocks_intake_enabled: false,
        intake_enabled: false,
      }),
    );
    listNotificationsMock.mockResolvedValue([]);

    renderWithQueryClient(<AdminDashboardPage />);

    expect(await screen.findByText("Current Block")).toBeInTheDocument();
    expect(
      screen.getByText("This control also sets the default for future auto-created blocks."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Intake defaults" })).not.toBeInTheDocument();
  });

  it("opens the intake modal from the current block card and submits the shared intake action", async () => {
    getAdminDashboardMock.mockResolvedValue(
      buildAdminDashboardSummary({
        phase_focus: {
          current_phase_1_block: buildBlockSummary({
            id: "block-12",
            block_id: "BLOCK-12",
            display_label: "Block 12",
            start_at: "2030-03-17T08:00:00Z",
            end_at: "2030-03-24T07:59:59Z",
            phase: "phase_1_active",
            intake_enabled: true,
          }),
        },
      }),
    );
    getAnesAIntakeControlMock.mockResolvedValue(
      buildAnesAIntakeControl({
        current_block: buildBlockSummary({
          id: "block-12",
          block_id: "BLOCK-12",
          display_label: "Block 12",
          start_at: "2030-03-17T08:00:00Z",
          end_at: "2030-03-24T07:59:59Z",
          phase: "phase_1_active",
          intake_enabled: true,
        }),
        intake_enabled: true,
      }),
    );
    listNotificationsMock.mockResolvedValue([]);
    updateAnesAIntakeControlMock.mockResolvedValue({
      anes_a_intake: {
        is_open: false,
        current_block: null,
      },
      current_block: null,
      future_auto_created_blocks_intake_enabled: false,
      intake_enabled: false,
      runtime_updated_at: "2030-05-01T12:00:00Z",
    });

    renderWithQueryClient(<AdminDashboardPage />);

    fireEvent.click(await screen.findByRole("button", { name: "Pause Anes-A Intake" }));
    fireEvent.change(screen.getByRole("textbox"), {
      target: { value: "Close Anes-A intake after enrollment target reached." },
    });
    fireEvent.click(screen.getAllByRole("button", { name: "Pause Anes-A Intake" })[1]);

    await waitFor(() => {
      expect(updateAnesAIntakeControlMock).toHaveBeenCalledWith({
        intake_enabled: false,
        reason: "Close Anes-A intake after enrollment target reached.",
      });
    });
  });

  it("pauses the study-wide future intake default when no current block exists", async () => {
    const staleDashboardBlock = buildBlockSummary({
      id: "stale-block",
      block_id: "STALE-BLOCK",
      display_label: "Stale Block",
      intake_enabled: false,
    });
    getAdminDashboardMock.mockResolvedValue(
      buildAdminDashboardSummary({
        anes_a_intake: {
          is_open: true,
          current_block: null,
        },
        phase_focus: {
          current_phase_1_block: staleDashboardBlock,
          future_auto_created_block_intake_default: {
            intake_enabled: true,
          },
        },
      }),
    );
    getAnesAIntakeControlMock.mockResolvedValue(
      buildAnesAIntakeControl({
        anes_a_intake: {
          is_open: false,
          current_block: null,
        },
        current_block: null,
        future_auto_created_blocks_intake_enabled: true,
        intake_enabled: true,
      }),
    );
    listNotificationsMock.mockResolvedValue([]);
    updateAnesAIntakeControlMock.mockResolvedValue({
      anes_a_intake: {
        is_open: false,
        current_block: null,
      },
      current_block: null,
      future_auto_created_blocks_intake_enabled: false,
      intake_enabled: false,
      runtime_updated_at: "2030-05-01T12:00:00Z",
    });

    renderWithQueryClient(<AdminDashboardPage />);

    expect(await screen.findByText("No current block")).toBeInTheDocument();
    expect(screen.queryByText("Stale Block")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open Cases" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "View Intake History" })).toBeDisabled();

    fireEvent.click(await screen.findByRole("button", { name: "Pause Anes-A Intake" }));
    fireEvent.change(screen.getByRole("textbox"), {
      target: { value: "Pause intake until the next study window is confirmed." },
    });
    fireEvent.click(screen.getAllByRole("button", { name: "Pause Anes-A Intake" })[1]);

    await waitFor(() => {
      expect(updateAnesAIntakeControlMock).toHaveBeenCalledWith({
        intake_enabled: false,
        reason: "Pause intake until the next study window is confirmed.",
      });
    });
  });

  it("shows intake history from the current block card", async () => {
    const currentBlock = buildBlockSummary({
      id: "block-12",
      block_id: "BLOCK-12",
      display_label: "Block 12",
      start_at: "2030-03-17T08:00:00Z",
      end_at: "2030-03-24T07:59:59Z",
      phase: "phase_1_active",
      intake_enabled: false,
    });
    getAdminDashboardMock.mockResolvedValue(
      buildAdminDashboardSummary({
        phase_focus: {
          current_phase_1_block: currentBlock,
        },
      }),
    );
    getAnesAIntakeControlMock.mockResolvedValue(
      buildAnesAIntakeControl({
        current_block: currentBlock,
        intake_enabled: false,
      }),
    );
    listNotificationsMock.mockResolvedValue([]);
    getBlockIntakeHistoryMock.mockResolvedValue({
      block: {
        id: "block-12",
        block_id: "BLOCK-12",
        display_label: "Block 12",
      },
      items: [
        {
          id: "evt-1",
          occurred_at: "2030-03-24T08:00:00Z",
          event_type: "BLOCK_INTAKE_CLOSED",
          intake_enabled: false,
          source: "admin_action",
          reason: "Paused after enrollment target reached.",
          actor_display_name: "Admin User",
        },
      ],
    });

    renderWithQueryClient(<AdminDashboardPage />);

    fireEvent.click(await screen.findByRole("button", { name: "View Intake History" }));

    await waitFor(() => {
      expect(getBlockIntakeHistoryMock).toHaveBeenCalledWith("block-12");
    });
    expect(await screen.findByText("Paused after enrollment target reached.")).toBeInTheDocument();
    expect(screen.getByText("Admin User")).toBeInTheDocument();
  });

  it("shows the command-center IA and preserves key navigation", async () => {
    getAdminDashboardMock.mockResolvedValue(
      buildAdminDashboardSummary({
        overview: {
          completed_cases: 12,
          assignment_concern_escalated_cases: 3,
          needs_admin_action_cases: 4,
          needs_reassignment_cases: 2,
          open_tasks: 14,
          overdue_escalations: 1,
          overdue_warnings: 5,
          phase_2_active_cases: 7,
          protocol_deviation_cases: 1,
          unread_notifications: 6,
        },
        operations: {
          active_notifications: 6,
          correction_count: 1,
          published_assignments: 9,
          released_assignments: 4,
          tracked_blocks: 3,
        },
        completion: {
          median_turnaround_days: 0.5,
        },
        data_quality: {
          parser_fallback_cases: 2,
        },
        export_health: {
          failed_runs: 1,
        },
      }),
    );
    listNotificationsMock.mockResolvedValue([]);

    renderWithQueryClient(<AdminDashboardPage />);

    expect(await screen.findByText("Daily Operations Command Center")).toBeInTheDocument();
    expect(screen.getByLabelText("Headline KPIs")).toBeInTheDocument();
    expect(screen.getByText("Flow board")).toBeInTheDocument();
    expect(screen.getByText("Phase 1 intake to Phase 2 active")).toBeInTheDocument();
    expect(screen.getByText("Risk panel")).toBeInTheDocument();
    expect(screen.getByText("Progress and throughput")).toBeInTheDocument();
    expect(screen.getByText("Operational health")).toBeInTheDocument();
    expect(screen.getByText("Workflow Ops")).toBeInTheDocument();
    expect(screen.queryByText("System Health")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Review Admin Queue" }));
    expect(navigateMock).toHaveBeenCalledWith({
      to: "/admin/cases",
      search: buildAdminCasesLiveTaskSearch({
        blockScope: { kind: "all" },
        admin_queue: "yes",
        page: 1,
      }),
    });

    fireEvent.click(screen.getByRole("button", { name: /Protocol deviations/ }));
    expect(navigateMock).toHaveBeenCalledWith({
      to: "/admin/cases",
      search: buildAdminCasesLiveTaskSearch({
        blockScope: { kind: "all" },
        admin_queue: "yes",
        admin_action: "protocol_deviation",
        page: 1,
      }),
    });
  });
});
