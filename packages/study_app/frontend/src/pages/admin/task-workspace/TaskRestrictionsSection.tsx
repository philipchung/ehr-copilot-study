import { useEffect, useMemo, useState } from "react";

import { useMutation } from "@tanstack/react-query";

import {
  adminTaskRestrictionConflictPreviewFromError,
  createAdminTaskRestriction,
  isAdminWorkspacePreviewWorkingDraftContext,
  resolveAdminTaskRestriction,
  type AdminTaskRestrictionConflictAction,
  type AdminTaskRestrictionConflictChoice,
  type AdminAssignmentPlan,
  type AdminWorkspaceContextParams,
  type AdminWorkspaceRefreshHint,
  type ReleaseCommandTarget,
  type TaskRestrictionReasonCode,
} from "../../../api/admin";
import { useToast } from "../../../components/common/ToastProvider";
import { ChevronDownIcon, ChevronRightIcon, XCircleIcon } from "../../../components/Icons";
import type { SelectedAdminTaskDetailState } from "./useSelectedAdminTaskDetail";
import { TaskRestrictionConflictModal } from "./TaskRestrictionConflictModal";
import {
  TASK_RESTRICTION_REASON_OPTIONS,
  taskRestrictionReasonLabel,
} from "./TaskRestrictionEditModal";

type AddTarget = {
  choices: AdminTaskRestrictionConflictChoice[];
  reasonCode: TaskRestrictionReasonCode;
  reasonNote: string;
  releaseTarget: ReleaseCommandTarget | null;
  restrictedUserId: string;
} | null;

export function TaskRestrictionsSection(props: {
  defaultOpen?: boolean;
  detailState: SelectedAdminTaskDetailState;
  mutationContext?: AdminWorkspaceContextParams;
  onPlannerInputMutationCompleted: (completion: {
    assignmentPlan?: AdminAssignmentPlan | null;
    refreshHint: AdminWorkspaceRefreshHint;
  }) => Promise<void> | void;
  title?: string;
}) {
  const toast = useToast();
  const taskDetail = props.detailState.taskDetail;
  const canEditRestrictions = props.detailState.canEditRestrictions;
  const mutationContext = isAdminWorkspacePreviewWorkingDraftContext(props.mutationContext)
    ? props.mutationContext
    : null;
  const canMutateRestrictions =
    canEditRestrictions && Boolean(taskDetail?.taskId) && Boolean(mutationContext);
  const [composerOpen, setComposerOpen] = useState(props.defaultOpen ?? false);
  const [selectedUserId, setSelectedUserId] = useState("");
  const [reasonCode, setReasonCode] = useState<TaskRestrictionReasonCode | "">("");
  const [reasonNote, setReasonNote] = useState("");
  const [pendingAddTarget, setPendingAddTarget] = useState<AddTarget>(null);

  const activeRestrictionByUserId = useMemo(
    () =>
      new Map(
        (taskDetail?.activeRestrictions ?? []).map((restriction) => [
          restriction.restricted_user_id,
          restriction,
        ]),
      ),
    [taskDetail?.activeRestrictions],
  );

  const selectedCandidate = useMemo(
    () =>
      taskDetail?.candidateUsers.find((candidate) => candidate.user_id === selectedUserId) ?? null,
    [selectedUserId, taskDetail?.candidateUsers],
  );

  const visibleCandidates = useMemo(
    () =>
      [...(taskDetail?.candidateUsers ?? [])].sort((left, right) => {
        const leftLabel = left.display_name ?? left.username ?? left.user_id;
        const rightLabel = right.display_name ?? right.username ?? right.user_id;
        return leftLabel.localeCompare(rightLabel);
      }),
    [taskDetail?.candidateUsers],
  );
  const eligibleRaterCount = useMemo(
    () =>
      (taskDetail?.candidateUsers ?? []).filter(
        (candidate) => !activeRestrictionByUserId.has(candidate.user_id),
      ).length,
    [activeRestrictionByUserId, taskDetail?.candidateUsers],
  );
  const pendingConflictCandidate = useMemo(
    () =>
      pendingAddTarget
        ? taskDetail?.candidateUsers.find(
            (candidate) => candidate.user_id === pendingAddTarget.restrictedUserId,
          ) ?? null
        : null,
    [pendingAddTarget, taskDetail?.candidateUsers],
  );

  useEffect(() => {
    setComposerOpen(props.defaultOpen ?? false);
    setSelectedUserId("");
    setReasonCode("");
    setReasonNote("");
    setPendingAddTarget(null);
  }, [props.defaultOpen, taskDetail?.caseId, taskDetail?.taskId, taskDetail?.taskKey]);

  const createRestrictionMutation = useMutation({
    mutationFn: (payload: {
      reasonCode: TaskRestrictionReasonCode;
      reasonNote: string;
      restrictedUserId: string;
      conflictAction?: AdminTaskRestrictionConflictAction;
      releaseTarget?: ReleaseCommandTarget | null;
    }) => {
      if (!taskDetail?.taskId) {
        throw new Error("Public task ID is required to mutate restrictions.");
      }
      if (!canMutateRestrictions) {
        throw new Error("Restriction editing is unavailable for this task.");
      }
      if (!mutationContext) {
        throw new Error("Restriction editing requires preview working-draft context.");
      }
      return createAdminTaskRestriction(
        taskDetail.taskId,
        {
          restricted_user_id: payload.restrictedUserId,
          reason_note: payload.reasonNote,
          reason_code: payload.reasonCode,
          ...(payload.conflictAction
            ? { conflict_resolution: payload.conflictAction }
            : {}),
          ...(payload.releaseTarget ? { release_target: payload.releaseTarget } : {}),
        },
        mutationContext,
      );
    },
    onSuccess: async (data) => {
      setPendingAddTarget(null);
      setReasonNote("");
      setReasonCode("");
      setSelectedUserId("");
      await props.onPlannerInputMutationCompleted({
        assignmentPlan: data.assignment_plan,
        refreshHint: data.refresh_hint,
      });
      toast.success("Restriction added. Assignment suggestions updated.");
    },
    onError: (error, variables) => {
      const preview = adminTaskRestrictionConflictPreviewFromError(error);
      if (!preview) {
        return;
      }
      setPendingAddTarget({
        choices: preview.choices,
        restrictedUserId: preview.restricted_user_id,
        reasonCode: variables.reasonCode,
        reasonNote: variables.reasonNote,
        releaseTarget: preview.release_target ?? null,
      });
    },
  });
  const resolveRestrictionMutation = useMutation({
    mutationFn: (restrictionId: string) => {
      if (!taskDetail?.taskId) {
        throw new Error("Public task ID is required to mutate restrictions.");
      }
      if (!canMutateRestrictions) {
        throw new Error("Restriction editing is unavailable for this task.");
      }
      if (!mutationContext) {
        throw new Error("Restriction editing requires preview working-draft context.");
      }
      return resolveAdminTaskRestriction(
        taskDetail.taskId,
        restrictionId,
        "",
        mutationContext,
      );
    },
    onSuccess: async (data) => {
      await props.onPlannerInputMutationCompleted({
        assignmentPlan: data.assignment_plan,
        refreshHint: data.refresh_hint,
      });
      toast.success("Restriction resolved. Assignment suggestions updated.");
    },
  });

  const handleAddRestriction = () => {
    if (!canMutateRestrictions) {
      return;
    }
    if (!selectedCandidate) {
      return;
    }
    if (reasonCode === "") {
      return;
    }
    if (activeRestrictionByUserId.has(selectedCandidate.user_id)) {
      return;
    }
    createRestrictionMutation.mutate({
      reasonCode,
      reasonNote,
      restrictedUserId: selectedCandidate.user_id,
    });
  };

  const handleConflictDecision = (decision: AdminTaskRestrictionConflictAction) => {
    if (!pendingAddTarget) {
      return;
    }
    if (!pendingAddTarget.choices.includes(decision)) {
      return;
    }
    if (
      decision === "release_and_block" &&
      (!pendingAddTarget.releaseTarget ||
        !pendingAddTarget.choices.includes("release_and_block"))
    ) {
      return;
    }
    createRestrictionMutation.mutate({
      restrictedUserId: pendingAddTarget.restrictedUserId,
      reasonCode: pendingAddTarget.reasonCode,
      reasonNote: pendingAddTarget.reasonNote,
      conflictAction: decision,
      releaseTarget:
        decision === "release_and_block" ? pendingAddTarget.releaseTarget : null,
    });
  };

  const canReleaseAndBlockConflict =
    Boolean(pendingAddTarget?.releaseTarget) &&
    Boolean(pendingAddTarget?.choices.includes("release_and_block"));

  return (
    <section className="admin-case-inspector-section admin-task-restriction-section">
      <button
        type="button"
        className="ghost-button admin-task-restriction-toggle"
        aria-label="Anes-B/C/D Task Restrictions"
        aria-expanded={composerOpen}
        onClick={() => setComposerOpen((current) => !current)}
      >
        <span className="admin-task-restriction-toggle-copy">
          <strong>{props.title ?? "Anes-B/C/D Task Restrictions"}</strong>
          {!props.detailState.isLoading &&
          !props.detailState.errorMessage &&
          taskDetail &&
          composerOpen ? (
            <span className="panel-context-label admin-task-restriction-toggle-subtitle">
              {eligibleRaterCount} Eligible Raters
            </span>
          ) : null}
        </span>
        {composerOpen ? (
          <ChevronDownIcon className="admin-task-restriction-toggle-icon" />
        ) : (
          <ChevronRightIcon className="admin-task-restriction-toggle-icon" />
        )}
      </button>
      <div className="field-stack">
        {props.detailState.isLoading ? (
          <span className="panel-context-label">Loading task detail and restrictions...</span>
        ) : null}
        {!props.detailState.isLoading && props.detailState.errorMessage ? (
          <>
            <div className="field-error" role="alert">
              {props.detailState.errorMessage}
            </div>
            <div className="table-actions">
              <button
                type="button"
                className="ghost-button"
                onClick={() => void props.detailState.retry()}
              >
                Retry task details
              </button>
            </div>
          </>
        ) : null}
        {!props.detailState.isLoading && !props.detailState.errorMessage && !taskDetail ? (
          <span className="panel-context-label">
            Select a task to inspect its current restrictions and eligible evaluators.
          </span>
        ) : null}
        {!props.detailState.isLoading &&
        !props.detailState.errorMessage &&
        taskDetail &&
        composerOpen ? (
          <>
            {(taskDetail.activeRestrictions ?? []).length ? (
              <div className="field-stack" aria-label="Active restriction ledger">
                <strong>Active restrictions</strong>
                {(taskDetail.activeRestrictions ?? []).map((restriction) => (
                  <div
                    key={restriction.id}
                    className="admin-task-restriction-row panel-header-row"
                  >
                    <div className="field-stack">
                      <span>
                        {restriction.restricted_display_name ??
                          restriction.restricted_username ??
                          restriction.restricted_user_id}
                      </span>
                      <span className="panel-context-label">
                        {taskRestrictionReasonLabel(restriction.reason_code)}
                        {restriction.reason_note ? ` · ${restriction.reason_note}` : ""}
                      </span>
                    </div>
                    {canMutateRestrictions ? (
                      <button
                        type="button"
                        className="danger-icon-button admin-task-restriction-resolve-button"
                        aria-label={`Resolve restriction for ${
                          restriction.restricted_display_name ??
                          restriction.restricted_username ??
                          restriction.restricted_user_id
                        }`}
                        title="Resolve this active restriction so the rater can be considered again the next time Planner Studio recomputes assignments. This does not immediately assign the rater."
                        disabled={resolveRestrictionMutation.isPending}
                        onClick={() => void resolveRestrictionMutation.mutateAsync(restriction.id)}
                      >
                        <XCircleIcon />
                      </button>
                    ) : null}
                  </div>
                ))}
              </div>
            ) : (
              <span className="panel-context-label">No active restrictions.</span>
            )}
            {canMutateRestrictions ? (
              <div className="admin-task-restriction-editor field-stack">
                <select
                  aria-label="Add restricted rater"
                  className="admin-task-restriction-control"
                  value={selectedUserId}
                  onChange={(event) => setSelectedUserId(event.target.value)}
                >
                  <option value="" disabled>
                    -- Add restricted rater --
                  </option>
                  {visibleCandidates.map((candidate) => {
                    const activeRestriction = activeRestrictionByUserId.get(candidate.user_id);
                    const label = candidate.display_name
                      ? `${candidate.display_name} (${candidate.username})`
                      : candidate.username;
                    const suffix = activeRestriction
                      ? " - Already restricted"
                      : candidate.user_id === taskDetail.currentAssigneeUserId
                        ? " - Current live evaluator"
                        : "";
                    return (
                      <option key={candidate.user_id} value={candidate.user_id}>
                        {label}
                        {suffix}
                      </option>
                    );
                  })}
                </select>
                {selectedCandidate ? (
                  <div className="admin-task-restriction-selected field-stack">
                    <strong>
                      {selectedCandidate.display_name
                        ? selectedCandidate.display_name
                        : selectedCandidate.username}
                    </strong>
                    <span className="panel-context-label">{selectedCandidate.username}</span>
                    <span className="panel-context-label">
                      {activeRestrictionByUserId.has(selectedCandidate.user_id)
                        ? "Already restricted"
                        : selectedCandidate.user_id === taskDetail.currentAssigneeUserId
                          ? "Current live evaluator"
                          : "Eligible for restriction"}
                    </span>
                  </div>
                ) : null}
                <select
                  aria-label="Reason"
                  className="admin-task-restriction-control"
                  value={reasonCode}
                  onChange={(event) =>
                    setReasonCode(event.target.value as TaskRestrictionReasonCode | "")
                  }
                >
                  <option value="" disabled>
                    -- Reason --
                  </option>
                  {TASK_RESTRICTION_REASON_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
                <textarea
                  aria-label="Restriction details"
                  className="admin-task-restriction-control admin-task-restriction-note"
                  rows={3}
                  value={reasonNote}
                  onChange={(event) => setReasonNote(event.target.value)}
                  placeholder="Optional: Add detailed reason for this restriction"
                />
                <div className="table-actions">
                  <button
                    type="button"
                    className="success-button admin-task-restriction-submit"
                    disabled={
                      !selectedCandidate ||
                      reasonCode === "" ||
                      Boolean(activeRestrictionByUserId.get(selectedCandidate.user_id)) ||
                      createRestrictionMutation.isPending
                    }
                    onClick={handleAddRestriction}
                  >
                    {createRestrictionMutation.isPending ? "Submitting..." : "Submit"}
                  </button>
                </div>
                {createRestrictionMutation.isError ? (
                  <div className="field-error" role="alert">
                    {(createRestrictionMutation.error as Error).message}
                  </div>
                ) : null}
              </div>
            ) : null}
          </>
        ) : null}
      </div>
      <TaskRestrictionConflictModal
        candidate={pendingConflictCandidate}
        canReleaseAndBlock={canReleaseAndBlockConflict}
        isOpen={Boolean(pendingAddTarget) && Boolean(pendingConflictCandidate)}
        isPending={createRestrictionMutation.isPending}
        onChoose={(decision) => handleConflictDecision(decision)}
        onClose={() => setPendingAddTarget(null)}
      />
    </section>
  );
}
