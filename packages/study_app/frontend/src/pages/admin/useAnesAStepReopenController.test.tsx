import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  previewAnesAStepReopen,
  reopenAnesAStep,
} from "../../api/admin";
import { applyAdminWorkspaceRefreshHint } from "../../api/queryInvalidation";
import { renderWithQueryClient } from "../../test/render";
import type { AnesAStepReopenActionTarget } from "./anesAStepReopenActions";
import { useAnesAStepReopenController } from "./useAnesAStepReopenController";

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
    previewAnesAStepReopen: vi.fn(),
    reopenAnesAStep: vi.fn(),
  };
});

vi.mock("../../api/queryInvalidation", () => ({
  applyAdminWorkspaceRefreshHint: vi.fn(),
}));

vi.mock("../../components/common/ToastProvider", () => ({
  formatActionErrorToast: (
    _action: string,
    error: unknown,
    fallbackMessage: string,
  ) => (error instanceof Error && error.message.trim() ? error.message : fallbackMessage),
  useToast: () => toastMocks,
}));

const previewAnesAStepReopenMock = vi.mocked(previewAnesAStepReopen);
const reopenAnesAStepMock = vi.mocked(reopenAnesAStep);
const applyAdminWorkspaceRefreshHintMock = vi.mocked(
  applyAdminWorkspaceRefreshHint,
);

const controllerTarget: NonNullable<AnesAStepReopenActionTarget> = {
  assigneeDisplayName: "Test Rater A",
  caseDisplayName: "CASE001 · Example",
  caseId: "CASE001",
  currentStep: "utility_questionnaire",
  expectedTaskWorkArtifactId: "artifact-current",
  taskId: "TASK-A-1",
};

const previewResponse = {
  assignee_display_name: "Test Rater A",
  assignee_user_id: "user-1",
  blocking_reasons: [],
  case_id: "CASE001",
  case_uuid: "case-uuid-1",
  current_step: "utility_questionnaire",
  current_step_label: "Utility Questionnaire",
  eligible: true,
  latest_draft_id: "draft-4",
  latest_draft_version: 4,
  preserved_content_summary: [
    "All draft text boxes, structured sections, checkbox/radio answers, raw ChatEHR text, plans, and questionnaire answers are preserved.",
    "Subset selection is not recalculated.",
  ],
  targets: [
    {
      cleared_milestones: [
        "updated_plan_completed",
        "questionnaire_started",
      ],
      label: "Updated Plan",
      target_step: "updated_plan",
    },
    {
      cleared_milestones: [
        "chat_ehr_chart_review_completed",
        "updated_plan_completed",
        "questionnaire_started",
      ],
      label: "ChatEHR Chart Review",
      target_step: "chat_ehr_chart_review",
    },
    {
      cleared_milestones: [
        "manual_chart_review_completed",
        "initial_plan_completed",
        "chat_ehr_chart_review_completed",
        "updated_plan_completed",
        "questionnaire_started",
      ],
      label: "Manual Chart Review & Plan",
      target_step: "manual_chart_review",
    },
  ],
  task_id: "TASK-A-1",
  task_uuid: "task-uuid-1",
  task_work_artifact_id: "artifact-current",
};

const reopenResponse = {
  case_id: "CASE001",
  case_uuid: "case-uuid-1",
  cleared_milestones: [
    "manual_chart_review_completed",
    "initial_plan_completed",
    "chat_ehr_chart_review_completed",
    "updated_plan_completed",
    "questionnaire_started",
  ],
  from_step: "utility_questionnaire",
  new_draft_id: "draft-5",
  new_draft_version: 5,
  previous_draft_version: 4,
  refresh_hint: {
    affected_block_ids: [],
    affected_case_ids: ["CASE001"],
    affected_task_ids: ["TASK-A-1"],
    invalidate_case_lists: true,
    invalidate_planner: false,
    invalidate_task_lists: true,
  },
  status: "reopened",
  target_step: "manual_chart_review",
  task_id: "TASK-A-1",
  task_uuid: "task-uuid-1",
  task_work_artifact_id: "artifact-current",
};

function ControllerProbe(props: {
  target?: NonNullable<AnesAStepReopenActionTarget>;
}) {
  const controller = useAnesAStepReopenController();
  const target = props.target ?? controllerTarget;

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
  props: { target?: NonNullable<AnesAStepReopenActionTarget> } = {},
) {
  return renderWithQueryClient(<ControllerProbe target={props.target} />);
}

function openDialog() {
  fireEvent.click(screen.getByRole("button", { name: "Open controller" }));
}

describe("useAnesAStepReopenController", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    previewAnesAStepReopenMock.mockResolvedValue(previewResponse as never);
    reopenAnesAStepMock.mockResolvedValue(reopenResponse as never);
    applyAdminWorkspaceRefreshHintMock.mockResolvedValue(undefined);
  });

  it("loads preview, exposes all rollback targets, and submits guarded mutation payload", async () => {
    const { queryClient } = renderProbe();

    openDialog();
    expect(
      screen.getByRole("dialog", { name: "Reopen Anes-A Step" }),
    ).toBeInTheDocument();
    await screen.findByText("Utility Questionnaire");

    expect(previewAnesAStepReopenMock).toHaveBeenCalledWith("TASK-A-1", {
      expected_task_work_artifact_id: "artifact-current",
    });

    const targetSelect = screen.getByRole("combobox", {
      name: "Rollback Target",
    });
    expect(targetSelect).toHaveTextContent("Updated Plan");
    expect(targetSelect).toHaveTextContent("ChatEHR Chart Review");
    expect(targetSelect).toHaveTextContent("Manual Chart Review & Plan");

    fireEvent.change(targetSelect, {
      target: { value: "manual_chart_review" },
    });
    expect(screen.getByText(/Clears completion markers:/)).toHaveTextContent(
      "Manual Chart Review",
    );
    expect(screen.getByText(/Clears completion markers:/)).toHaveTextContent(
      "Initial Plan",
    );

    fireEvent.change(screen.getByPlaceholderText("Rollback reason"), {
      target: { value: "  bad ChatEHR template prompt  " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Reopen Step" }));

    await waitFor(() => {
      expect(reopenAnesAStepMock).toHaveBeenCalledWith("TASK-A-1", {
        expected_draft_version: 4,
        expected_task_work_artifact_id: "artifact-current",
        reason: "bad ChatEHR template prompt",
        target_step: "manual_chart_review",
      });
    });
    await waitFor(() => {
      expect(applyAdminWorkspaceRefreshHintMock).toHaveBeenCalledWith(
        queryClient,
        {
          refreshHint: reopenResponse.refresh_hint,
          includeDashboard: true,
        },
      );
    });
    expect(toastMocks.success).toHaveBeenCalledWith("Anes-A step reopened.");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByTestId("current-target")).toHaveTextContent("none");
  });

  it("shows blocking reasons when preview reports the task is ineligible", async () => {
    previewAnesAStepReopenMock.mockResolvedValueOnce({
      ...previewResponse,
      blocking_reasons: ["The rater has an active edit session."],
      eligible: false,
      targets: [],
    } as never);
    renderProbe();

    openDialog();

    expect(
      await screen.findByText("The rater has an active edit session."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Reopen Step" }),
    ).toBeDisabled();
    expect(screen.queryByPlaceholderText("Rollback reason")).not.toBeInTheDocument();
  });

  it("shows preview errors and keeps the dialog open", async () => {
    previewAnesAStepReopenMock.mockRejectedValueOnce(
      new Error("Task work artifact has changed"),
    );
    renderProbe();

    openDialog();

    expect(
      await screen.findByText("Task work artifact has changed"),
    ).toBeInTheDocument();
    expect(toastMocks.error).toHaveBeenCalledWith(
      "Task work artifact has changed",
    );
    expect(screen.getByTestId("current-target")).toHaveTextContent("TASK-A-1");
  });
});
