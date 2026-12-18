import type { AdminWorkspaceCaseListItem } from "../../api/admin";
import { roleLabel } from "../../pageUtils";
import type { AdminCaseTaskCardAction } from "./adminPageHelpers";
import type { AdminCasesSearch } from "./workspace";

export type AnesAStepReopenActionTarget = {
  taskId: string;
  caseId: string;
  caseDisplayName: string;
  currentStep?: string | null;
  expectedTaskWorkArtifactId?: string | null;
  assigneeDisplayName?: string | null;
} | null;

type BuildAnesAStepReopenTaskCardActionsArgs = {
  mode: NonNullable<AdminCasesSearch["mode"]>;
  onOpenAnesAStepReopen: (
    target: NonNullable<AnesAStepReopenActionTarget>,
  ) => void;
  selectedCase: AdminWorkspaceCaseListItem | null;
};

const ACTIVE_TASK_STATUSES = new Set([
  "task_assigned",
  "task_in_progress",
  "task_overdue_warning",
  "task_overdue_escalated",
]);

const REOPENABLE_CURRENT_STEPS = new Set([
  "chat_ehr_chart_review",
  "updated_plan",
  "utility_questionnaire",
]);

export function buildAnesAStepReopenTaskCardActions({
  mode,
  onOpenAnesAStepReopen,
  selectedCase,
}: BuildAnesAStepReopenTaskCardActionsArgs): Partial<
  Record<"A", AdminCaseTaskCardAction[]>
> | undefined {
  if (mode !== "live" || !selectedCase) {
    return undefined;
  }
  const card = selectedCase.task_cards.find((item) => item.role === "A");
  const current = card?.current;
  const taskId = current?.task_id;
  const currentStep = current?.task_step ? String(current.task_step) : null;
  if (
    !taskId ||
    !current?.current_work_artifact_id ||
    !current.assignee_user_id ||
    String(current.work_kind) !== "standard" ||
    !ACTIVE_TASK_STATUSES.has(String(current.status)) ||
    !currentStep ||
    !REOPENABLE_CURRENT_STEPS.has(currentStep)
  ) {
    return undefined;
  }

  return {
    A: [
      {
        label: "Reopen Step",
        ariaLabel: `Reopen active ${roleLabel("A")} workflow step`,
        title: "Rollback the active Anes-A task to an earlier workflow step",
        onSelect: () => {
          onOpenAnesAStepReopen({
            taskId,
            caseId: selectedCase.case_id,
            caseDisplayName: selectedCase.case_display_name,
            currentStep,
            expectedTaskWorkArtifactId: current.current_work_artifact_id,
            assigneeDisplayName: current.assignee_display_name,
          });
        },
      },
    ],
  };
}
