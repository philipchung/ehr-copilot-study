import { TaskContextResponse } from "../../../api/workflows";
import {
  AdminDrawerSection,
  AdminSideDrawer,
} from "../../../components/admin/AdminChrome";
import {
  ActionButton,
  CompactInfoCard,
} from "../../../components/common/PageScaffold";
import {
  formatDateTimeLabel,
  humanizeCaseStatus,
  humanizeTaskStatus,
} from "../../../pageUtils";
import { AssignmentHistoryPanel } from "../../admin/components/AssignmentHistoryPanel";
import { CorrectionPlanDiff } from "../../admin/components/CorrectionPlanDiff";
import { FinalHistoryPanel } from "./FinalHistoryPanel";
import { requireCurrentWorkArtifact } from "./shared/currentWorkArtifact";

type AdminReviewDetailsDrawerProps = {
  context: TaskContextResponse;
  taskLabel: string;
  open: boolean;
  onToggle: () => void;
  correctionReason: string;
  onCorrectionReasonChange: (value: string) => void;
  correctionPlan: string;
  onCorrectionPlanChange: (value: string) => void;
  correctionDisabled: boolean;
  onCreateCorrection: () => void;
};

function currentAssigneeLabel(context: TaskContextResponse) {
  const activeAssignment = context.assignment_history.find(
    (assignment) => assignment.role === context.task.role && assignment.released_at === null,
  );
  return (
    activeAssignment?.assigned_display_name ??
    context.task.assignee_user_id ??
    "Unassigned"
  );
}

export function AdminReviewDetailsDrawer(props: AdminReviewDetailsDrawerProps) {
  const currentWorkArtifact = requireCurrentWorkArtifact(props.context);

  return (
    <AdminSideDrawer
      title="Review Details"
      handleLabel="Details"
      open={props.open}
      onToggle={props.onToggle}
    >
      <div className="field-stack">
        <AdminDrawerSection
          title="Task summary"
          description="Read-only review metadata for this task."
        >
          <CompactInfoCard
            title="Summary"
            rows={[
              { label: "Task", value: props.taskLabel },
              { label: "Role", value: props.context.task.role },
              {
                label: "Task status",
                value: humanizeTaskStatus(props.context.task.status),
              },
              {
                label: "Case status",
                value: humanizeCaseStatus(props.context.case.status),
              },
              {
                label: "Assignee",
                value: currentAssigneeLabel(props.context),
              },
              {
                label: "Due at",
                value: formatDateTimeLabel(props.context.task.due_at),
              },
              {
                label: "Started at",
                value: formatDateTimeLabel(
                  currentWorkArtifact.started_at ?? currentWorkArtifact.opened_at,
                ),
              },
              {
                label: "Submitted at",
                value: formatDateTimeLabel(
                  currentWorkArtifact.submitted_at ?? currentWorkArtifact.locked_at,
                ),
              },
              ...(props.context.latest_final
                ? [
                    {
                      label: "Latest final version",
                      value: props.context.latest_final.final_version,
                    },
                  ]
                : []),
            ]}
          />
        </AdminDrawerSection>
        <AdminDrawerSection
          title="Assignment History"
          description="Published and released assignment decisions for this case."
        >
          <AssignmentHistoryPanel assignments={props.context.assignment_history} />
        </AdminDrawerSection>
        <AdminDrawerSection
          title="Final Revision History"
          description="Completed final revisions recorded for this task."
        >
          <FinalHistoryPanel finals={props.context.final_history} />
        </AdminDrawerSection>
        <AdminDrawerSection
          title="Correction"
          description="Create a new immutable correction revision that supersedes the latest completed final."
        >
          <div className="field-stack">
            <textarea
              rows={3}
              value={props.correctionReason}
              onChange={(event) =>
                props.onCorrectionReasonChange(event.target.value)
              }
            />
            <textarea
              rows={8}
              value={props.correctionPlan}
              onChange={(event) => props.onCorrectionPlanChange(event.target.value)}
            />
            {props.context.latest_final ? (
              <CorrectionPlanDiff
                currentPlanText={props.context.latest_final.plan_text}
                proposedPlanText={props.correctionPlan}
              />
            ) : null}
            <ActionButton
              label="Create correction revision"
              help="Create a new final revision with the updated content and a correction reason."
              testId="create-correction"
              disabled={props.correctionDisabled}
              onClick={props.onCreateCorrection}
            />
          </div>
        </AdminDrawerSection>
      </div>
    </AdminSideDrawer>
  );
}
