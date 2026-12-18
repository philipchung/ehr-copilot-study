import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../../../api/client";
import { ToastProvider } from "../../../components/common/ToastProvider";
import { createTestQueryClient } from "../../../test/queryClient";
import { TaskRestrictionsSection } from "./TaskRestrictionsSection";

const createAdminTaskRestrictionMock = vi.fn();
const recomputeAdminAssignmentPlanWorkingDraftMock = vi.fn();
const resolveAdminTaskRestrictionMock = vi.fn();
const mutationContext = {
  mode: "preview" as const,
  block_id: "block-1",
  working_draft: true as const,
  working_draft_id: "draft-1",
  working_draft_token: "draft-token-1",
};

vi.mock("../../../api/admin", async () => {
  const actual = await vi.importActual<typeof import("../../../api/admin")>(
    "../../../api/admin",
  );
  return {
    ...actual,
    createAdminTaskRestriction: (...args: unknown[]) =>
      createAdminTaskRestrictionMock(...args),
    recomputeAdminAssignmentPlanWorkingDraft: (...args: unknown[]) =>
      recomputeAdminAssignmentPlanWorkingDraftMock(...args),
    resolveAdminTaskRestriction: (...args: unknown[]) =>
      resolveAdminTaskRestrictionMock(...args),
  };
});

function renderWithQueryClient(children: ReactNode) {
  return render(
    <ToastProvider>
      <QueryClientProvider client={createTestQueryClient()}>{children}</QueryClientProvider>
    </ToastProvider>,
  );
}

afterEach(() => {
  vi.clearAllMocks();
});

describe("TaskRestrictionsSection", () => {
  it("renders the restriction section collapsed by default without the active restriction ledger", async () => {
    resolveAdminTaskRestrictionMock.mockResolvedValue({
      assignment_plan: { working_draft: { id: "draft-2" } },
      refresh_hint: { affected_case_ids: [], affected_task_ids: ["task-1"] },
    });
    const onPlannerInputMutationCompleted = vi.fn();
    renderWithQueryClient(
      <TaskRestrictionsSection
        detailState={{
          canEditRestrictions: true,
          candidateLabels: [],
          currentRestrictionLabels: ["Taylor Quinn"],
          errorMessage: null,
          isFallback: false,
          isLoading: false,
          restrictionCount: 1,
          retry: vi.fn(),
          taskDetail: {
            activeRestrictionCount: 1,
            activeRestrictions: [
              {
                block_id: "block-1",
                case_uuid: "case-uuid-1",
                created_at: "2026-04-18T18:00:00Z",
                created_by_display_name: "Admin User",
                created_by_user_id: "admin-1",
                id: "restriction-1",
                reason_code: "admin_override",
                reason_note: "Keep blocked",
                resolution_note: "",
                resolved_at: null,
                resolved_by_display_name: null,
                resolved_by_user_id: null,
                restricted_display_name: "Taylor Quinn",
                restricted_user_id: "user-2",
                restricted_username: "tquinn",
                role: "B",
                source: "manual_admin",
                status: "active",
                task_key: "anes_b_evaluation",
              },
            ],
            candidateCount: 2,
            candidateUsers: [
              {
                display_name: "Jordan Patel",
                excluded: false,
                user_id: "user-1",
                username: "jpatel",
              },
              {
                display_name: "Taylor Quinn",
                excluded: false,
                user_id: "user-2",
                username: "tquinn",
              },
            ],
            caseDisplayName: "CASE001 · Example",
            caseId: "CASE001",
            caseUuid: "case-uuid-1",
            currentAssignmentDecisionId: "assignment-1",
            currentAssigneeDisplayName: "Jordan Patel",
            currentAssigneeUserId: "user-1",
            currentWorkArtifactId: "artifact-1",
            label: "Anes-B Evaluation",
            plannedAssigneeDisplayName: null,
            plannedAssigneeUserId: null,
            procedureDate: "2026-04-18",
            procedureName: "Procedure",
            role: "B",
            source: "task_detail",
            status: "assigned",
            surgicalSpecialty: "General Surgery",
            taskId: "task-1",
            taskKey: "anes_b_evaluation",
            taskUuid: "task-uuid-1",
          },
        }}
        mutationContext={mutationContext}
        onPlannerInputMutationCompleted={onPlannerInputMutationCompleted}
      />,
    );

    expect(
      screen.getByRole("button", { name: "Anes-B/C/D Task Restrictions" }),
    ).toBeVisible();
    expect(screen.queryByText("1 Eligible Raters")).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Add restricted rater" })).not.toBeInTheDocument();
    expect(screen.queryByText(/Active restrictions/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/0 Eligible Raters/i)).not.toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: /Active restriction ledger/i }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText("Other · Keep blocked")).not.toBeInTheDocument();
    expect(screen.queryByText(/Search study raters/i)).not.toBeInTheDocument();
    expect(
      screen.queryByText(/Search raters by name or username, then add a restriction explicitly/i),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Anes-B/C/D Task Restrictions" }));
    expect(screen.getByText("1 Eligible Raters")).toBeVisible();
    expect(screen.getByText("Active restrictions")).toBeVisible();
    expect(screen.getByText("Taylor Quinn")).toBeVisible();
    expect(screen.getByText("Other · Keep blocked")).toBeVisible();
    expect(screen.getByRole("button", { name: "Resolve restriction for Taylor Quinn" })).toBeVisible();
    expect(screen.getByRole("combobox", { name: "Add restricted rater" })).toBeVisible();
    expect(screen.getByDisplayValue("-- Add restricted rater --")).toBeVisible();
    expect(screen.getByRole("combobox", { name: "Reason" })).toBeVisible();
    expect(screen.getByDisplayValue("-- Reason --")).toBeVisible();
    expect(
      screen.getByPlaceholderText("Optional: Add detailed reason for this restriction"),
    ).toBeVisible();
    expect(screen.queryByText("Add restricted rater")).not.toBeInTheDocument();
    expect(screen.queryByText("Reason")).not.toBeInTheDocument();
    expect(screen.queryByText("Reason note")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Submit" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Submit" })).toBeDisabled();
    expect(screen.queryByPlaceholderText(/Search by display name/i)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Resolve restriction for Taylor Quinn" }));
    await waitFor(() => {
      expect(resolveAdminTaskRestrictionMock).toHaveBeenCalledWith(
        "task-1",
        "restriction-1",
        "",
        mutationContext,
      );
    });
    expect(resolveAdminTaskRestrictionMock).not.toHaveBeenCalledWith(
      "task-uuid-1",
      expect.anything(),
    );
    await waitFor(() => {
      expect(onPlannerInputMutationCompleted).toHaveBeenCalledTimes(1);
    });
    expect(onPlannerInputMutationCompleted).toHaveBeenCalledWith({
      assignmentPlan: { working_draft: { id: "draft-2" } },
      refreshHint: { affected_case_ids: [], affected_task_ids: ["task-1"] },
    });
    expect(recomputeAdminAssignmentPlanWorkingDraftMock).not.toHaveBeenCalled();
    expect(
      await screen.findByText("Restriction resolved. Assignment suggestions updated."),
    ).toBeVisible();
  });

  it("uses the backend conflict preview release target when releasing and blocking the live evaluator", async () => {
    createAdminTaskRestrictionMock.mockRejectedValueOnce(
      new ApiError(409, "Restriction conflict", {
        conflict_preview: {
          case_id: "CASE001",
          case_uuid: "case-uuid-1",
          choices: ["block_only", "release_and_block"],
          current_assignee_display_name: "Jordan Patel",
          current_assignee_user_id: "user-1",
          current_assignment_decision_id: "raw-assignment-1",
          detail: "The selected rater owns the current live assignment.",
          release_target: {
            assignee_user_id: "user-1",
            assignment_decision_id: "preview-assignment-1",
            authority_key: "preview-authority-1",
            role: "B",
            task_id: "task-1",
            task_uuid: "preview-task-uuid-1",
            task_work_artifact_id: "preview-artifact-1",
          },
          restricted_display_name: "Jordan Patel",
          restricted_user_id: "user-1",
          task_id: "task-1",
          task_key: "anes_b_evaluation",
          task_uuid: "preview-task-uuid-1",
        },
        detail: "Restriction conflict",
      }),
    );
    createAdminTaskRestrictionMock.mockResolvedValueOnce({
      refresh_hint: { affected_case_ids: [], affected_task_ids: ["task-1"] },
    });
    renderWithQueryClient(
      <TaskRestrictionsSection
        detailState={{
          canEditRestrictions: true,
          candidateLabels: [],
          currentRestrictionLabels: [],
          errorMessage: null,
          isFallback: false,
          isLoading: false,
          restrictionCount: 0,
          retry: vi.fn(),
          taskDetail: {
            activeRestrictionCount: 0,
            activeRestrictions: [],
            candidateCount: 1,
            candidateUsers: [
              {
                display_name: "Jordan Patel",
                excluded: false,
                user_id: "user-1",
                username: "jpatel",
              },
            ],
            caseDisplayName: "CASE001 · Example",
            caseId: "CASE001",
            caseUuid: "case-uuid-1",
            currentAssignmentDecisionId: "raw-assignment-1",
            currentAssigneeDisplayName: "Jordan Patel",
            currentAssigneeUserId: "user-1",
            currentWorkArtifactId: "raw-artifact-1",
            label: "Anes-B Evaluation",
            liveLifecycle: {
              release_action: {
                kind: "enabled",
                assignee_user_id: "user-1",
                assignment_decision_id: "lifecycle-assignment-1",
                authority_key: "lifecycle-authority-1",
                role: "B",
                task_id: "task-1",
                task_uuid: "lifecycle-task-uuid-1",
                task_work_artifact_id: "lifecycle-artifact-1",
                reason: null,
                reason_code: null,
              },
              findings: [],
              finding_summary: {
                categories: [],
                primary_code: null,
                status: "none",
              },
            },
            plannedAssigneeDisplayName: null,
            plannedAssigneeUserId: null,
            procedureDate: "2026-04-18",
            procedureName: "Procedure",
            role: "B",
            source: "task_detail",
            status: "assigned",
            surgicalSpecialty: "General Surgery",
            taskId: "task-1",
            taskKey: "anes_b_evaluation",
            taskUuid: "task-uuid-1",
          },
        }}
        mutationContext={mutationContext}
        onPlannerInputMutationCompleted={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Anes-B/C/D Task Restrictions" }));
    expect(screen.getByText("1 Eligible Raters")).toBeVisible();
    const raterSelectors = screen.getAllByRole("combobox", { name: "Add restricted rater" });
    fireEvent.change(raterSelectors[raterSelectors.length - 1], {
      target: { value: "user-1" },
    });
    fireEvent.change(screen.getByRole("combobox", { name: "Reason" }), {
      target: { value: "coverage_decision" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Submit" }));

    await waitFor(() => {
      expect(createAdminTaskRestrictionMock).toHaveBeenCalledTimes(1);
    });
    expect(createAdminTaskRestrictionMock).toHaveBeenNthCalledWith(
      1,
      "task-1",
      {
        restricted_user_id: "user-1",
        reason_note: "",
        reason_code: "coverage_decision",
      },
      mutationContext,
    );

    expect(
      await screen.findByRole("dialog", { name: "Restriction conflict" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Block for future recompute only" }),
    ).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Release live task and block" }));

    await waitFor(() => {
      expect(createAdminTaskRestrictionMock).toHaveBeenCalledTimes(2);
    });
    expect(createAdminTaskRestrictionMock).toHaveBeenNthCalledWith(
      2,
      "task-1",
      expect.objectContaining({
        conflict_resolution: "release_and_block",
        release_target: {
          assignee_user_id: "user-1",
          assignment_decision_id: "preview-assignment-1",
          authority_key: "preview-authority-1",
          role: "B",
          task_id: "task-1",
          task_uuid: "preview-task-uuid-1",
          task_work_artifact_id: "preview-artifact-1",
        },
      }),
      mutationContext,
    );
    expect(createAdminTaskRestrictionMock).not.toHaveBeenNthCalledWith(
      2,
      "task-1",
      expect.objectContaining({
        release_target: expect.objectContaining({
          assignment_decision_id: "lifecycle-assignment-1",
          authority_key: "lifecycle-authority-1",
          task_uuid: "lifecycle-task-uuid-1",
          task_work_artifact_id: "lifecycle-artifact-1",
        }),
      }),
      mutationContext,
    );
  });

  it("resubmits conflict preview conflicts as block-only without a release target", async () => {
    createAdminTaskRestrictionMock.mockRejectedValueOnce(
      new ApiError(409, "Restriction conflict", {
        conflict_preview: {
          case_id: "CASE001",
          case_uuid: "case-uuid-1",
          choices: ["block_only", "release_and_block"],
          current_assignee_display_name: "Jordan Patel",
          current_assignee_user_id: "user-1",
          current_assignment_decision_id: "assignment-1",
          detail: "The selected rater owns the current live assignment.",
          release_target: {
            assignee_user_id: "user-1",
            assignment_decision_id: "preview-assignment-1",
            authority_key: "preview-authority-1",
            role: "B",
            task_id: "task-1",
            task_uuid: "preview-task-uuid-1",
            task_work_artifact_id: "preview-artifact-1",
          },
          restricted_display_name: "Jordan Patel",
          restricted_user_id: "user-1",
          task_id: "task-1",
          task_key: "anes_b_evaluation",
          task_uuid: "preview-task-uuid-1",
        },
        detail: "Restriction conflict",
      }),
    );
    createAdminTaskRestrictionMock.mockResolvedValueOnce({
      refresh_hint: { affected_case_ids: [], affected_task_ids: ["task-1"] },
    });
    renderWithQueryClient(
      <TaskRestrictionsSection
        detailState={{
          canEditRestrictions: true,
          candidateLabels: [],
          currentRestrictionLabels: [],
          errorMessage: null,
          isFallback: false,
          isLoading: false,
          restrictionCount: 0,
          retry: vi.fn(),
          taskDetail: {
            activeRestrictionCount: 0,
            activeRestrictions: [],
            candidateCount: 1,
            candidateUsers: [
              {
                display_name: "Jordan Patel",
                excluded: false,
                user_id: "user-1",
                username: "jpatel",
              },
            ],
            caseDisplayName: "CASE001 · Example",
            caseId: "CASE001",
            caseUuid: "case-uuid-1",
            currentAssignmentDecisionId: "assignment-1",
            currentAssigneeDisplayName: "Jordan Patel",
            currentAssigneeUserId: "user-1",
            currentWorkArtifactId: "artifact-1",
            label: "Anes-B Evaluation",
            liveLifecycle: {
              release_action: {
                kind: "enabled",
                assignee_user_id: "user-1",
                assignment_decision_id: "lifecycle-assignment-1",
                authority_key: "lifecycle-authority-1",
                role: "B",
                task_id: "task-1",
                task_uuid: "lifecycle-task-uuid-1",
                task_work_artifact_id: "lifecycle-artifact-1",
                reason: null,
                reason_code: null,
              },
              findings: [],
              finding_summary: {
                categories: [],
                primary_code: null,
                status: "none",
              },
            },
            plannedAssigneeDisplayName: null,
            plannedAssigneeUserId: null,
            procedureDate: "2026-04-18",
            procedureName: "Procedure",
            role: "B",
            source: "task_detail",
            status: "assigned",
            surgicalSpecialty: "General Surgery",
            taskId: "task-1",
            taskKey: "anes_b_evaluation",
            taskUuid: "task-uuid-1",
          },
        }}
        mutationContext={mutationContext}
        onPlannerInputMutationCompleted={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Anes-B/C/D Task Restrictions" }));
    fireEvent.change(screen.getByRole("combobox", { name: "Add restricted rater" }), {
      target: { value: "user-1" },
    });
    fireEvent.change(screen.getByRole("combobox", { name: "Reason" }), {
      target: { value: "coverage_decision" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Submit" }));

    expect(await screen.findByRole("dialog", { name: "Restriction conflict" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Block for future recompute only" }));

    await waitFor(() => {
      expect(createAdminTaskRestrictionMock).toHaveBeenCalledTimes(2);
    });
    expect(createAdminTaskRestrictionMock).toHaveBeenNthCalledWith(
      2,
      "task-1",
      {
        restricted_user_id: "user-1",
        reason_note: "",
        reason_code: "coverage_decision",
        conflict_resolution: "block_only",
      },
      mutationContext,
    );
    expect(createAdminTaskRestrictionMock.mock.calls[1]?.[1]).not.toHaveProperty(
      "release_target",
    );
  });

  it("disables release-and-block when the conflict preview has no release target", async () => {
    createAdminTaskRestrictionMock.mockRejectedValueOnce(
      new ApiError(409, "Restriction conflict", {
        conflict_preview: {
          case_id: "CASE001",
          case_uuid: "case-uuid-1",
          choices: ["block_only", "release_and_block"],
          current_assignee_display_name: "Jordan Patel",
          current_assignee_user_id: "user-1",
          current_assignment_decision_id: "assignment-1",
          detail: "The selected rater owns the current live assignment.",
          release_target: null,
          restricted_display_name: "Jordan Patel",
          restricted_user_id: "user-1",
          task_id: "task-1",
          task_key: "anes_b_evaluation",
          task_uuid: "task-uuid-1",
        },
        detail: "Restriction conflict",
      }),
    );
    createAdminTaskRestrictionMock.mockResolvedValueOnce({
      refresh_hint: { affected_case_ids: [], affected_task_ids: ["task-1"] },
    });
    renderWithQueryClient(
      <TaskRestrictionsSection
        detailState={{
          canEditRestrictions: true,
          candidateLabels: [],
          currentRestrictionLabels: [],
          errorMessage: null,
          isFallback: false,
          isLoading: false,
          restrictionCount: 0,
          retry: vi.fn(),
          taskDetail: {
            activeRestrictionCount: 0,
            activeRestrictions: [],
            candidateCount: 1,
            candidateUsers: [
              {
                display_name: "Jordan Patel",
                excluded: false,
                user_id: "user-1",
                username: "jpatel",
              },
            ],
            caseDisplayName: "CASE001 · Example",
            caseId: "CASE001",
            caseUuid: "case-uuid-1",
            currentAssignmentDecisionId: "assignment-1",
            currentAssigneeDisplayName: "Jordan Patel",
            currentAssigneeUserId: "user-1",
            currentWorkArtifactId: "artifact-1",
            label: "Anes-B Evaluation",
            plannedAssigneeDisplayName: null,
            plannedAssigneeUserId: null,
            procedureDate: "2026-04-18",
            procedureName: "Procedure",
            role: "B",
            source: "task_detail",
            status: "assigned",
            surgicalSpecialty: "General Surgery",
            taskId: "task-1",
            taskKey: "anes_b_evaluation",
            taskUuid: "task-uuid-1",
          },
        }}
        mutationContext={mutationContext}
        onPlannerInputMutationCompleted={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Anes-B/C/D Task Restrictions" }));
    fireEvent.change(screen.getByRole("combobox", { name: "Add restricted rater" }), {
      target: { value: "user-1" },
    });
    fireEvent.change(screen.getByRole("combobox", { name: "Reason" }), {
      target: { value: "coverage_decision" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Submit" }));

    expect(await screen.findByRole("dialog", { name: "Restriction conflict" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Release live task and block" })).toBeDisabled();
    expect(screen.queryByText(/Releasing the live task preserves/)).not.toBeInTheDocument();
    expect(
      screen.getByText(
        /You can block this evaluator for future recomputes, or cancel without changing restrictions\./,
      ),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Block for future recompute only" }));

    await waitFor(() => {
      expect(createAdminTaskRestrictionMock).toHaveBeenCalledWith(
        "task-1",
        expect.objectContaining({
          conflict_resolution: "block_only",
        }),
        mutationContext,
      );
    });
    expect(createAdminTaskRestrictionMock.mock.calls[1]?.[1]).not.toHaveProperty(
      "release_target",
    );
  });

  it("disables release-and-block when backend choices exclude it even if a release target is present", async () => {
    createAdminTaskRestrictionMock.mockRejectedValueOnce(
      new ApiError(409, "Restriction conflict", {
        conflict_preview: {
          case_id: "CASE001",
          case_uuid: "case-uuid-1",
          choices: ["block_only"],
          current_assignee_display_name: "Jordan Patel",
          current_assignee_user_id: "user-1",
          current_assignment_decision_id: "assignment-1",
          detail: "The selected rater owns the current live assignment.",
          release_target: {
            assignee_user_id: "user-1",
            assignment_decision_id: "preview-assignment-1",
            authority_key: "preview-authority-1",
            role: "B",
            task_id: "task-1",
            task_uuid: "preview-task-uuid-1",
            task_work_artifact_id: "preview-artifact-1",
          },
          restricted_display_name: "Jordan Patel",
          restricted_user_id: "user-1",
          task_id: "task-1",
          task_key: "anes_b_evaluation",
          task_uuid: "preview-task-uuid-1",
        },
        detail: "Restriction conflict",
      }),
    );
    createAdminTaskRestrictionMock.mockResolvedValueOnce({
      refresh_hint: { affected_case_ids: [], affected_task_ids: ["task-1"] },
    });
    renderWithQueryClient(
      <TaskRestrictionsSection
        detailState={{
          canEditRestrictions: true,
          candidateLabels: [],
          currentRestrictionLabels: [],
          errorMessage: null,
          isFallback: false,
          isLoading: false,
          restrictionCount: 0,
          retry: vi.fn(),
          taskDetail: {
            activeRestrictionCount: 0,
            activeRestrictions: [],
            candidateCount: 1,
            candidateUsers: [
              {
                display_name: "Jordan Patel",
                excluded: false,
                user_id: "user-1",
                username: "jpatel",
              },
            ],
            caseDisplayName: "CASE001 · Example",
            caseId: "CASE001",
            caseUuid: "case-uuid-1",
            currentAssignmentDecisionId: "assignment-1",
            currentAssigneeDisplayName: "Jordan Patel",
            currentAssigneeUserId: "user-1",
            currentWorkArtifactId: "artifact-1",
            label: "Anes-B Evaluation",
            plannedAssigneeDisplayName: null,
            plannedAssigneeUserId: null,
            procedureDate: "2026-04-18",
            procedureName: "Procedure",
            role: "B",
            source: "task_detail",
            status: "assigned",
            surgicalSpecialty: "General Surgery",
            taskId: "task-1",
            taskKey: "anes_b_evaluation",
            taskUuid: "task-uuid-1",
          },
        }}
        mutationContext={mutationContext}
        onPlannerInputMutationCompleted={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Anes-B/C/D Task Restrictions" }));
    fireEvent.change(screen.getByRole("combobox", { name: "Add restricted rater" }), {
      target: { value: "user-1" },
    });
    fireEvent.change(screen.getByRole("combobox", { name: "Reason" }), {
      target: { value: "coverage_decision" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Submit" }));

    expect(
      await screen.findByRole("dialog", { name: "Restriction conflict" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Release live task and block" })).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Block for future recompute only" }),
    ).not.toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Block for future recompute only" }));

    await waitFor(() => {
      expect(createAdminTaskRestrictionMock).toHaveBeenCalledTimes(2);
    });
    expect(createAdminTaskRestrictionMock).toHaveBeenNthCalledWith(
      2,
      "task-1",
      {
        restricted_user_id: "user-1",
        reason_note: "",
        reason_code: "coverage_decision",
        conflict_resolution: "block_only",
      },
      mutationContext,
    );
    expect(createAdminTaskRestrictionMock.mock.calls[1]?.[1]).not.toHaveProperty(
      "release_target",
    );
  });

  it("uses the public task id for restriction mutations", async () => {
    createAdminTaskRestrictionMock.mockResolvedValue({
      refresh_hint: { affected_case_ids: [], affected_task_ids: ["task-1"] },
    });
    renderWithQueryClient(
      <TaskRestrictionsSection
        detailState={{
          canEditRestrictions: true,
          candidateLabels: [],
          currentRestrictionLabels: [],
          errorMessage: null,
          isFallback: false,
          isLoading: false,
          restrictionCount: 0,
          retry: vi.fn(),
          taskDetail: {
            activeRestrictionCount: 0,
            activeRestrictions: [],
            candidateCount: 1,
            candidateUsers: [
              {
                display_name: "Taylor Quinn",
                excluded: false,
                user_id: "user-2",
                username: "tquinn",
              },
            ],
            caseDisplayName: "CASE001 · Example",
            caseId: "CASE001",
            caseUuid: "case-uuid-1",
            currentAssignmentDecisionId: null,
            currentAssigneeDisplayName: null,
            currentAssigneeUserId: null,
            currentWorkArtifactId: null,
            label: "Anes-B Evaluation",
            plannedAssigneeDisplayName: null,
            plannedAssigneeUserId: null,
            procedureDate: "2026-04-18",
            procedureName: "Procedure",
            role: "B",
            source: "task_detail",
            status: "assigned",
            surgicalSpecialty: "General Surgery",
            taskId: "public-task-1",
            taskKey: "anes_b_evaluation",
            taskUuid: "internal-task-uuid-1",
          },
        }}
        mutationContext={mutationContext}
        onPlannerInputMutationCompleted={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Anes-B/C/D Task Restrictions" }));
    fireEvent.change(screen.getByRole("combobox", { name: "Add restricted rater" }), {
      target: { value: "user-2" },
    });
    fireEvent.change(screen.getByRole("combobox", { name: "Reason" }), {
      target: { value: "coverage_decision" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Submit" }));

    await waitFor(() => {
      expect(createAdminTaskRestrictionMock).toHaveBeenCalledWith(
        "public-task-1",
        expect.objectContaining({
          restricted_user_id: "user-2",
          reason_code: "coverage_decision",
        }),
        mutationContext,
      );
    });
    expect(createAdminTaskRestrictionMock).not.toHaveBeenCalledWith(
      "internal-task-uuid-1",
      expect.anything(),
    );
  });

  it("passes preview working draft context for restriction mutations", async () => {
    createAdminTaskRestrictionMock.mockResolvedValue({
      refresh_hint: { affected_case_ids: [], affected_task_ids: ["task-1"] },
    });
    renderWithQueryClient(
      <TaskRestrictionsSection
        detailState={{
          canEditRestrictions: true,
          candidateLabels: [],
          currentRestrictionLabels: [],
          errorMessage: null,
          isFallback: false,
          isLoading: false,
          restrictionCount: 0,
          retry: vi.fn(),
          taskDetail: {
            activeRestrictionCount: 0,
            activeRestrictions: [],
            candidateCount: 1,
            candidateUsers: [
              {
                display_name: "Taylor Quinn",
                excluded: false,
                user_id: "user-2",
                username: "tquinn",
              },
            ],
            caseDisplayName: "CASE001 · Example",
            caseId: "CASE001",
            caseUuid: "case-uuid-1",
            currentAssignmentDecisionId: null,
            currentAssigneeDisplayName: null,
            currentAssigneeUserId: null,
            currentWorkArtifactId: null,
            label: "Anes-B Evaluation",
            plannedAssigneeDisplayName: null,
            plannedAssigneeUserId: null,
            procedureDate: "2026-04-18",
            procedureName: "Procedure",
            role: "B",
            source: "task_detail",
            status: "assigned",
            surgicalSpecialty: "General Surgery",
            taskId: "public-task-1",
            taskKey: "anes_b_evaluation",
            taskUuid: "internal-task-uuid-1",
          },
        }}
        mutationContext={mutationContext}
        onPlannerInputMutationCompleted={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Anes-B/C/D Task Restrictions" }));
    fireEvent.change(screen.getByRole("combobox", { name: "Add restricted rater" }), {
      target: { value: "user-2" },
    });
    fireEvent.change(screen.getByRole("combobox", { name: "Reason" }), {
      target: { value: "coverage_decision" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Submit" }));

    await waitFor(() => {
      expect(createAdminTaskRestrictionMock).toHaveBeenCalledWith(
        "public-task-1",
        expect.objectContaining({
          restricted_user_id: "user-2",
          reason_code: "coverage_decision",
        }),
        mutationContext,
      );
    });
  });

  it("renders the restriction ledger only when mutation context is unavailable", () => {
    renderWithQueryClient(
      <TaskRestrictionsSection
        detailState={{
          canEditRestrictions: true,
          candidateLabels: [],
          currentRestrictionLabels: [],
          errorMessage: null,
          isFallback: false,
          isLoading: false,
          restrictionCount: 1,
          retry: vi.fn(),
          taskDetail: {
            activeRestrictionCount: 1,
            activeRestrictions: [
              {
                block_id: "block-1",
                case_uuid: "case-uuid-1",
                created_at: "2026-04-18T18:00:00Z",
                created_by_display_name: "Admin User",
                created_by_user_id: "admin-1",
                id: "restriction-1",
                reason_code: "admin_override",
                reason_note: "Keep blocked",
                resolution_note: "",
                resolved_at: null,
                resolved_by_display_name: null,
                resolved_by_user_id: null,
                restricted_display_name: "Taylor Quinn",
                restricted_user_id: "user-2",
                restricted_username: "tquinn",
                role: "B",
                source: "manual_admin",
                status: "active",
                task_key: "anes_b_evaluation",
              },
            ],
            candidateCount: 1,
            candidateUsers: [
              {
                display_name: "Taylor Quinn",
                excluded: false,
                user_id: "user-2",
                username: "tquinn",
              },
            ],
            caseDisplayName: "CASE001 · Example",
            caseId: "CASE001",
            caseUuid: "case-uuid-1",
            currentAssignmentDecisionId: null,
            currentAssigneeDisplayName: null,
            currentAssigneeUserId: null,
            currentWorkArtifactId: null,
            label: "Anes-B Evaluation",
            plannedAssigneeDisplayName: null,
            plannedAssigneeUserId: null,
            procedureDate: "2026-04-18",
            procedureName: "Procedure",
            role: "B",
            source: "task_detail",
            status: "assigned",
            surgicalSpecialty: "General Surgery",
            taskId: "public-task-1",
            taskKey: "anes_b_evaluation",
            taskUuid: "internal-task-uuid-1",
          },
        }}
        onPlannerInputMutationCompleted={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Anes-B/C/D Task Restrictions" }));

    expect(screen.getByText("Active restrictions")).toBeVisible();
    expect(screen.getByText("Taylor Quinn")).toBeVisible();
    expect(screen.getByText("Other · Keep blocked")).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Resolve restriction for Taylor Quinn" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Add restricted rater" })).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Reason" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Restriction details")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Submit" })).not.toBeInTheDocument();
    expect(createAdminTaskRestrictionMock).not.toHaveBeenCalled();
    expect(resolveAdminTaskRestrictionMock).not.toHaveBeenCalled();
  });
});
