import { BulkReleasePreviewResponse } from "../../api/admin";
import { CaseTaskIdentity } from "../CaseTaskIdentity";
import { buildAdminTaskStatusBadge, buildAdminTaskStepBadge } from "../../pages/admin/adminPageHelpers";
import { Modal } from "../common/Modal";
import { AdminLifecycleChip } from "./AdminLifecycleChip";
import { MetricCard } from "./MetricCard";
import { ResizableDataTable } from "../tables/ResizableDataTable";

export function BulkReleaseModal(props: {
  taskIds: string[];
  reason: string;
  canConfirm?: boolean;
  onReasonChange: (value: string) => void;
  preview: BulkReleasePreviewResponse | null;
  loading: boolean;
  error?: string | null;
  onConfirm: () => void | Promise<void>;
  onClose: () => void;
  roleLabel: (role: "A" | "B" | "C" | "D") => string;
  formatDateTimeLabel: (value: string | null | undefined) => string;
}) {
  return (
    <Modal title={`Bulk Release Preview · ${props.taskIds.length} task(s)`} onClose={props.onClose} wide>
      <div className="field-stack">
        <label className="field-stack">
          <span className="field-label">Release reason</span>
          <span className="panel-context-label">
            Explain why these tasks are being released so the admin audit trail is clear.
          </span>
          <textarea
            rows={4}
            value={props.reason}
            onChange={(event) => props.onReasonChange(event.target.value)}
          />
        </label>
        {props.loading ? <div>Loading bulk release impact...</div> : null}
        {props.error ? <div className="field-error">{props.error}</div> : null}
        {props.preview ? (
          <>
            <div className="metric-grid">
              <MetricCard label="Selected tasks" value={props.taskIds.length} />
              <MetricCard label="Affected tasks" value={props.preview.affected_task_count} />
              <MetricCard
                label="Affected assignments"
                value={props.preview.affected_assignment_count}
              />
            </div>
            <div className="page-card field-stack">
              <div>
                Confirming this release will clear the assignee and due date from the
                selected tasks, and mark any matching assignments released.
              </div>
              {props.preview.requires_destructive_confirmation ? (
                <div className="field-warning">
                  This bulk release includes started or in-progress reviewer work. The selected tasks will be removed from current raters and any unsubmitted local work in those browsers will not be submitted.
                </div>
              ) : null}
            </div>
            <div className="table-scroll">
              <ResizableDataTable
                className="summary-table admin-review-table"
                initialWidths={[14, 10, 24, 14, 20, 18]}
                storageKey="study-app:table-widths:bulk-release-impact"
                columns={[
                  { key: "case", label: "Case ID" },
                  { key: "role", label: "Role" },
                  { key: "assignee", label: "Assignee" },
                  { key: "status", label: "Status" },
                  { key: "task_step", label: "Task stage" },
                  { key: "due", label: "Due" },
                ]}
              >
                {props.preview.affected_tasks.map((task) => (
                  <tr key={`bulk-release-impact-task-${task.task_id}`}>
                    <td>
                      <CaseTaskIdentity
                        caseDisplayName={task.case_display_name}
                        caseId={task.case_id}
                        taskId={task.task_id}
                        className="case-task-identity--table"
                      />
                    </td>
                    <td>{props.roleLabel(task.role)}</td>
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
                    <td>{props.formatDateTimeLabel(task.due_at)}</td>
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
              !props.preview ||
              !props.reason.trim() ||
              props.canConfirm === false
            }
            onClick={() => void props.onConfirm()}
          >
            Confirm bulk release
          </button>
        </div>
      </div>
    </Modal>
  );
}
