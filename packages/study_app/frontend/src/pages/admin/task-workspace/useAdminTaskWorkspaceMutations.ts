import { useMutation, type QueryClient } from "@tanstack/react-query";

import { applyAdminWorkspaceRefreshHint } from "../../../api/queryInvalidation";
import { queryKeys } from "../../../api/queryKeys";
import { useToast } from "../../../components/common/ToastProvider";
import {
  addAdminWorkspaceCaseParticipant,
  createAdminWorkspaceExposureFreshAssignment,
  removeAdminWorkspaceCaseParticipant,
  reinstateAdminWorkspaceExposurePriorWork,
  resolveAdminWorkspaceReviewerAssignmentConcern,
  type AdminAssignmentPlan,
  type AdminWorkspaceCaseMutationResponse,
  type AdminWorkspaceRefreshHint,
} from "../../../api/admin";
import {
  resolveAdminAssignmentPlanSelection,
  type AdminCasesSearch,
} from "../workspace";

export type PlannerInputMutationCompletion = {
  assignmentPlan?: AdminAssignmentPlan | null;
  refreshHint: AdminWorkspaceRefreshHint;
};

export async function applyPlannerInputMutationCompletion(
  queryClient: QueryClient,
  args: PlannerInputMutationCompletion & {
    blockId?: string | null;
    caseDetailContext?: Parameters<typeof applyAdminWorkspaceRefreshHint>[1]["caseDetailContext"];
    caseMutation?: AdminWorkspaceCaseMutationResponse | null;
    includeDashboard?: boolean;
  },
) {
  if (args.blockId && args.assignmentPlan) {
    queryClient.setQueryData(
      queryKeys.adminAssignmentPlan.plan(args.blockId, { source: "working_draft" }),
      args.assignmentPlan,
    );
  }
  await applyAdminWorkspaceRefreshHint(queryClient, {
    caseDetailContext: args.caseDetailContext,
    caseMutation: args.caseMutation,
    includeDashboard: args.includeDashboard,
    refreshHint: args.refreshHint,
  });
}

export function useAdminTaskWorkspaceMutations(args: {
  isPreviewActionable: boolean;
  mode: NonNullable<AdminCasesSearch["mode"]>;
  queryClient: QueryClient;
  resolvedAcceptedVersionId?: string;
  resolvedBlockId?: string;
  search: AdminCasesSearch;
  workingDraftId?: string;
  workingDraftToken?: string;
  setConcernResolutionReason: (value: string) => void;
  setConcernResolutionTarget: (
    value: {
      taskId: string;
      reviewerDisplayName: string;
      blockId: string | null;
      caseId: string | null;
      role: "B" | "C" | "D" | null;
      decision: "release" | "override_keep";
    } | null,
  ) => void;
  setParticipantRemovalReason: (value: string) => void;
  setParticipantRemovalTarget: (value: { userId: string; displayName: string } | null) => void;
  setSelectedParticipantUserId: (value: string) => void;
}) {
  const toast = useToast();
  const effectiveBlockId = args.mode === "preview" ? args.resolvedBlockId : args.search.block_id;
  const effectiveAcceptedVersionId =
    args.mode === "preview"
      ? args.resolvedAcceptedVersionId
      : args.search.accepted_version_id;
  const previewPlanSelection = resolveAdminAssignmentPlanSelection({
    accepted_version_id: effectiveAcceptedVersionId,
    mode: args.mode,
    plan_selection: args.search.plan_selection,
  });
  const previewUsesWorkingDraft =
    args.mode !== "preview" || previewPlanSelection === "working_draft";

  const ensurePreviewActionable = () => {
    if (args.mode !== "preview" || args.isPreviewActionable) {
      return;
    }
    throw new Error("Refresh the preview workspace before changing preview data.");
  };
  const ensurePreviewWorkingDraft = () => {
    if (previewUsesWorkingDraft) {
      return;
    }
    throw new Error("Switch to the current Planner Studio working draft before editing case anesthetists.");
  };

  const refreshAfterParticipantUpdate = async (
    completion: PlannerInputMutationCompletion,
    caseMutation?: AdminWorkspaceCaseMutationResponse | null,
  ) => {
    await applyPlannerInputMutationCompletion(args.queryClient, {
      ...completion,
      blockId: effectiveBlockId,
      caseDetailContext: {
        accepted_version_id: effectiveAcceptedVersionId,
        block_id: effectiveBlockId,
        mode: args.mode,
        plan_selection: args.mode === "preview" ? previewPlanSelection : undefined,
      },
      caseMutation,
      includeDashboard: true,
    });
  };

  const addParticipantMutation = useMutation({
    mutationFn: ({
      caseId,
      userId,
      displayName,
    }: {
      caseId: string;
      userId: string;
      displayName: string;
    }) => {
      ensurePreviewActionable();
      ensurePreviewWorkingDraft();
      return addAdminWorkspaceCaseParticipant(caseId, userId, {
        accepted_version_id: effectiveAcceptedVersionId,
        block_id: effectiveBlockId,
        mode: args.mode,
        working_draft: args.mode === "preview" ? true : undefined,
        working_draft_id: args.mode === "preview" ? args.workingDraftId : undefined,
        working_draft_token: args.mode === "preview" ? args.workingDraftToken : undefined,
      });
    },
    onSuccess: async (data, variables) => {
      args.setSelectedParticipantUserId("");
      await refreshAfterParticipantUpdate(
        {
          assignmentPlan: data.assignment_plan,
          refreshHint: data.refresh_hint,
        },
        data,
      );
      toast.success(
        data.assignment_plan
          ? `Added ${variables.displayName} to the case anesthetist list. Assignment suggestions updated.`
          : `Added ${variables.displayName} to the case anesthetist list.`,
      );
    },
  });
  const removeParticipantMutation = useMutation({
    mutationFn: (mutationArgs: {
      caseId: string;
      userId: string;
      reason: string;
      displayName: string;
    }) => {
      ensurePreviewActionable();
      ensurePreviewWorkingDraft();
      return removeAdminWorkspaceCaseParticipant(
        mutationArgs.caseId,
        mutationArgs.userId,
        mutationArgs.reason,
        {
          accepted_version_id: effectiveAcceptedVersionId,
          block_id: effectiveBlockId,
          mode: args.mode,
          working_draft: args.mode === "preview" ? true : undefined,
          working_draft_id: args.mode === "preview" ? args.workingDraftId : undefined,
          working_draft_token: args.mode === "preview" ? args.workingDraftToken : undefined,
        },
      );
    },
    onSuccess: async (data, variables) => {
      args.setParticipantRemovalTarget(null);
      args.setParticipantRemovalReason("");
      await refreshAfterParticipantUpdate(
        {
          assignmentPlan: data.assignment_plan,
          refreshHint: data.refresh_hint,
        },
        data,
      );
      toast.success(
        data.assignment_plan
          ? `Removed ${variables.displayName} from the case anesthetist list. Assignment suggestions updated.`
          : `Removed ${variables.displayName} from the case anesthetist list.`,
      );
    },
  });
  const resolveConcernMutation = useMutation({
    mutationFn: (mutationArgs: {
      taskId: string;
      decision: "release" | "override_keep";
      reason: string;
      blockId: string | null;
      caseId: string | null;
      role: "B" | "C" | "D" | null;
    }) => {
      ensurePreviewActionable();
      return resolveAdminWorkspaceReviewerAssignmentConcern(
        mutationArgs.taskId,
        mutationArgs.decision,
        mutationArgs.reason,
      );
    },
    onSuccess: async (data, variables) => {
      args.setConcernResolutionTarget(null);
      args.setConcernResolutionReason("");
      await refreshAfterParticipantUpdate({ refreshHint: data.refresh_hint });
      toast.success(
        variables.decision === "release"
          ? "Task released for reassignment."
          : "Assignment kept and case staffing corrected.",
      );
    },
  });
  const exposureOverrideMutation = useMutation({
    mutationFn: (mutationArgs: {
      action: "fresh_assignment" | "reinstate_prior_work";
      caseId: string;
      reviewerUserId: string;
      reviewerDisplayName: string;
      reason: string;
    }) => {
      ensurePreviewActionable();
      if (args.mode === "preview") {
        ensurePreviewWorkingDraft();
      }
      const context = {
        accepted_version_id: effectiveAcceptedVersionId,
        block_id: effectiveBlockId,
        mode: args.mode,
        working_draft: args.mode === "preview" ? true : undefined,
        working_draft_id: args.mode === "preview" ? args.workingDraftId : undefined,
        working_draft_token: args.mode === "preview" ? args.workingDraftToken : undefined,
      };
      return mutationArgs.action === "fresh_assignment"
        ? createAdminWorkspaceExposureFreshAssignment(
            mutationArgs.caseId,
            mutationArgs.reviewerUserId,
            mutationArgs.reason,
            context,
          )
        : reinstateAdminWorkspaceExposurePriorWork(
            mutationArgs.caseId,
            mutationArgs.reviewerUserId,
            mutationArgs.reason,
            context,
          );
    },
    onSuccess: async (data, variables) => {
      await refreshAfterParticipantUpdate(
        {
          assignmentPlan: data.assignment_plan,
          refreshHint: data.refresh_hint,
        },
        data,
      );
      toast.success(
        variables.action === "fresh_assignment"
          ? `Started a fresh assignment for ${variables.reviewerDisplayName}. Prior work remains preserved.`
          : `Reinstated prior work for ${variables.reviewerDisplayName}.`,
      );
    },
  });

  return {
    addParticipantMutation,
    exposureOverrideMutation,
    refreshAfterParticipantUpdate,
    removeParticipantMutation,
    resolveConcernMutation,
  };
}
