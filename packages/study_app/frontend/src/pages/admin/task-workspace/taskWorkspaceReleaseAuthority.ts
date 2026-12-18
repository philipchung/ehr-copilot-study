import type {
  AdminWorkspaceCaseDetail,
  AdminWorkspaceTaskDetail,
  SecondaryWorkflowReleaseAction,
  SecondaryWorkflowRestrictionEffects,
} from "../../../api/admin";
import type { AdminCasesSearch } from "../workspace";
import {
  isMutableEvaluatorRole,
  MUTABLE_EVALUATOR_ROLES,
  type MutableEvaluatorRole,
  type TaskWorkspaceRole,
} from "./taskWorkspaceTypes";

export type LiveBrowseLifecycleReleaseAuthority =
  | {
      source: "case_detail" | "task_detail";
      state: "loading" | "error";
      role: TaskWorkspaceRole | null;
    }
  | {
      action: SecondaryWorkflowReleaseAction | null;
      role: MutableEvaluatorRole;
      source: "case_detail" | "task_detail";
      state: "ready";
    };

const RELEASE_AUTHORITY_MISSING = "missing";

function restrictionEffectsAuthority(
  effects: SecondaryWorkflowRestrictionEffects | null | undefined,
) {
  if (!effects) {
    return null;
  }
  return {
    will_ensure_restrictions: effects.will_ensure_restrictions,
    ensure_count: effects.ensure_count,
    create_new_count: effects.create_new_count,
    reuse_existing_count: effects.reuse_existing_count,
    restricted_user_ids: [...effects.restricted_user_ids].sort(),
  };
}

function releaseActionAuthority(args: {
  action: SecondaryWorkflowReleaseAction | null | undefined;
  fallbackRole: TaskWorkspaceRole;
  source: "case_detail" | "task_detail";
}) {
  const { action, fallbackRole, source } = args;
  return {
    state: "ready",
    source,
    kind: action?.kind ?? RELEASE_AUTHORITY_MISSING,
    role: action?.role ?? fallbackRole,
    task_id: action?.task_id ?? null,
    task_uuid: action?.task_uuid ?? null,
    assignment_decision_id: action?.assignment_decision_id ?? null,
    task_work_artifact_id: action?.task_work_artifact_id ?? null,
    assignee_user_id: action?.assignee_user_id ?? null,
    authority_key: action?.authority_key ?? null,
    reason: action?.reason ?? null,
    reason_code: action?.reason_code ?? null,
    restriction_effects: restrictionEffectsAuthority(action?.restriction_effects),
  };
}

export function buildLiveBrowseLifecycleReleaseAuthorityKey(args: {
  authority?: LiveBrowseLifecycleReleaseAuthority | null;
  focusTaskId?: string | null;
  mode: NonNullable<AdminCasesSearch["mode"]>;
  selectedCaseDetail: AdminWorkspaceCaseDetail | null;
  selectedCaseDetailErrorMessage: string | null;
  selectedCaseDetailIsLoading: boolean;
  selectedInspectorRole: TaskWorkspaceRole | undefined;
  selectedTaskDetail: AdminWorkspaceTaskDetail | null;
  selectedTaskDetailErrorMessage: string | null;
  selectedTaskDetailIsLoading: boolean;
  workspaceKey: NonNullable<AdminCasesSearch["workspace"]>;
}): string | null {
  const authority = args.authority ?? buildLiveBrowseLifecycleReleaseAuthority(args);
  if (!authority) {
    return null;
  }
  if (authority.state !== "ready") {
    return JSON.stringify({
      source: authority.source,
      state: authority.state,
      role: authority.role,
    });
  }
  return JSON.stringify(
    releaseActionAuthority({
      action: authority.action,
      fallbackRole: authority.role,
      source: authority.source,
    }),
  );
}

export function buildLiveBrowseLifecycleReleaseAuthority(args: {
  focusTaskId?: string | null;
  mode: NonNullable<AdminCasesSearch["mode"]>;
  selectedCaseDetail: AdminWorkspaceCaseDetail | null;
  selectedCaseDetailErrorMessage: string | null;
  selectedCaseDetailIsLoading: boolean;
  selectedInspectorRole: TaskWorkspaceRole | undefined;
  selectedTaskDetail: AdminWorkspaceTaskDetail | null;
  selectedTaskDetailErrorMessage: string | null;
  selectedTaskDetailIsLoading: boolean;
  workspaceKey: NonNullable<AdminCasesSearch["workspace"]>;
}): LiveBrowseLifecycleReleaseAuthority | null {
  if (args.workspaceKey !== "browse" || args.mode !== "live") {
    return null;
  }
  const detailRole = isMutableEvaluatorRole(args.selectedTaskDetail?.role)
    ? args.selectedTaskDetail.role
    : undefined;
  const role = args.focusTaskId
    ? detailRole ?? args.selectedInspectorRole
    : args.selectedInspectorRole;
  if (args.focusTaskId) {
    const sentinelRole = role ?? null;
    if (args.selectedTaskDetailErrorMessage) {
      return {
        source: "task_detail",
        state: "error",
        role: sentinelRole,
      };
    }
    if (args.selectedTaskDetailIsLoading) {
      return {
        source: "task_detail",
        state: "loading",
        role: sentinelRole,
      };
    }
    if (!isMutableEvaluatorRole(role)) {
      return null;
    }
    const action =
      args.selectedTaskDetail?.role === role
        ? args.selectedTaskDetail.lifecycle?.release_action
        : null;
    return {
      action: action ?? null,
      role,
      source: "task_detail",
      state: "ready",
    };
  }
  if (!isMutableEvaluatorRole(role)) {
    return null;
  }
  if (args.selectedCaseDetailErrorMessage) {
    return {
      source: "case_detail",
      state: "error",
      role,
    };
  }
  if (args.selectedCaseDetailIsLoading) {
    return {
      source: "case_detail",
      state: "loading",
      role,
    };
  }
  const action =
    args.selectedCaseDetail?.task_details.find((detail) => detail.role === role)
      ?.lifecycle?.release_action ?? null;
  return {
    action,
    role,
    source: "case_detail",
    state: "ready",
  };
}

export function buildPlannerPreviewLiveLifecycleReleaseAuthorityKey(args: {
  mode: NonNullable<AdminCasesSearch["mode"]>;
  selectedCaseDetail: AdminWorkspaceCaseDetail | null;
  selectedCaseDetailErrorMessage: string | null;
  selectedCaseDetailIsLoading: boolean;
  selectedTaskDetail: AdminWorkspaceTaskDetail | null;
  selectedTaskDetailErrorMessage: string | null;
  selectedTaskDetailIsLoading: boolean;
  workspaceKey: NonNullable<AdminCasesSearch["workspace"]>;
}): string | null {
  if (args.workspaceKey !== "planner" || args.mode !== "preview") {
    return null;
  }
  const focusedDetailRole = isMutableEvaluatorRole(args.selectedTaskDetail?.role)
    ? args.selectedTaskDetail.role
    : null;
  if (args.selectedCaseDetailErrorMessage) {
    return JSON.stringify({
      source: "case_detail",
      state: "error",
      roles: MUTABLE_EVALUATOR_ROLES,
    });
  }
  if (args.selectedCaseDetailIsLoading) {
    return JSON.stringify({
      source: "case_detail",
      state: "loading",
      roles: MUTABLE_EVALUATOR_ROLES,
    });
  }
  if (
    (args.selectedTaskDetailErrorMessage || args.selectedTaskDetailIsLoading) &&
    !focusedDetailRole
  ) {
    return JSON.stringify({
      source: "task_detail",
      state: args.selectedTaskDetailErrorMessage ? "error" : "loading",
      role: focusedDetailRole,
    });
  }
  if (!args.selectedCaseDetail && !args.selectedTaskDetail) {
    return JSON.stringify({
      source: "case_detail",
      state: RELEASE_AUTHORITY_MISSING,
      roles: MUTABLE_EVALUATOR_ROLES,
    });
  }
  const entries = MUTABLE_EVALUATOR_ROLES.map((role) => {
    const focusedTaskDetailMatchesRole = args.selectedTaskDetail?.role === role;
    if (focusedTaskDetailMatchesRole && args.selectedTaskDetailErrorMessage) {
      return {
        source: "task_detail",
        state: "error",
        role,
      };
    }
    if (focusedTaskDetailMatchesRole && args.selectedTaskDetailIsLoading) {
      return {
        source: "task_detail",
        state: "loading",
        role,
      };
    }
    const taskDetailAction = focusedTaskDetailMatchesRole
      ? args.selectedTaskDetail?.live_lifecycle?.release_action
      : null;
    const caseDetailAction =
      args.selectedCaseDetail?.task_details.find((item) => item.role === role)
        ?.live_lifecycle?.release_action ?? null;
    return releaseActionAuthority({
      action: focusedTaskDetailMatchesRole ? taskDetailAction : caseDetailAction,
      fallbackRole: role,
      source: focusedTaskDetailMatchesRole ? "task_detail" : "case_detail",
    });
  });
  return JSON.stringify({
    state: "ready",
    surface: "planner_preview_live_lifecycle",
    entries,
  });
}
