import type { AdminWorkspaceCaseListItem } from "../../api/admin";
import { roleLabel } from "../../pageUtils";
import type { AdminCasesSearch } from "./workspace";
import type { AdminCaseTaskCardAction } from "./adminPageHelpers";

export type RaterCorrectionRole = "A" | "B" | "C" | "D";

export type RaterCorrectionTarget = {
  action: "open" | "cancel";
  taskId: string;
  role: RaterCorrectionRole;
  caseId: string;
  caseDisplayName: string;
  assigneeDisplayName?: string | null;
} | null;

type BuildRaterCorrectionTaskCardActionsArgs = {
  mode: NonNullable<AdminCasesSearch["mode"]>;
  onOpenRaterCorrection: (target: NonNullable<RaterCorrectionTarget>) => void;
  openEnabled: boolean;
  selectedCase: AdminWorkspaceCaseListItem | null;
  uiEnabled: boolean;
};

function hasSecondaryDownstreamEvidence(selectedCase: AdminWorkspaceCaseListItem) {
  return selectedCase.task_cards.some((item) => {
    if (!["B", "C", "D"].includes(String(item.role))) {
      return false;
    }
    const current = item.current;
    return Boolean(
      item.planned ||
        current?.task_id ||
        current?.task_uuid ||
        current?.current_assignment_decision_id ||
        current?.current_work_artifact_id ||
        current?.locked_at ||
        current?.submitted_at,
    );
  });
}

export function buildRaterCorrectionTaskCardActions({
  mode,
  onOpenRaterCorrection,
  openEnabled,
  selectedCase,
  uiEnabled,
}: BuildRaterCorrectionTaskCardActionsArgs): Partial<
  Record<RaterCorrectionRole, AdminCaseTaskCardAction[]>
> | undefined {
  if (!uiEnabled || mode !== "live" || !selectedCase) {
    return undefined;
  }
  const secondaryDownstreamEvidence = hasSecondaryDownstreamEvidence(selectedCase);
  const actionsByRole: Partial<Record<RaterCorrectionRole, AdminCaseTaskCardAction[]>> =
    {};

  for (const role of ["A", "B", "C", "D"] as const) {
    const card = selectedCase.task_cards.find((item) => item.role === role);
    const current = card?.current;
    const taskId = current?.task_id;
    if (!taskId) {
      continue;
    }

    const isOpenCorrection =
      current.work_kind === "rater_correction" &&
      Boolean(current.correction_request_id) &&
      String(current.status) !== "task_locked";
    const canRequestCorrection =
      openEnabled &&
      String(current.status) === "task_locked" &&
      (role !== "A" || !secondaryDownstreamEvidence);
    if (!isOpenCorrection && !canRequestCorrection) {
      continue;
    }

    const action = isOpenCorrection ? "cancel" : "open";
    actionsByRole[role] = [
      {
        label: action === "open" ? "Request Correction" : "Cancel Correction",
        ariaLabel:
          action === "open"
            ? `Request rater correction for ${roleLabel(role)} task`
            : `Cancel rater correction for ${roleLabel(role)} task`,
        title:
          action === "open"
            ? "Assign a correction task to the original submitter"
            : "Cancel the open rater correction request",
        onSelect: () => {
          onOpenRaterCorrection({
            action,
            taskId,
            role,
            caseId: selectedCase.case_id,
            caseDisplayName: selectedCase.case_display_name,
            assigneeDisplayName: current.assignee_display_name,
          });
        },
      },
    ];
  }

  return Object.keys(actionsByRole).length ? actionsByRole : undefined;
}
