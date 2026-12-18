import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createTestQueryClient } from "../../test/queryClient";
import type { CaseSummary, TaskContextResponse } from "../../api/workflows";
import { CaseWorkflowPage } from "./CaseWorkflowPage";
import { TaskDetailPage } from "./TaskDetailPage";

const mocks = vi.hoisted(() => ({
  caseWorkflowCore: vi.fn(),
  getCase: vi.fn(),
  getTaskContext: vi.fn(),
  navigate: vi.fn(),
  taskDetailCore: vi.fn(),
  useProtectedPage: vi.fn(),
}));

vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => mocks.navigate,
  useParams: (args: { from: string }) =>
    args.from === "/cases/$caseId" ? { caseId: "case-1" } : { taskId: "task-1" },
  useSearch: () => ({}),
}));

vi.mock("../../api/workflows", async () => {
  const actual = await vi.importActual<typeof import("../../api/workflows")>(
    "../../api/workflows",
  );
  return {
    ...actual,
    getCase: (...args: unknown[]) => mocks.getCase(...args),
    getTaskContext: (...args: unknown[]) => mocks.getTaskContext(...args),
  };
});

vi.mock("../../hooks/useProtectedPage", () => ({
  useProtectedPage: () => mocks.useProtectedPage(),
}));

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
  LoadingState: (props: { label?: string }) => (
    <div>Loading {props.label ?? "..."}</div>
  ),
  PageLayout: (props: { title: string; children?: ReactNode }) => (
    <section>
      <h1>{props.title}</h1>
      {props.children}
    </section>
  ),
}));

vi.mock("./components/CaseWorkflowCore", () => ({
  CaseWorkflowCore: (props: unknown) => {
    mocks.caseWorkflowCore(props);
    return <div>Case workflow core</div>;
  },
}));

vi.mock("./components/TaskDetailCore", () => ({
  TaskDetailCore: (props: unknown) => {
    mocks.taskDetailCore(props);
    return <div>Task detail core</div>;
  },
}));

function buildCase(overrides: Partial<CaseSummary> = {}): CaseSummary {
  return {
    accrual_block_id: null,
    anes_a_user_id: "user-a",
    anes_a_workflow_task_id: "task-a",
    anes_a_workflow_task_uuid: "task-a-uuid",
    assignment_block_id: null,
    block_id: null,
    case_display_name: "Alex Patient",
    case_id: "CASE-1",
    case_uuid: "case-1",
    id: "case-db-1",
    index_accrued_at: "2030-03-01T08:00:00Z",
    patient_first_name: "Alex",
    patient_last_name: "Patient",
    patient_mrn: "MRN-1",
    procedure_date: "2030-03-02",
    procedure_name: "Procedure",
    rater_service: "OR",
    status: "case_phase_1_active",
    subset_locked_at: null,
    subset_selected: null,
    surgical_specialty: "General Surgery",
    ...overrides,
  };
}

function buildTaskContext(
  overrides: Partial<TaskContextResponse> = {},
): TaskContextResponse {
  const caseItem = buildCase();
  return {
    assignment_concern: null,
    assignment_history: [],
    case: caseItem,
    case_artifact: {
      chat_ehr_chart_review_raw_text: "",
      chat_ehr_chart_review_structured: {},
      manual_chart_review: null,
      study_prompt_text: "",
    },
    current_work_artifact: null,
    draft: null,
    final_history: [],
    latest_final: null,
    ownership_segments: [],
    ownership_time_seconds: 0,
    source_anes_a_final_id: null,
    source_anes_a_resolution_status: null,
    source_anes_a_submitted_at: null,
    task: {
      assignee_user_id: "user-1",
      case_id: caseItem.case_id,
      case_uuid: caseItem.case_uuid,
      current_assignment_decision_id: null,
      current_correction_request_id: null,
      current_work_artifact_id: null,
      current_work_kind: "standard",
      due_at: null,
      id: "task-db-1",
      ownership_time_seconds: 0,
      role: "B",
      source_anes_a_final_id: null,
      status: "task_in_progress",
      task_id: "TASK-1",
      task_uuid: "task-1",
    },
    workflow: {
      can_edit: true,
      is_admin_view: false,
      is_assignee: true,
      questionnaire_kind: "reviewer",
      reviewer_attestation_required: false,
      reviewer_eligibility_status: null,
      source_panels: [],
      steps: [],
    },
    ...overrides,
  };
}

function renderWithClient(node: ReactNode) {
  return render(
    <QueryClientProvider client={createTestQueryClient()}>
      {node}
    </QueryClientProvider>,
  );
}

describe("workflow pages", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.useProtectedPage.mockReturnValue({
      isAuthenticated: true,
      isError: false,
      isLoading: false,
      refetch: vi.fn(),
    });
  });

  it("renders an unavailable task state instead of TaskDetailCore when the current work artifact is missing", async () => {
    mocks.getTaskContext.mockResolvedValue(buildTaskContext());

    renderWithClient(<TaskDetailPage />);

    expect(await screen.findByText("This task is not currently available.")).toBeInTheDocument();
    expect(mocks.taskDetailCore).not.toHaveBeenCalled();
  });

  it("renders an unavailable Anes-A workflow state instead of CaseWorkflowCore when the current work artifact is missing", async () => {
    mocks.getCase.mockResolvedValue(buildCase());
    mocks.getTaskContext.mockResolvedValue(buildTaskContext({
      task: {
        ...buildTaskContext().task,
        role: "A",
        task_id: "TASK-A",
        task_uuid: "task-a",
      },
    }));

    renderWithClient(<CaseWorkflowPage />);

    expect(
      await screen.findByText("This Anes-A workflow is not currently available."),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(mocks.caseWorkflowCore).not.toHaveBeenCalled();
    });
  });
});
