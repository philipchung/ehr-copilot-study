import { useState, type Dispatch, type SetStateAction } from "react";

import { useQuery } from "@tanstack/react-query";

import {
  getBlockIntakeHistory,
  type BlockIntakeAuditHistoryResponse,
} from "../../../api/admin";
import type {
  AdminAssignmentPlan,
  AdminWorkspaceContextParams,
  AdminWorkspaceCaseDetail,
  BlockSummary,
} from "../../../api/admin";
import { queryKeys } from "../../../api/queryKeys";
import { AdminBlockIntakeHistoryModal } from "../AdminBlockIntakeHistoryModal";
import { Modal } from "../../../components/common/Modal";
import { FieldLabel } from "../../../components/common/PageScaffold";
import type { AdminCasesSearch } from "../workspace";
import { BulkReleaseModal } from "../../../components/admin/BulkReleaseModal";
import { ReleaseImpactModal } from "../components/ReleaseImpactModal";
import type { AdminCasesWorkspaceState } from "../useAdminCasesWorkspace";
import { formatDateTimeLabel, roleLabel } from "../../../pageUtils";
import {
  TaskWorkspaceAssignmentControlsModal,
  type ExposureOverrideTarget,
} from "./TaskWorkspaceAssignmentControlsModal";
import { TaskWorkspaceBlockPickerModal } from "./TaskWorkspaceBlockPickerModal";
import { TaskWorkspaceConcernResolutionModal } from "./TaskWorkspaceConcernResolutionModal";
import { TaskWorkspaceParticipantRemovalModal } from "./TaskWorkspaceParticipantRemovalModal";
import type { TaskWorkspaceCapabilities } from "./taskWorkspaceCapabilities";
import type {
  AssignmentControlsTarget,
  BulkReleaseDialogState,
  ConcernResolutionTarget,
  ParticipantRemovalTarget,
  ReleaseDialogState,
} from "./taskWorkspaceTypes";
import type { BlockPickerGroup } from "./useAdminTaskWorkspaceViewModel";
import type { PlannerInputMutationCompletion } from "./useAdminTaskWorkspaceMutations";

type AsyncMutation<TArgs> = {
  error: unknown;
  isError: boolean;
  isPending: boolean;
  mutateAsync: (args: TArgs) => Promise<unknown>;
  reset?: () => void;
};

type AsyncQuery<TData> = {
  data: TData | undefined;
  isError: boolean;
  isFetching?: boolean;
  isLoading: boolean;
  errorMessage?: string | null;
  retry?: () => void | Promise<void>;
};

function ExposureOverrideModal(props: {
  error: unknown;
  exposureOverrideReason: string;
  exposureOverrideTarget: ExposureOverrideTarget;
  isPending: boolean;
  onConfirm: () => void;
  reset?: () => void;
  setExposureOverrideReason: (value: string) => void;
  setExposureOverrideTarget: (value: ExposureOverrideTarget | null) => void;
}) {
  const isFreshAssignment = props.exposureOverrideTarget.action === "fresh_assignment";
  return (
    <Modal
      title={
        isFreshAssignment
          ? `Fresh Assignment · ${props.exposureOverrideTarget.reviewerDisplayName}`
          : `Reinstate Prior Work · ${props.exposureOverrideTarget.reviewerDisplayName}`
      }
      onClose={() => {
        props.setExposureOverrideTarget(null);
        props.setExposureOverrideReason("");
        props.reset?.();
      }}
      panelClassName="modal-panel-medium"
    >
      <div className="field-stack">
        <p>
          {isFreshAssignment
            ? "Start a blank assignment for this reviewer while keeping their prior work preserved for audit and possible restoration."
            : "Reconnect this reviewer to preserved prior work for the blocked assignment."}
        </p>
        <label className="field-stack">
          <FieldLabel
            label="Override reason"
            help="Explain why this exposure override is being applied."
          />
          <textarea
            rows={4}
            value={props.exposureOverrideReason}
            onChange={(event) => props.setExposureOverrideReason(event.target.value)}
            placeholder="Override reason"
          />
        </label>
        {props.error ? (
          <div className="field-error">{(props.error as Error).message}</div>
        ) : null}
        <div className="modal-actions">
          <button
            type="button"
            className="ghost-button"
            onClick={() => {
              props.setExposureOverrideTarget(null);
              props.setExposureOverrideReason("");
              props.reset?.();
            }}
          >
            Cancel
          </button>
          <button
            type="button"
            className={isFreshAssignment ? "danger-button" : "success-button"}
            disabled={!props.exposureOverrideReason.trim() || props.isPending}
            onClick={props.onConfirm}
          >
            {props.isPending
              ? "Saving..."
              : isFreshAssignment
                ? "Fresh Assignment"
                : "Reinstate Prior Work"}
          </button>
        </div>
      </div>
    </Modal>
  );
}

export function WorkspaceDialogs(props: {
  addParticipantMutation: AsyncMutation<{ caseId: string; userId: string; displayName: string }>;
  assignmentControlsTarget: AssignmentControlsTarget;
  blockPickerGroups: BlockPickerGroup[];
  blockPickerOpen: boolean;
  bulkReleaseDialog: BulkReleaseDialogState;
  bulkReleaseDialogCanConfirm: boolean;
  caseDetail: AdminWorkspaceCaseDetail | null;
  caseDetailQuery: AsyncQuery<AdminWorkspaceCaseDetail>;
  capabilities: TaskWorkspaceCapabilities;
  concernResolutionReason: string;
  concernResolutionTarget: ConcernResolutionTarget;
  exposureOverrideMutation: AsyncMutation<ExposureOverrideTarget & { reason: string }>;
  mode: NonNullable<AdminCasesSearch["mode"]>;
  normalizedTaskWorkspaceState: AdminCasesSearch;
  onConfirmBulkRelease: () => Promise<void>;
  onConfirmConcernResolution: () => void;
  onConfirmParticipantRemoval: () => void;
  onConfirmRelease: () => Promise<void>;
  onPlannerInputMutationCompleted: (
    completion: PlannerInputMutationCompletion,
  ) => Promise<void> | void;
  participantRemovalReason: string;
  participantRemovalTarget: ParticipantRemovalTarget;
  preview: AdminAssignmentPlan | null;
  previewUnassignableCases: Array<{
    case_id: string;
    unassignable_roles: string[];
  }>;
  releaseDialog: ReleaseDialogState;
  releaseDialogCanConfirm: boolean;
  restrictionMutationContext?: AdminWorkspaceContextParams;
  removeParticipantMutation: AsyncMutation<{
    caseId: string;
    userId: string;
    reason: string;
    displayName: string;
  }>;
  resolveConcernMutation: AsyncMutation<{
    taskId: string;
    decision: "release" | "override_keep";
    reason: string;
    blockId: string | null;
    caseId: string | null;
    role: "B" | "C" | "D" | null;
  }>;
  search: AdminCasesSearch;
  selectedBlock: BlockSummary | AdminCasesWorkspaceState["selectableBlocks"][number] | null;
  selectedBlockLabel: string;
  selectedParticipantUserId: string;
  selectedTaskIdList: string[];
  setAssignmentControlsTarget: (value: AssignmentControlsTarget) => void;
  setBlockPickerOpen: (value: boolean) => void;
  setBulkReleaseDialog: Dispatch<SetStateAction<BulkReleaseDialogState>>;
  setConcernResolutionReason: (value: string) => void;
  setConcernResolutionTarget: (value: ConcernResolutionTarget) => void;
  setParticipantRemovalReason: (value: string) => void;
  setParticipantRemovalTarget: (value: ParticipantRemovalTarget) => void;
  setReleaseDialog: Dispatch<SetStateAction<ReleaseDialogState>>;
  setSelectedParticipantUserId: (value: string) => void;
  setSelectedBlockIntakeHistoryTarget: (value: BlockSummary | null) => void;
  selectedBlockIntakeHistoryTarget: BlockSummary | null;
  workspace: AdminCasesWorkspaceState;
}) {
  const [exposureOverrideTarget, setExposureOverrideTarget] =
    useState<ExposureOverrideTarget | null>(null);
  const [exposureOverrideReason, setExposureOverrideReason] = useState("");
  const intakeHistoryQuery = useQuery<BlockIntakeAuditHistoryResponse>({
    queryKey: queryKeys.blocks.intakeHistory(props.selectedBlockIntakeHistoryTarget?.id),
    queryFn: async () => {
      if (!props.selectedBlockIntakeHistoryTarget?.id) {
        throw new Error("No block selected.");
      }
      return getBlockIntakeHistory(props.selectedBlockIntakeHistoryTarget.id);
    },
    enabled: Boolean(props.selectedBlockIntakeHistoryTarget?.id),
  });

  return (
    <>
      {props.blockPickerOpen ? (
        <TaskWorkspaceBlockPickerModal
          blockPickerGroups={props.blockPickerGroups}
          onViewIntakeHistory={(block) => {
            props.setSelectedBlockIntakeHistoryTarget(block);
            props.setBlockPickerOpen(false);
          }}
          searchBlockId={props.search.block_id}
          setBlockPickerOpen={props.setBlockPickerOpen}
          workspace={props.workspace}
        />
      ) : null}

      {props.assignmentControlsTarget ? (
        <TaskWorkspaceAssignmentControlsModal
          addParticipantMutation={props.addParticipantMutation}
          canEditCaseParticipants={props.capabilities.canManageCaseParticipants}
          canEditRestrictions={props.capabilities.canEditPlannerRestrictions}
          canOverrideExposureBlocks={props.capabilities.canEditPlannerRestrictions}
          canResolveAssignmentConcern={props.capabilities.canResolveAssignmentConcern}
          caseDetail={props.caseDetail}
          normalizedTaskWorkspaceState={props.normalizedTaskWorkspaceState}
          onClose={() => {
            props.setAssignmentControlsTarget(null);
            props.setSelectedParticipantUserId("");
            setExposureOverrideTarget(null);
            setExposureOverrideReason("");
            props.addParticipantMutation.reset?.();
            props.exposureOverrideMutation.reset?.();
          }}
          onPlannerInputMutationCompleted={props.onPlannerInputMutationCompleted}
          queryState={{
            errorMessage: props.caseDetailQuery.errorMessage ?? null,
            isError: props.caseDetailQuery.isError,
            isFetching: props.caseDetailQuery.isFetching ?? false,
            isLoading: props.caseDetailQuery.isLoading,
            retry: props.caseDetailQuery.retry ?? (() => undefined),
          }}
          restrictionMutationContext={props.restrictionMutationContext}
          selectedParticipantUserId={props.selectedParticipantUserId}
          setConcernResolutionTarget={props.setConcernResolutionTarget}
          setExposureOverrideTarget={setExposureOverrideTarget}
          setParticipantRemovalTarget={props.setParticipantRemovalTarget}
          setSelectedParticipantUserId={props.setSelectedParticipantUserId}
          target={props.assignmentControlsTarget}
        />
      ) : null}

      {props.capabilities.canManageCaseParticipants &&
      props.participantRemovalTarget &&
      props.assignmentControlsTarget ? (
        <TaskWorkspaceParticipantRemovalModal
          error={props.removeParticipantMutation.isError ? props.removeParticipantMutation.error : null}
          isPending={props.removeParticipantMutation.isPending}
          onConfirm={props.onConfirmParticipantRemoval}
          participantRemovalReason={props.participantRemovalReason}
          participantRemovalTarget={props.participantRemovalTarget}
          setParticipantRemovalReason={props.setParticipantRemovalReason}
          setParticipantRemovalTarget={props.setParticipantRemovalTarget}
        />
      ) : null}

      {props.capabilities.canResolveAssignmentConcern && props.concernResolutionTarget ? (
        <TaskWorkspaceConcernResolutionModal
          concernResolutionReason={props.concernResolutionReason}
          concernResolutionTarget={props.concernResolutionTarget}
          error={props.resolveConcernMutation.isError ? props.resolveConcernMutation.error : null}
          isPending={props.resolveConcernMutation.isPending}
          onConfirm={props.onConfirmConcernResolution}
          setConcernResolutionReason={props.setConcernResolutionReason}
          setConcernResolutionTarget={props.setConcernResolutionTarget}
        />
      ) : null}

      {props.capabilities.canEditPlannerRestrictions && exposureOverrideTarget ? (
        <ExposureOverrideModal
          error={
            props.exposureOverrideMutation.isError
              ? props.exposureOverrideMutation.error
              : null
          }
          exposureOverrideReason={exposureOverrideReason}
          exposureOverrideTarget={exposureOverrideTarget}
          isPending={props.exposureOverrideMutation.isPending}
          onConfirm={() => {
            void props.exposureOverrideMutation
              .mutateAsync({
                ...exposureOverrideTarget,
                reason: exposureOverrideReason,
              })
              .then(() => {
                setExposureOverrideTarget(null);
                setExposureOverrideReason("");
              })
              .catch(() => undefined);
          }}
          reset={props.exposureOverrideMutation.reset}
          setExposureOverrideReason={setExposureOverrideReason}
          setExposureOverrideTarget={setExposureOverrideTarget}
        />
      ) : null}

      {props.releaseDialog ? (
        <ReleaseImpactModal
          title={`Release Impact · ${roleLabel(props.releaseDialog.target.role)}`}
          reason={props.releaseDialog.reason}
          canConfirm={props.releaseDialogCanConfirm}
          onReasonChange={(value) =>
            props.setReleaseDialog((current) =>
              current ? { ...current, reason: value } : current,
            )
          }
          preview={props.releaseDialog.preview}
          loading={props.releaseDialog.loading}
          error={props.releaseDialog.error}
          onConfirm={props.onConfirmRelease}
          onClose={() => props.setReleaseDialog(null)}
        />
      ) : null}

      {props.bulkReleaseDialog ? (
        <BulkReleaseModal
          taskIds={props.bulkReleaseDialog.taskIds}
          reason={props.bulkReleaseDialog.reason}
          canConfirm={props.bulkReleaseDialogCanConfirm}
          onReasonChange={(value) =>
            props.setBulkReleaseDialog((current) =>
              current ? { ...current, reason: value } : current,
            )
          }
          preview={props.bulkReleaseDialog.preview}
          loading={props.bulkReleaseDialog.loading}
          error={props.bulkReleaseDialog.error}
          onConfirm={props.onConfirmBulkRelease}
          onClose={() => props.setBulkReleaseDialog(null)}
          roleLabel={roleLabel}
          formatDateTimeLabel={formatDateTimeLabel}
        />
      ) : null}

      <AdminBlockIntakeHistoryModal
        blockLabel={props.selectedBlockIntakeHistoryTarget?.display_label ?? null}
        errorMessage={
          intakeHistoryQuery.isError
            ? intakeHistoryQuery.error instanceof Error
              ? intakeHistoryQuery.error.message
              : "Unable to load intake history for this block."
            : null
        }
        isLoading={intakeHistoryQuery.isLoading || intakeHistoryQuery.isFetching}
        isOpen={props.selectedBlockIntakeHistoryTarget !== null}
        items={intakeHistoryQuery.isFetching ? [] : intakeHistoryQuery.data?.items ?? []}
        onClose={() => props.setSelectedBlockIntakeHistoryTarget(null)}
      />
    </>
  );
}
