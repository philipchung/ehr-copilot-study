import { ActionButton } from "../../../components/common/PageScaffold";
import { TimeReferenceStack } from "../../../components/common/TimeReferenceStack";
import { HeaderFilterMenu } from "../../../components/tables/HeaderFilterMenu";
import type { RuntimeSettingsResponse } from "../../../api/admin";
import { formatDateTimeLabelWithOptions } from "../../../pageUtils";
import { humanizeOperationsStatusValue } from "./operationsDisplay";

type OperationSummary = NonNullable<RuntimeSettingsResponse["operations"]>[number];

function operationTone(operation: OperationSummary) {
  if (!operation.enabled) {
    return "disabled";
  }
  if (operation.last_status === "failed") {
    return "danger";
  }
  if (operation.last_status === "pending" || operation.last_status === "running") {
    return "warning";
  }
  if (operation.last_status === "succeeded") {
    return "success";
  }
  return "neutral";
}

function operationStateLabel(operation: OperationSummary) {
  return operation.enabled ? "Enabled" : "Disabled";
}

function operationBadgeLabel(operation: OperationSummary) {
  return operation.enabled ? "On" : "Off";
}

function operationStatusLabel(operation: OperationSummary) {
  return operation.last_status ? humanizeOperationsStatusValue(operation.last_status) : "Never run";
}

function operationNextRunLabel(operation: OperationSummary, displayTimeZone: string) {
  if (!operation.enabled) {
    return "Paused";
  }
  if (!operation.next_run_at) {
    return "No next run";
  }
  return formatDateTimeLabelWithOptions(operation.next_run_at, {
    includeTimeZone: true,
    timeZone: displayTimeZone,
  });
}

export function OperationsControlRail(props: {
  displayTimeZone: string;
  isQueueOverdueScanPending: boolean;
  isRunExportsPending: boolean;
  isRunPendingJobsPending: boolean;
  isRunPgDumpPending: boolean;
  isSendRaterStatusEmailsPending: boolean;
  operations: RuntimeSettingsResponse["operations"] | undefined;
  studyTimezone: string;
  onQueueOverdueScan: () => void;
  onRunExports: () => void;
  onRunPendingJobs: () => void;
  onRunPgDump: () => void;
  onSendRaterStatusEmails: () => void;
}) {
  return (
    <div className="page-card compact-panel admin-operations-control-rail">
      <div className="admin-operations-control-rail-statuses">
        {props.operations?.map((operation) => (
          <HeaderFilterMenu
            key={operation.job_type}
            label={operation.label}
            align="start"
            hideChevron
            triggerAriaLabel={`${operation.label} operation status`}
            triggerClassName="admin-operations-status-chip-trigger"
            triggerContent={
              <div
                className="admin-operations-status-chip"
                data-tone={operationTone(operation)}
                data-enabled={operation.enabled ? "true" : "false"}
                data-testid={`operations-status-chip-${operation.job_type}`}
              >
                <div className="admin-operations-status-chip-header">
                  <strong>{operation.label}</strong>
                  <span className="admin-operations-status-chip-badge">
                    {operationBadgeLabel(operation)}
                  </span>
                </div>
                <div className="admin-operations-status-chip-meta">
                  <span className="admin-operations-status-chip-state">
                    {operationStatusLabel(operation)}
                  </span>
                  {operation.enabled || operation.next_run_at ? (
                    <span className="admin-operations-status-chip-next">
                      {operationNextRunLabel(operation, props.displayTimeZone)}
                    </span>
                  ) : null}
                </div>
              </div>
            }
          >
            <div className="field-stack admin-operations-status-popover">
              <div className="table-filter-popover-header-row">
                <strong>{operation.label}</strong>
                <span className="panel-context-label">{operation.job_type}</span>
              </div>
              <div className="field-stack">
                <div className="admin-operations-status-popover-row">
                  <span className="panel-context-label">Enabled</span>
                  <strong>{operation.enabled ? "Yes" : "No"}</strong>
                </div>
                <div className="admin-operations-status-popover-row">
                  <span className="panel-context-label">Last status</span>
                  <strong>{operationStatusLabel(operation)}</strong>
                </div>
                <div className="admin-operations-status-popover-row">
                  <span className="panel-context-label">Next run</span>
                  {operation.next_run_at ? (
                    <TimeReferenceStack
                      allowDisclosure
                      density="compact"
                      displayTimeZone={props.displayTimeZone}
                      mode="study"
                      studyTimeZone={props.studyTimezone}
                      timestamp={operation.next_run_at}
                    />
                  ) : (
                    <strong>{operation.enabled ? "No next run" : "Paused"}</strong>
                  )}
                </div>
              </div>
            </div>
          </HeaderFilterMenu>
        ))}
      </div>
      <div className="admin-operations-control-rail-actions">
        <ActionButton
          label="Run exports now"
          help="Immediately generate archival and analysis exports using the current settings."
          onClick={props.onRunExports}
          disabled={props.isRunExportsPending}
          variant="primary"
          size="dense"
        />
        <ActionButton
          label="Run pending jobs"
          help="Ask the worker to process currently queued jobs now."
          onClick={props.onRunPendingJobs}
          disabled={props.isRunPendingJobsPending}
          variant="primary"
          size="dense"
        />
        <ActionButton
          label="Run pg_dump now"
          help="Immediately create a database backup dump using the current backup settings."
          onClick={props.onRunPgDump}
          disabled={props.isRunPgDumpPending}
          variant="outline"
          size="dense"
        />
        <ActionButton
          label="Send rater emails now"
          help="Queue current pending and completed count emails for opted-in raters."
          onClick={props.onSendRaterStatusEmails}
          disabled={props.isSendRaterStatusEmailsPending}
          variant="outline"
          size="dense"
        />
        <ActionButton
          label="Queue overdue scan"
          help="Immediately queue an overdue task scan."
          onClick={props.onQueueOverdueScan}
          disabled={props.isQueueOverdueScanPending}
          variant="outline"
          size="dense"
        />
      </div>
    </div>
  );
}
