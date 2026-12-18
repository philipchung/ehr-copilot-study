import { useEffect, useMemo, useState } from "react";
import { Link } from "@tanstack/react-router";

import type {
  ActiveRaterOption,
  AdminTaskRestrictionSummary,
  AdminWorkspaceExposureActionAvailability,
  AdminWorkspaceExposureBlockedEvaluator,
  AdminWorkspaceAdditionalRestrictionBlockedEvaluator,
  AdminWorkspaceCaseDetail,
  AdminWorkspaceContextParams,
  AdminWorkspaceTaskDetail,
  AssignmentSummary,
  CaseParticipantsResponse,
} from "../../../api/admin";
import { AdminLifecycleChip } from "../../../components/admin/AdminLifecycleChip";
import { Modal } from "../../../components/common/Modal";
import {
  ErrorState,
  FieldLabel,
  InlineHelpLabel,
  LoadingState,
} from "../../../components/common/PageScaffold";
import { XCircleIcon } from "../../../components/Icons";
import { PROTOCOL_DEVIATION_HELP } from "../../../lifecycleHelp";
import { formatDateTimeLabel, humanizeCaseStatus, roleLabel } from "../../../pageUtils";
import { buildWorkflowSearch } from "../../../workflowRouting";
import { AssignmentHistoryPanel } from "../components/AssignmentHistoryPanel";
import type { AdminCasesSearch } from "../workspace";
import {
  adminAssignmentAttentionTone,
  buildAdminReturnHref,
  buildAdminTaskStatusBadge,
  buildAdminTaskStepBadge,
} from "../adminPageHelpers";
import { normalizeSelectedAdminTaskDetail } from "./selectedTaskDetailModel";
import type { SelectedAdminTaskDetailState } from "./useSelectedAdminTaskDetail";
import { TaskRestrictionsSection } from "./TaskRestrictionsSection";
import type { PlannerInputMutationCompletion } from "./useAdminTaskWorkspaceMutations";
import type {
  AssignmentControlsTarget,
  ConcernResolutionTarget,
  ParticipantRemovalTarget,
  SecondaryRole,
} from "./taskWorkspaceTypes";

const IMPACTED_TASKS_PANEL_HELP =
  "Shows the Anes-B/C/D tasks on this case that may be affected by Anes-A anesthetists, reviewer eligibility concerns, restrictions, or protocol-deviation state.";

const OPEN_CONCERNS_PANEL_HELP =
  "Shows active reviewer eligibility concerns for this case, such as a reviewer reporting possible prior patient care and needing admin resolution.";

const EXPOSURE_BLOCKS_PANEL_HELP =
  "Shows reviewers blocked by case-level reviewer exposure evidence. Admin override actions can start a blank reassignment while preserving old work or reconnect the reviewer to preserved prior work.";

type AsyncMutation<TArgs> = {
  error: unknown;
  isError: boolean;
  isPending: boolean;
  mutateAsync: (args: TArgs) => Promise<unknown>;
  reset?: () => void;
};

type QueryState = {
  errorMessage: string | null;
  isError: boolean;
  isFetching: boolean;
  isLoading: boolean;
  retry: () => void | Promise<void>;
};

export type ExposureOverrideTarget = {
  action: "fresh_assignment" | "reinstate_prior_work";
  caseId: string;
  reviewerUserId: string;
  reviewerDisplayName: string;
};

function restrictionBlockedEvaluatorReasonLabel(reasonCode: string | null | undefined) {
  switch (reasonCode) {
    case "coverage_decision":
      return "Insufficient expertise";
    case "prior_care_relationship":
      return "Prior care";
    case "assignment_concern_conflict":
      return "Assignment concern";
    case "admin_override":
      return "Other";
    case "other":
      return "Other";
    default:
      return reasonCode ? humanizeCaseStatus(reasonCode) : "Restriction";
  }
}

function restrictionBlockedEvaluatorTone(reasonCode: string | null | undefined) {
  switch (reasonCode) {
    case "coverage_decision":
      return "status-unassigned";
    case "prior_care_relationship":
    case "assignment_concern_conflict":
      return "status-danger";
    default:
      return "status-not-applicable";
  }
}

function exposureReviewerLabel(blockedEvaluator: AdminWorkspaceExposureBlockedEvaluator) {
  return (
    blockedEvaluator.evaluator_display_name ??
    blockedEvaluator.evaluator_username ??
    blockedEvaluator.reviewer_display_name ??
    blockedEvaluator.reviewer_username ??
    blockedEvaluator.evaluator_user_id ??
    blockedEvaluator.reviewer_user_id ??
    "Reviewer"
  );
}

function exposureReviewerUserId(blockedEvaluator: AdminWorkspaceExposureBlockedEvaluator) {
  return blockedEvaluator.evaluator_user_id ?? blockedEvaluator.reviewer_user_id ?? "";
}

function exposureActionAvailability(
  blockedEvaluator: AdminWorkspaceExposureBlockedEvaluator,
  action: ExposureOverrideTarget["action"],
): AdminWorkspaceExposureActionAvailability | null {
  if (action === "fresh_assignment") {
    return (
      blockedEvaluator.fresh_assignment_action ??
      blockedEvaluator.actions?.fresh_assignment ??
      null
    );
  }
  return (
    blockedEvaluator.reinstate_prior_work_action ??
    blockedEvaluator.actions?.reinstate_prior_work ??
    null
  );
}

function exposureActionDisabledReason(
  action: AdminWorkspaceExposureActionAvailability | null,
) {
  if (!action) {
    return "Backend action availability is not present for this reviewer.";
  }
  if (action.available) {
    return null;
  }
  return action.disabled_reason ?? action.reason ?? "Action is unavailable.";
}

function exposureDetailLabel(value: unknown) {
  if (typeof value === "string") {
    return value;
  }
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return null;
  }
  const record = value as Record<string, unknown>;
  const label =
    record.label ??
    record.title ??
    record.source ??
    record.source_label ??
    record.reason ??
    record.reason_code ??
    record.detail;
  const workStateLabel =
    typeof record.work_state_label === "string" && record.work_state_label.trim()
      ? record.work_state_label
      : null;
  if (typeof label === "string" && label.trim()) {
    return workStateLabel ? `${label} (${workStateLabel})` : label;
  }
  const taskLabel = typeof record.task_key === "string" ? record.task_key : null;
  const occurredAt = typeof record.occurred_at === "string" ? record.occurred_at : null;
  if (taskLabel && occurredAt) {
    const detailLabel = `${humanizeCaseStatus(taskLabel)} · ${formatDateTimeLabel(occurredAt)}`;
    return workStateLabel ? `${detailLabel} (${workStateLabel})` : detailLabel;
  }
  if (taskLabel) {
    const detailLabel = humanizeCaseStatus(taskLabel);
    return workStateLabel ? `${detailLabel} (${workStateLabel})` : detailLabel;
  }
  if (workStateLabel) {
    return workStateLabel;
  }
  return null;
}

function exposureEvidenceSourceLabel(value: unknown) {
  switch (value) {
    case "assignment":
      return "assignment";
    case "artifact_owner":
      return "artifact owner";
    default:
      return typeof value === "string" ? humanizeCaseStatus(value) : null;
  }
}

function exposureEvidenceCompactSummary(values: unknown[]) {
  const rawLabels = values
    .map(exposureDetailLabel)
    .filter((label): label is string => Boolean(label));
  const taskLabels = new Set<string>();
  const sourceLabels = new Set<string>();
  const workStateLabels = new Set<string>();

  for (const value of values) {
    if (!value || typeof value !== "object" || Array.isArray(value)) {
      continue;
    }
    const record = value as Record<string, unknown>;
    if (typeof record.task_key === "string" && record.task_key.trim()) {
      taskLabels.add(humanizeCaseStatus(record.task_key));
    } else if (
      record.role === "A" ||
      record.role === "B" ||
      record.role === "C" ||
      record.role === "D"
    ) {
      taskLabels.add(roleLabel(record.role));
    }
    const sourceLabel = exposureEvidenceSourceLabel(record.source);
    if (sourceLabel) {
      sourceLabels.add(sourceLabel);
    }
    if (
      typeof record.work_state_label === "string" &&
      record.work_state_label.trim()
    ) {
      workStateLabels.add(record.work_state_label);
    }
  }

  const compactParts = [
    Array.from(taskLabels).join(", "),
    Array.from(sourceLabels).join(" + "),
    Array.from(workStateLabels).join(", "),
  ].filter((label) => label.trim());
  return {
    label: compactParts.length ? compactParts.join(" · ") : rawLabels.join(", "),
    title: rawLabels.join(", "),
  };
}

function latestAssignmentRestriction(
  restrictions: AdminTaskRestrictionSummary[],
): AdminTaskRestrictionSummary | null {
  return restrictions.reduce<AdminTaskRestrictionSummary | null>((latest, restriction) => {
    if (!latest) {
      return restriction;
    }
    return Date.parse(restriction.created_at) > Date.parse(latest.created_at)
      ? restriction
      : latest;
  }, null);
}

function detailForRole(
  taskDetails: AdminWorkspaceTaskDetail[],
  role: SecondaryRole,
) {
  return taskDetails.find((detail) => detail.role === role) ?? null;
}

function taskDetailStateAssigneeLabel(
  state: AdminWorkspaceTaskDetail["current"] | AdminWorkspaceTaskDetail["planned"] | null,
) {
  return state?.assignee_display_name ?? state?.assignee_user_id ?? "Unassigned";
}

function taskDetailPlannedAssigneeLabel(
  state: AdminWorkspaceTaskDetail["planned"] | null,
) {
  return state?.assignee_display_name ?? state?.assignee_user_id ?? "Needs Assignment";
}

function taskDetailTaskId(detail: AdminWorkspaceTaskDetail) {
  return detail.planned?.task_id ?? detail.current?.task_id ?? null;
}

function taskDetailPreviewAssigneeLabel(detail: AdminWorkspaceTaskDetail) {
  return `Current: ${taskDetailStateAssigneeLabel(detail.current)} -> Planned: ${taskDetailPlannedAssigneeLabel(
    detail.planned,
  )}`;
}

function taskDetailLiveAssigneeLabel(detail: AdminWorkspaceTaskDetail) {
  return taskDetailStateAssigneeLabel(detail.current ?? detail.planned);
}

function isPreviewWorkspaceState(state: AdminCasesSearch) {
  return state.mode === "preview";
}

function restrictionDetailState(args: {
  canEditRestrictions: boolean;
  detail: AdminWorkspaceTaskDetail | null;
  isLoading: boolean;
  errorMessage: string | null;
  retry: () => void | Promise<void>;
  selectedCase: AdminWorkspaceCaseDetail["case"] | null;
  role: SecondaryRole;
}): SelectedAdminTaskDetailState {
  const taskDetail = normalizeSelectedAdminTaskDetail({
    taskDetail: args.detail,
    selectedCase: args.selectedCase,
    role: args.role,
  });
  return {
    canEditRestrictions: Boolean(
      args.canEditRestrictions &&
        args.detail &&
        !args.detail.immutable &&
        taskDetail?.taskId,
    ),
    candidateLabels: (taskDetail?.candidateUsers ?? []).map((candidate) =>
      candidate.display_name
        ? `${candidate.display_name} (${candidate.username})`
        : candidate.username,
    ),
    currentRestrictionLabels: (taskDetail?.activeRestrictions ?? []).map((restriction) =>
      restriction.restricted_display_name ??
      restriction.restricted_username ??
      restriction.restricted_user_id,
    ),
    errorMessage: args.errorMessage,
    isFallback: false,
    isLoading: args.isLoading,
    retry: args.retry,
    restrictionCount: taskDetail?.activeRestrictionCount ?? 0,
    taskDetail,
  };
}

function disabledParticipantEditMessage(state: AdminCasesSearch) {
  if (state.workspace === "planner" && state.mode === "preview") {
    if (state.accepted_version_id || state.plan_selection === "accepted_version") {
      return "Switch to the current Planner Studio working draft before editing case anesthetists.";
    }
    if (state.plan_selection === "latest_saved") {
      return "Switch from the latest saved plan to the current Planner Studio working draft before editing case anesthetists.";
    }
    return "Refresh the Assignment Plan before editing case anesthetists.";
  }
  return "Case anesthetists can be edited from Browse live mode or an actionable Planner Studio preview.";
}

function disabledRestrictionEditMessage(args: {
  detailState: SelectedAdminTaskDetailState;
  role: SecondaryRole;
  state: AdminCasesSearch;
}) {
  const taskDetail = args.detailState.taskDetail;
  if (taskDetail?.immutable) {
    return `${roleLabel(args.role)} task restrictions can only be edited while the task is mutable. Locked, submitted, or non-applicable tasks are not recomputed.`;
  }
  if (args.state.workspace === "planner" && args.state.mode === "preview") {
    if (args.state.accepted_version_id || args.state.plan_selection === "accepted_version") {
      return "Switch to the current Planner Studio working draft before editing B/C/D task restrictions.";
    }
    if (args.state.plan_selection === "latest_saved") {
      return "Switch from the latest saved plan to the current Planner Studio working draft before editing B/C/D task restrictions.";
    }
    return "Refresh the Assignment Plan before editing B/C/D task restrictions.";
  }
  return "B/C/D task restrictions can be edited from an actionable Planner Studio preview.";
}

function AssignmentEligibilityPanel(props: {
  addParticipantMutation: AsyncMutation<{
    caseId: string;
    userId: string;
    displayName: string;
  }>;
  additionalRestrictionBlockedEvaluators: AdminWorkspaceAdditionalRestrictionBlockedEvaluator[];
  availableParticipantRaters: ActiveRaterOption[];
  canEditCaseParticipants: boolean;
  canEditRestrictions: boolean;
  canOverrideExposureBlocks: boolean;
  canResolveAssignmentConcern: boolean;
  caseDetail: AdminWorkspaceCaseDetail;
  normalizedTaskWorkspaceState: AdminCasesSearch;
  onPlannerInputMutationCompleted: (
    completion: PlannerInputMutationCompletion,
  ) => Promise<void> | void;
  queryState: QueryState;
  restrictionMutationContext?: AdminWorkspaceContextParams;
  selectedParticipantUserId: string;
  setConcernResolutionTarget: (value: ConcernResolutionTarget) => void;
  setExposureOverrideTarget: (value: ExposureOverrideTarget | null) => void;
  setParticipantRemovalTarget: (value: ParticipantRemovalTarget) => void;
  setSelectedParticipantUserId: (value: string) => void;
  target: Exclude<AssignmentControlsTarget, null>;
}) {
  const [restrictionRole, setRestrictionRole] = useState<SecondaryRole>(
    props.target.initialRole ?? "B",
  );
  useEffect(() => {
    setRestrictionRole(props.target.initialRole ?? "B");
  }, [props.target.caseId, props.target.initialRole]);
  const participants = props.caseDetail.participants as CaseParticipantsResponse;
  const restrictionTaskDetails = props.caseDetail.task_details.filter(
    (detail) => detail.role === "B" || detail.role === "C" || detail.role === "D",
  );
  const impactedTaskById = new Map(
    participants.impacted_tasks.map((task) => [task.task_id, task]),
  );
  const affectedTaskDetailRows = restrictionTaskDetails.map((detail) => {
    const taskId = taskDetailTaskId(detail);
    const impactedTask = taskId ? impactedTaskById.get(taskId) : null;
    const stateForBadges = isPreviewWorkspaceState(props.normalizedTaskWorkspaceState)
      ? (detail.planned ?? detail.current)
      : (detail.current ?? detail.planned);
    return {
      activeAssignmentConcernStatus:
        detail.active_assignment_concern_status ??
        impactedTask?.active_assignment_concern_status ??
        null,
      assigneeLabel: isPreviewWorkspaceState(props.normalizedTaskWorkspaceState)
        ? taskDetailPreviewAssigneeLabel(detail)
        : taskDetailLiveAssigneeLabel(detail),
      key: taskId ?? detail.task_key,
      role: detail.role,
      status: stateForBadges?.status ?? impactedTask?.status ?? null,
      taskId,
      taskStep: stateForBadges?.task_step ?? impactedTask?.task_step ?? null,
    };
  });
  const legacyAffectedTaskRows = participants.impacted_tasks
    .filter((task) => task.role === "B" || task.role === "C" || task.role === "D")
    .map((task) => ({
      activeAssignmentConcernStatus: task.active_assignment_concern_status ?? null,
      assigneeLabel: task.assignee_display_name ?? "Unassigned",
      key: task.task_id,
      role: task.role,
      status: task.status,
      taskId: task.task_id,
      taskStep: task.task_step,
    }));
  const affectedTaskRows = affectedTaskDetailRows.length
    ? affectedTaskDetailRows
    : legacyAffectedTaskRows;
  const selectedRestrictionDetail = detailForRole(restrictionTaskDetails, restrictionRole);
  const selectedRestrictionState = restrictionDetailState({
    canEditRestrictions: props.canEditRestrictions,
    detail: selectedRestrictionDetail,
    errorMessage: props.queryState.errorMessage,
    isLoading: props.queryState.isLoading,
    retry: props.queryState.retry,
    role: restrictionRole,
    selectedCase: props.caseDetail.case,
  });

  const roleOptions: SecondaryRole[] = ["B", "C", "D"];
  const additionalRestrictionBlockedEvaluators = props.additionalRestrictionBlockedEvaluators;
  const exposureBlockedEvaluators = (props.caseDetail.exposure_blocked_evaluators ??
    []) as AdminWorkspaceExposureBlockedEvaluator[];
  const availableParticipantRaters = props.availableParticipantRaters;
  const handleParticipantSelection = (userId: string) => {
    props.setSelectedParticipantUserId(userId);
  };
  const handleAddParticipant = () => {
    if (!props.selectedParticipantUserId) {
      return;
    }
    void props.addParticipantMutation.mutateAsync({
      caseId: props.target.caseId,
      userId: props.selectedParticipantUserId,
      displayName:
        availableParticipantRaters.find(
          (rater) => rater.id === props.selectedParticipantUserId,
        )?.display_name ??
        "the selected anesthetist",
    });
  };

  return (
    <div className="field-stack assignment-controls-section">
      <div className="assignment-preview-summary-strip assignment-preview-summary-strip--compact">
        <div className="assignment-preview-stat">
          <span>Anes-A Anesthetists</span>
          <strong>{participants.participants.length}</strong>
        </div>
        <div className="assignment-preview-stat">
          <InlineHelpLabel
            label="Affected tasks"
            help={IMPACTED_TASKS_PANEL_HELP}
            helpLabel="Impacted tasks help"
          />
          <strong>{affectedTaskRows.length}</strong>
        </div>
        <div className="assignment-preview-stat">
          <InlineHelpLabel
            label="Concerns"
            help={OPEN_CONCERNS_PANEL_HELP}
            helpLabel="Open concerns help"
          />
          <strong>{participants.active_assignment_concerns.length}</strong>
        </div>
        <div className="assignment-preview-stat">
          <InlineHelpLabel
            label="Protocol deviations"
            help={PROTOCOL_DEVIATION_HELP}
            helpLabel="Protocol deviation help"
          />
          <strong>{participants.protocol_deviation_count}</strong>
        </div>
      </div>

      <section className="page-card field-stack">
        <h3>Add Anes-A anesthetist</h3>
        {!props.canEditCaseParticipants ? (
          <div className="workflow-inline-notice">
            {disabledParticipantEditMessage(props.normalizedTaskWorkspaceState)}
          </div>
        ) : null}
        <label className="field-stack">
          <FieldLabel
            label="Study rater"
            help="Only active study raters can be added to the case anesthetist list."
          />
          <select
            value={props.selectedParticipantUserId}
            disabled={!props.canEditCaseParticipants || props.addParticipantMutation.isPending}
            onChange={(event) => handleParticipantSelection(event.target.value)}
          >
            <option value="">
              {props.addParticipantMutation.isPending ? "Adding..." : "Select anesthetist"}
            </option>
            {availableParticipantRaters.map((rater) => (
              <option key={rater.id} value={rater.id}>
                {rater.display_name} ({rater.username})
              </option>
            ))}
          </select>
        </label>
        <div className="table-actions">
          <button
            type="button"
            disabled={
              !props.canEditCaseParticipants ||
              !props.selectedParticipantUserId ||
              props.addParticipantMutation.isPending
            }
            onClick={handleAddParticipant}
          >
            {props.addParticipantMutation.isPending ? "Adding..." : "Add"}
          </button>
        </div>
        {props.addParticipantMutation.isError ? (
          <div className="field-error">
            {(props.addParticipantMutation.error as Error).message}
          </div>
        ) : null}
      </section>

      <section className="page-card field-stack">
        <h3>Anes-A Anesthetists on case</h3>
        {participants.participants.length ? (
          <div className="participant-compact-grid">
            {participants.participants.map((participant) => {
              const isCaseOwner = participant.user_id === participants.case_owner_user_id;
              const title = `Added ${formatDateTimeLabel(participant.added_at)} by ${
                participant.added_by_display_name ?? "System"
              }`;
              return (
                <div key={participant.user_id} className="participant-compact-item" title={title}>
                  <div className="participant-compact-copy">
                    <strong>{participant.display_name}</strong>
                    <span className="participant-compact-meta">{participant.username}</span>
                  </div>
                  <div className="participant-compact-actions">
                    {isCaseOwner ? (
                      <span className="assignment-preview-status-badge status-assigned">
                        Anes-A assignee
                      </span>
                    ) : props.canEditCaseParticipants ? (
                      <button
                        type="button"
                        className="danger-icon-button participant-remove-button"
                        aria-label={`Remove ${participant.display_name} from case anesthetists`}
                        title={`Remove ${participant.display_name}`}
                        onClick={() =>
                          props.setParticipantRemovalTarget({
                            userId: participant.user_id,
                            displayName: participant.display_name,
                          })
                        }
                      >
                        <XCircleIcon />
                      </button>
                    ) : null}
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="panel-empty-state">No anesthetists recorded yet.</div>
        )}
      </section>

      <section className="page-card field-stack">
        <h3>B/C/D blocked evaluators</h3>
        {additionalRestrictionBlockedEvaluators.length ? (
          <div className="field-stack">
            {additionalRestrictionBlockedEvaluators.map((blockedEvaluator) => {
              const reasons = Array.from(
                new Set(
                  blockedEvaluator.restrictions.map((restriction) => restriction.reason_code),
                ),
              );
              const latestRestriction = latestAssignmentRestriction(
                blockedEvaluator.restrictions,
              );
              return (
                <div
                  key={blockedEvaluator.restricted_user_id}
                  className="assignment-compact-row"
                >
                  <div className="assignment-compact-main">
                    <div className="assignment-compact-identity-line">
                      <strong>
                        {blockedEvaluator.restricted_display_name ??
                          blockedEvaluator.restricted_username ??
                          blockedEvaluator.restricted_user_id}
                      </strong>
                      <span className="participant-compact-meta">
                        {blockedEvaluator.restricted_username ?? "Unknown username"}
                      </span>
                      {blockedEvaluator.roles.map((role) => (
                        <span
                          key={role}
                          className="assignment-preview-status-badge status-not-applicable"
                        >
                          {roleLabel(role)}
                        </span>
                      ))}
                      {reasons.map((reasonCode) => (
                        <span
                          key={reasonCode}
                          className={`assignment-preview-status-badge ${restrictionBlockedEvaluatorTone(
                            reasonCode,
                          )}`}
                        >
                          {restrictionBlockedEvaluatorReasonLabel(reasonCode)}
                        </span>
                      ))}
                    </div>
                    {blockedEvaluator.restrictions.map((restriction) =>
                      restriction.reason_note ? (
                        <span key={`${restriction.id}-note`} className="panel-context-label">
                          {roleLabel(restriction.role)} note: {restriction.reason_note}
                        </span>
                      ) : null,
                    )}
                    <span className="panel-context-label assignment-compact-footnote">
                      Latest restriction {formatDateTimeLabel(latestRestriction?.created_at)}
                      {latestRestriction?.created_by_display_name
                        ? ` by ${latestRestriction.created_by_display_name}`
                        : ""}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="panel-empty-state">No additional blocked evaluators.</div>
        )}
      </section>

      <section className="page-card field-stack">
        <h3>
          <InlineHelpLabel
            label="Exposure Blocks"
            help={EXPOSURE_BLOCKS_PANEL_HELP}
            helpLabel="Exposure blocks help"
          />
        </h3>
        {exposureBlockedEvaluators.length ? (
          <div className="field-stack">
            {exposureBlockedEvaluators.map((blockedEvaluator) => {
              const reviewerLabel = exposureReviewerLabel(blockedEvaluator);
              const reviewerUserId = exposureReviewerUserId(blockedEvaluator);
              const freshAction = exposureActionAvailability(
                blockedEvaluator,
                "fresh_assignment",
              );
              const reinstateAction = exposureActionAvailability(
                blockedEvaluator,
                "reinstate_prior_work",
              );
              const freshDisabledReason = props.canOverrideExposureBlocks
                ? exposureActionDisabledReason(freshAction)
                : "Exposure override actions are unavailable on this workspace surface.";
              const reinstateDisabledReason = props.canOverrideExposureBlocks
                ? exposureActionDisabledReason(reinstateAction)
                : "Exposure override actions are unavailable on this workspace surface.";
              const sources = (blockedEvaluator.sources ?? [])
                .map(exposureDetailLabel)
                .filter((label): label is string => Boolean(label));
              const evidenceSummary = exposureEvidenceCompactSummary(
                blockedEvaluator.evidence ?? [],
              );
              const unavailableReasons = [
                freshDisabledReason,
                reinstateDisabledReason,
              ].filter((reason): reason is string => Boolean(reason));
              const rowUnavailableReason =
                unavailableReasons.length === 2
                  ? Array.from(new Set(unavailableReasons)).join(" ")
                  : null;
              return (
                <div
                  key={reviewerUserId}
                  className="assignment-compact-row assignment-exposure-row"
                >
                  <div className="assignment-compact-main">
                    <div className="assignment-compact-identity-line">
                      <strong>{reviewerLabel}</strong>
                      {blockedEvaluator.evaluator_username ?? blockedEvaluator.reviewer_username ? (
                        <span className="participant-compact-meta">
                          {blockedEvaluator.evaluator_username ?? blockedEvaluator.reviewer_username}
                        </span>
                      ) : null}
                      {(blockedEvaluator.roles ?? []).map((role) => (
                        <span
                          key={role}
                          className="assignment-preview-status-badge status-danger"
                        >
                          {roleLabel(role)}
                        </span>
                      ))}
                      <span className="assignment-preview-status-badge status-danger">
                        Reviewer exposure
                      </span>
                    </div>
                    <div className="assignment-exposure-meta">
                      {sources.length ? (
                        <span
                          className="panel-context-label"
                          title={`Sources: ${sources.join(", ")}`}
                        >
                          Sources: {sources.join(", ")}
                        </span>
                      ) : null}
                      {evidenceSummary.label ? (
                        <span
                          className="panel-context-label"
                          title={
                            evidenceSummary.title
                              ? `Evidence: ${evidenceSummary.title}`
                              : undefined
                          }
                        >
                          Evidence: {evidenceSummary.label}
                        </span>
                      ) : null}
                    </div>
                    {rowUnavailableReason ? (
                      <span className="panel-context-label assignment-compact-footnote">
                        Override unavailable: {rowUnavailableReason}
                      </span>
                    ) : null}
                  </div>
                  <div className="table-actions assignment-compact-actions">
                    <button
                      type="button"
                      className="ghost-button"
                      disabled={Boolean(freshDisabledReason)}
                      title={freshDisabledReason ?? "Start a blank reassignment and preserve prior work"}
                      onClick={() =>
                        props.setExposureOverrideTarget({
                          action: "fresh_assignment",
                          caseId: props.target.caseId,
                          reviewerDisplayName: reviewerLabel,
                          reviewerUserId,
                        })
                      }
                    >
                      Fresh Assignment
                    </button>
                    <button
                      type="button"
                      className="ghost-button"
                      disabled={Boolean(reinstateDisabledReason)}
                      title={reinstateDisabledReason ?? "Reconnect preserved prior work"}
                      onClick={() =>
                        props.setExposureOverrideTarget({
                          action: "reinstate_prior_work",
                          caseId: props.target.caseId,
                          reviewerDisplayName: reviewerLabel,
                          reviewerUserId,
                        })
                      }
                    >
                      Reinstate Prior Work
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="panel-empty-state">No reviewer exposure blocks.</div>
        )}
      </section>

      <section className="page-card field-stack">
        <h3>B/C/D task restrictions</h3>
        <div className="segmented-control" role="tablist" aria-label="Restriction role">
          {roleOptions.map((role) => (
            <button
              key={role}
              type="button"
              className={`segmented-control__item${restrictionRole === role ? " is-active" : ""}`}
              aria-selected={restrictionRole === role}
              onClick={() => setRestrictionRole(role)}
            >
              {roleLabel(role)}
            </button>
          ))}
        </div>
        {!selectedRestrictionState.canEditRestrictions ? (
          <div className="workflow-inline-notice">
            {disabledRestrictionEditMessage({
              detailState: selectedRestrictionState,
              role: restrictionRole,
              state: props.normalizedTaskWorkspaceState,
            })}
          </div>
        ) : null}
        <TaskRestrictionsSection
          defaultOpen
          detailState={selectedRestrictionState}
          mutationContext={props.restrictionMutationContext}
          onPlannerInputMutationCompleted={props.onPlannerInputMutationCompleted}
          title={`${roleLabel(restrictionRole)} task restrictions`}
        />
      </section>

      <section className="page-card field-stack">
        <h3>
          <InlineHelpLabel
            label="Affected B/C/D tasks"
            help={IMPACTED_TASKS_PANEL_HELP}
            helpLabel="Impacted tasks panel help"
          />
        </h3>
        {affectedTaskRows.length ? (
          <div className="field-stack">
            {affectedTaskRows.map((task) => {
              const stepBadge = buildAdminTaskStepBadge({
                status: task.status,
                taskStep: task.taskStep,
              });
              return (
                <div key={task.key} className="assignment-compact-row">
                  <div className="assignment-compact-main">
                    <strong>{roleLabel(task.role)}</strong>
                    <span className="panel-context-label">
                      {task.assigneeLabel}
                    </span>
                    <div className="admin-lifecycle-chip-row">
                      <AdminLifecycleChip {...buildAdminTaskStatusBadge(task.status)} />
                      {stepBadge ? <AdminLifecycleChip {...stepBadge} /> : null}
                      {task.activeAssignmentConcernStatus ? (
                        <AdminLifecycleChip
                          label={humanizeCaseStatus(task.activeAssignmentConcernStatus)}
                          tone={adminAssignmentAttentionTone(
                            task.activeAssignmentConcernStatus,
                          )}
                          kind="overlay"
                        />
                      ) : null}
                    </div>
                  </div>
                  <div className="table-actions assignment-compact-actions">
                    {task.taskId ? (
                      <Link
                        to="/tasks/$taskId"
                        params={{ taskId: task.taskId }}
                        search={buildWorkflowSearch({
                          origin: "cases",
                          persona: "admin",
                          returnHref: buildAdminReturnHref(
                            "/admin/cases",
                            props.normalizedTaskWorkspaceState,
                          ),
                        })}
                        className="nav-link compact-action-link"
                      >
                        Open
                      </Link>
                    ) : (
                      <span className="panel-context-label">Open unavailable</span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="panel-empty-state">
            No B/C/D tasks have been created for this case.
          </div>
        )}
      </section>

      <section className="page-card field-stack">
        <h3>
          <InlineHelpLabel
            label="Open reviewer concerns"
            help={OPEN_CONCERNS_PANEL_HELP}
            helpLabel="Open concerns panel help"
          />
        </h3>
        {participants.active_assignment_concerns.length ? (
          <div className="field-stack">
            {participants.active_assignment_concerns.map((concern) => (
              <div key={concern.id} className="assignment-concern-row-card">
                <div className="field-stack">
                  <strong>
                    {participants.impacted_tasks.find((task) => task.task_id === concern.task_id)
                      ?.role
                      ? roleLabel(
                          participants.impacted_tasks.find(
                            (task) => task.task_id === concern.task_id,
                          )!.role,
                        )
                      : "Task"}
                  </strong>
                  <span className="panel-context-label">
                    Evaluator {concern.reviewer_display_name ?? concern.reviewer_user_id}
                  </span>
                  <span className="panel-context-label">
                    {humanizeCaseStatus(concern.status)} · Due{" "}
                    {formatDateTimeLabel(concern.response_due_at)}
                  </span>
                </div>
                <div className="table-actions">
                  {concern.status === "escalated_to_admin" &&
                  props.canResolveAssignmentConcern ? (
                    <>
                      <button
                        type="button"
                        className="ghost-button"
                        onClick={() => {
                          const impactedRole =
                            participants.impacted_tasks.find(
                              (task) => task.task_id === concern.task_id,
                            )?.role ?? null;
                          props.setConcernResolutionTarget({
                            taskId: concern.task_id,
                            reviewerDisplayName:
                              concern.reviewer_display_name ?? concern.reviewer_user_id,
                            blockId: props.target.blockId,
                            caseId: props.target.caseId,
                            role:
                              impactedRole === "B" ||
                              impactedRole === "C" ||
                              impactedRole === "D"
                                ? impactedRole
                                : null,
                            decision: "release",
                          });
                        }}
                      >
                        Release and block evaluator
                      </button>
                      <button
                        type="button"
                        className="ghost-button"
                        onClick={() => {
                          const impactedRole =
                            participants.impacted_tasks.find(
                              (task) => task.task_id === concern.task_id,
                            )?.role ?? null;
                          props.setConcernResolutionTarget({
                            taskId: concern.task_id,
                            reviewerDisplayName:
                              concern.reviewer_display_name ?? concern.reviewer_user_id,
                            blockId: props.target.blockId,
                            caseId: props.target.caseId,
                            role:
                              impactedRole === "B" ||
                              impactedRole === "C" ||
                              impactedRole === "D"
                                ? impactedRole
                                : null,
                            decision: "override_keep",
                          });
                        }}
                      >
                        Keep assignment and correct case staffing
                      </button>
                    </>
                  ) : null}
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="panel-empty-state">No open assignment concerns.</div>
        )}
      </section>

      {participants.protocol_deviation_count > 0 ? (
        <div className="workflow-inline-notice">
          <InlineHelpLabel
            label="Protocol deviation"
            help={PROTOCOL_DEVIATION_HELP}
            helpLabel="Protocol deviation notice help"
          />{" "}
          This case has at least one protocol deviation because a submitted or completed
          evaluator was later added to the anesthetist list.
        </div>
      ) : null}
    </div>
  );
}

export function TaskWorkspaceAssignmentControlsModal(props: {
  addParticipantMutation: AsyncMutation<{
    caseId: string;
    userId: string;
    displayName: string;
  }>;
  canEditCaseParticipants: boolean;
  canEditRestrictions: boolean;
  canOverrideExposureBlocks: boolean;
  canResolveAssignmentConcern: boolean;
  caseDetail: AdminWorkspaceCaseDetail | null;
  normalizedTaskWorkspaceState: AdminCasesSearch;
  onClose: () => void;
  onPlannerInputMutationCompleted: (
    completion: PlannerInputMutationCompletion,
  ) => Promise<void> | void;
  queryState: QueryState;
  restrictionMutationContext?: AdminWorkspaceContextParams;
  selectedParticipantUserId: string;
  setConcernResolutionTarget: (value: ConcernResolutionTarget) => void;
  setExposureOverrideTarget: (value: ExposureOverrideTarget | null) => void;
  setParticipantRemovalTarget: (value: ParticipantRemovalTarget) => void;
  setSelectedParticipantUserId: (value: string) => void;
  target: Exclude<AssignmentControlsTarget, null>;
}) {
  const history = useMemo<AssignmentSummary[]>(
    () => props.caseDetail?.assignment_history ?? [],
    [props.caseDetail?.assignment_history],
  );
  return (
    <Modal
      title={`Assignment Controls · ${props.target.caseLabel}`}
      onClose={props.onClose}
      panelClassName="modal-panel-assignment-controls"
    >
      {props.queryState.isLoading && !props.caseDetail ? (
        <LoadingState label="assignment controls" />
      ) : props.queryState.isError && !props.caseDetail ? (
        <div className="field-stack">
          <ErrorState
            message={props.queryState.errorMessage ?? "Unable to load assignment controls."}
          />
          <div className="table-actions">
            <button
              type="button"
              className="ghost-button"
              onClick={() => void props.queryState.retry()}
            >
              Retry
            </button>
          </div>
        </div>
      ) : props.caseDetail ? (
        <div className="assignment-controls-layout">
          <section className="assignment-controls-column field-stack">
            <div>
              <h3>Assignment Eligibility</h3>
              <p className="panel-context-label">
                Manage case-level blocked evaluators and B/C/D task restrictions that
                affect rater matching.
              </p>
            </div>
            {props.queryState.isFetching ? (
              <div className="workflow-inline-notice">Refreshing assignment controls...</div>
            ) : null}
            <AssignmentEligibilityPanel
              addParticipantMutation={props.addParticipantMutation}
              additionalRestrictionBlockedEvaluators={
                props.caseDetail.additional_restriction_blocked_evaluators
              }
              availableParticipantRaters={props.caseDetail.available_participant_raters}
              canEditCaseParticipants={props.canEditCaseParticipants}
              canEditRestrictions={props.canEditRestrictions}
              canOverrideExposureBlocks={props.canOverrideExposureBlocks}
              canResolveAssignmentConcern={props.canResolveAssignmentConcern}
              caseDetail={props.caseDetail}
              normalizedTaskWorkspaceState={props.normalizedTaskWorkspaceState}
              onPlannerInputMutationCompleted={props.onPlannerInputMutationCompleted}
              queryState={props.queryState}
              restrictionMutationContext={props.restrictionMutationContext}
              selectedParticipantUserId={props.selectedParticipantUserId}
              setConcernResolutionTarget={props.setConcernResolutionTarget}
              setExposureOverrideTarget={props.setExposureOverrideTarget}
              setParticipantRemovalTarget={props.setParticipantRemovalTarget}
              setSelectedParticipantUserId={props.setSelectedParticipantUserId}
              target={props.target}
            />
          </section>
          <section className="assignment-controls-column field-stack">
            <div>
              <h3>Assignment History</h3>
              <p className="panel-context-label">
                Chronological assignment ledger, newest first. Includes active and released
                assignment decisions for this case.
              </p>
            </div>
            <AssignmentHistoryPanel assignments={history} />
          </section>
        </div>
      ) : (
        <div className="panel-empty-state">No case detail is available.</div>
      )}
    </Modal>
  );
}
