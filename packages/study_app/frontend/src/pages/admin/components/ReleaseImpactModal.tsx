import { ReleasePreviewResponse } from "../../../api/admin";
import { MetricCard } from "../../../components/admin/MetricCard";
import { AdminLifecycleChip } from "../../../components/admin/AdminLifecycleChip";
import { CaseTaskIdentity } from "../../../components/CaseTaskIdentity";
import { Modal } from "../../../components/common/Modal";
import { FieldLabel } from "../../../components/common/PageScaffold";
import { ResizableDataTable } from "../../../components/tables/ResizableDataTable";
import {
  formatDateTimeLabel,
  roleLabel,
} from "../../../pageUtils";
import { buildAdminTaskStatusBadge, buildAdminTaskStepBadge } from "../adminPageHelpers";
export function ReleaseImpactModal(props: {
  title: string;
  reason: string;
  canConfirm?: boolean;
  onReasonChange: (value: string) => void;
  preview: ReleasePreviewResponse | null;
  loading: boolean;
  error?: string | null;
  onConfirm: () => void | Promise<void>;
  onClose: () => void;
}) {
  const preview = props.preview;
  return (
    <Modal title={props.title} onClose={props.onClose} wide>
      <div className="field-stack">
        <label className="field-stack">
          <FieldLabel label="Release reason" help="Explain why this task should be released so the admin audit trail is clear." />
          <textarea rows={4} value={props.reason} onChange={(event) => props.onReasonChange(event.target.value)} />
        </label>
        {props.loading ? <div>Loading release impact...</div> : null}
        {props.error ? <div className="field-error">{props.error}</div> : null}
        {preview ? (
          <>
            <div className="metric-grid">
              <MetricCard label="Affected tasks" value={preview.affected_task_count} />
              <MetricCard label="Affected assignments" value={preview.affected_assignment_count} />
              <MetricCard
                label="Current assignee"
                value={preview.target_task.assignee_display_name ?? preview.target_task.assignee_user_id ?? "Unassigned"}
              />
            </div>
            <div className="page-card field-stack">
              <CaseTaskIdentity
                variant="title"
                caseDisplayName={preview.target_task.case_display_name}
                caseId={preview.target_task.case_id}
                taskId={preview.target_task.task_id}
                contextLabel={`Target role: ${roleLabel(preview.target_task.role)}`}
              />
              <div>
                Confirming this release will clear the assignee and due date from the affected tasks, and mark the matching assignments released.
              </div>
              {preview.requires_destructive_confirmation ? (
                <div className="field-warning">
                  This release includes started or in-progress reviewer work. The task will be removed from the current rater and any unsubmitted local work in that browser will not be submitted.
                </div>
              ) : null}
            </div>
            <div className="table-scroll">
              <ResizableDataTable
                className="summary-table admin-review-table"
                initialWidths={[14, 10, 24, 14, 20, 18]}
                columns={[
                  { key: "case", label: "Case ID" },
                  { key: "role", label: "Role" },
                  { key: "assignee", label: "Assignee" },
                  { key: "status", label: "Status" },
                  { key: "task_step", label: "Task stage" },
                  { key: "due", label: "Due" },
                ]}
              >
                {preview.affected_tasks.map((task) => (
                  <tr key={`release-impact-task-${task.task_id}`}>
                    <td>
                      <CaseTaskIdentity
                        caseDisplayName={task.case_display_name}
                        caseId={task.case_id}
                        taskId={task.task_id}
                        className="case-task-identity--table"
                      />
                    </td>
                    <td>{roleLabel(task.role)}</td>
                    <td>{task.assignee_display_name ?? task.assignee_user_id ?? "Unassigned"}</td>
                    <td>
                      <AdminLifecycleChip {...buildAdminTaskStatusBadge(task.status)} />
                    </td>
                    <td>
                      {(() => {
                        const badge = buildAdminTaskStepBadge({
                          status: task.status,
                          taskStep: task.task_step,
                        });
                        return badge ? <AdminLifecycleChip {...badge} /> : "—";
                      })()}
                    </td>
                    <td>{formatDateTimeLabel(task.due_at)}</td>
                  </tr>
                ))}
              </ResizableDataTable>
            </div>
          </>
        ) : null}
        <div className="modal-actions">
          <button type="button" className="ghost-button" onClick={props.onClose}>
            Cancel
          </button>
          <button
            type="button"
            className="danger-button"
            disabled={
              props.loading ||
              !preview ||
              !props.reason.trim() ||
              props.canConfirm === false
            }
            onClick={() => void props.onConfirm()}
          >
            Confirm release
          </button>
        </div>
      </div>
    </Modal>
  );
}
