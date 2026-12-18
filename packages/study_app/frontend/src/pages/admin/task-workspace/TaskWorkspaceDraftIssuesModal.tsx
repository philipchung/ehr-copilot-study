import { useMemo } from "react";

import type {
  AdminAssignmentPlan,
  TaskWorkspacePublishIssue,
} from "../../../api/admin";
import { ActionButton } from "../../../components/common/PageScaffold";
import { Modal } from "../../../components/common/Modal";
import { formatDateTimeLabel, roleLabel } from "../../../pageUtils";

function issueSeverityLabel(severity: TaskWorkspacePublishIssue["severity"]) {
  return severity === "blocker" ? "Blocked" : "Warning";
}

function scopeSummary(issue: TaskWorkspacePublishIssue) {
  const parts: string[] = [];
  if (issue.row_scoped) {
    parts.push("Task scoped");
  }
  if (issue.affected_roles.length) {
    parts.push(issue.affected_roles.map((role) => roleLabel(role)).join(" / "));
  }
  if (issue.affected_case_ids.length) {
    parts.push(
      `${issue.affected_case_ids.length} case${issue.affected_case_ids.length === 1 ? "" : "s"}`,
    );
  }
  if (issue.affected_task_ids.length) {
    parts.push(
      `${issue.affected_task_ids.length} task${issue.affected_task_ids.length === 1 ? "" : "s"}`,
    );
  }
  return parts;
}

export function TaskWorkspaceDraftIssuesModal(props: {
  onClose: () => void;
  onOpenPublishReview: () => void;
  onRecomputeAssignments: () => void | Promise<void>;
  onShowAffectedTasks: (issue: TaskWorkspacePublishIssue) => void;
  preview: AdminAssignmentPlan;
  selectedBlockLabel: string;
}) {
  const publishPreview = props.preview.publish_preview;
  const selectedAcceptedVersion = props.preview.selected_accepted_version;
  const liveVersion = props.preview.live_version;
  const issues = useMemo(() => publishPreview?.issues ?? [], [publishPreview?.issues]);
  const warningIssues = useMemo(
    () => issues.filter((issue) => issue.severity === "warning"),
    [issues],
  );
  const blockerIssues = useMemo(
    () => issues.filter((issue) => issue.severity === "blocker"),
    [issues],
  );
  const summaryOnlyIssues =
    issues.length === 0 &&
    ((publishPreview?.warning_count ?? 0) > 0 || (publishPreview?.blocker_count ?? 0) > 0);

  return (
    <Modal title="Assignment Plan Issues" onClose={props.onClose}>
      <div className="field-stack">
        <div className="page-card field-stack">
          <h3>Assignment Plan summary</h3>
          <div className="assignment-preview-checklist-grid">
            <div className="assignment-preview-checklist-item">
              <span>Block</span>
              <span>{props.selectedBlockLabel}</span>
            </div>
            <div className="assignment-preview-checklist-item">
              <span>Selected saved plan</span>
              <span>
                {selectedAcceptedVersion
                  ? `v${selectedAcceptedVersion.version_number}`
                  : "None selected"}
              </span>
            </div>
            <div className="assignment-preview-checklist-item">
              <span>Current live plan</span>
              <span>{liveVersion ? `v${liveVersion.version_number}` : "Not published yet"}</span>
            </div>
            <div className="assignment-preview-checklist-item">
              <span>Current assignment plan updated</span>
              <span>{formatDateTimeLabel(props.preview.working_draft?.generated_at ?? null)}</span>
            </div>
            <div className="assignment-preview-checklist-item">
              <span>Warnings</span>
              <span>{publishPreview?.warning_count ?? warningIssues.length}</span>
            </div>
            <div className="assignment-preview-checklist-item">
              <span>Blockers</span>
              <span>{publishPreview?.blocker_count ?? blockerIssues.length}</span>
            </div>
          </div>
        </div>

        {issues.length ? (
          <>
            {blockerIssues.length ? (
              <div className="field-stack">
                <h3>Blockers</h3>
                {blockerIssues.map((issue) => {
                  const scopeParts = scopeSummary(issue);
                  return (
                    <div
                      key={issue.code}
                      className="page-card field-stack admin-draft-issue-card"
                      data-testid={`draft-issue-card-${issue.code}`}
                    >
                      <div className="panel-header-row">
                        <strong>{issue.title}</strong>
                        <span className="status-chip admin-workspace-summary-chip is-blocked">
                          {issueSeverityLabel(issue.severity)}
                        </span>
                      </div>
                      <div className="panel-context-label">{issue.detail}</div>
                      {scopeParts.length ? (
                        <div className="admin-draft-issue-scope-row">
                          {scopeParts.map((part) => (
                            <span key={part} className="status-chip admin-workspace-summary-chip">
                              {part}
                            </span>
                          ))}
                        </div>
                      ) : null}
                      <div className="table-actions admin-draft-issue-actions">
                        {issue.row_scoped && issue.affected_rows.length ? (
                          <ActionButton
                            label={issue.action_label ?? "Show affected tasks"}
                            ariaLabel={`${issue.action_label ?? "Show affected tasks"} for ${issue.title}`}
                            size="dense"
                            variant="outline"
                            onClick={() => props.onShowAffectedTasks(issue)}
                          />
                        ) : null}
                        <ActionButton
                          label="Open Plan Review"
                          ariaLabel={`Open Plan Review for ${issue.title}`}
                          size="dense"
                          variant="ghost"
                          onClick={props.onOpenPublishReview}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : null}

            {warningIssues.length ? (
              <div className="field-stack">
                <h3>Warnings</h3>
                {warningIssues.map((issue) => {
                  const scopeParts = scopeSummary(issue);
                  return (
                    <div
                      key={issue.code}
                      className="page-card field-stack admin-draft-issue-card"
                      data-testid={`draft-issue-card-${issue.code}`}
                    >
                      <div className="panel-header-row">
                        <strong>{issue.title}</strong>
                        <span className="status-chip admin-workspace-summary-chip is-warning">
                          {issueSeverityLabel(issue.severity)}
                        </span>
                      </div>
                      <div className="panel-context-label">{issue.detail}</div>
                      {scopeParts.length ? (
                        <div className="admin-draft-issue-scope-row">
                          {scopeParts.map((part) => (
                            <span key={part} className="status-chip admin-workspace-summary-chip">
                              {part}
                            </span>
                          ))}
                        </div>
                      ) : null}
                      <div className="table-actions admin-draft-issue-actions">
                        {issue.code === "stale_accepted_version" ? (
                          <ActionButton
                            label="Recompute"
                            ariaLabel="Recompute Assignments"
                            size="dense"
                            variant="outline"
                            onClick={props.onRecomputeAssignments}
                          />
                        ) : null}
                        <ActionButton
                          label="Open Plan Review"
                          ariaLabel={`Open Plan Review for ${issue.title}`}
                          size="dense"
                          variant="ghost"
                          onClick={props.onOpenPublishReview}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : null}
          </>
        ) : summaryOnlyIssues ? (
          <div className="page-card field-stack">
            <div className="panel-context-label">
              Detailed assignment plan issues are unavailable for this view. Open plan review to inspect
              the blocker and warning summary.
            </div>
            {(publishPreview?.blockers.length ?? 0) > 0 ? (
              <ul className="assignment-preview-warning-list">
                {(publishPreview?.blockers ?? []).map((blocker) => (
                  <li key={blocker}>{blocker}</li>
                ))}
              </ul>
            ) : null}
            {(publishPreview?.warnings.length ?? 0) > 0 ? (
              <ul className="assignment-preview-warning-list">
                {(publishPreview?.warnings ?? []).map((warning) => (
                  <li key={warning}>{warning}</li>
                ))}
              </ul>
            ) : null}
            <div className="table-actions admin-draft-issue-actions">
              <ActionButton
                label="Open Plan Review"
                ariaLabel="Open Plan Review"
                size="dense"
                variant="ghost"
                onClick={props.onOpenPublishReview}
              />
            </div>
          </div>
        ) : (
          <div className="page-card field-stack">
            <div className="panel-empty-state">No blockers or warnings for the selected plan.</div>
          </div>
        )}
      </div>
    </Modal>
  );
}
