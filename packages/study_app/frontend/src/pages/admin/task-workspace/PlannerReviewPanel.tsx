import { useEffect, useId, useMemo, useRef, useState } from "react";

import {
  resolveAdminTaskWorkspaceImpactRowPolicy,
  resolveAdminTaskWorkspacePublishGate,
  summarizeAdminTaskWorkspacePublishPreview,
  type AdminAssignmentPlan,
} from "../../../api/admin";
import type { TaskWorkspacePublishImpactRow } from "../../../api/types";
import { XCircleIcon } from "../../../components/Icons";
import {
  formatDateTimeLabel,
  NEEDS_ASSIGNMENT_LABEL,
  roleLabel,
} from "../../../pageUtils";

type PublishPolicyBucket = "publish" | "confirm_force_release" | "queue" | "blocked";

function sameStringSet(left: string[], right: string[]) {
  return left.length === right.length && left.every((value, index) => value === right[index]);
}

function uniqueSortedStrings(values: Array<string | null | undefined>) {
  return Array.from(new Set(values.filter((value): value is string => Boolean(value)))).sort();
}

function forceReleaseConfirmationKeyForRow(row: TaskWorkspacePublishImpactRow) {
  return row.force_release_confirmation_key;
}

function evaluatorLabelPart(value: string | null | undefined) {
  const label = value?.trim();
  return {
    label: label || NEEDS_ASSIGNMENT_LABEL,
    needsAssignment: !label,
  };
}

function evaluatorChangeParts(row: TaskWorkspacePublishImpactRow) {
  if (row.change_type === "unchanged") {
    return null;
  }
  if (row.change_type === "release") {
    return {
      current: evaluatorLabelPart(row.current_assignee_display_name),
      planned: evaluatorLabelPart(null),
    };
  }
  if (row.change_type === "assign" || row.change_type === "reassign") {
    return {
      current: evaluatorLabelPart(row.current_assignee_display_name),
      planned: evaluatorLabelPart(row.planned_assignee_display_name),
    };
  }
  if (
    row.current_assignee_display_name !== row.planned_assignee_display_name &&
    (row.current_assignee_display_name || row.planned_assignee_display_name)
  ) {
    return {
      current: evaluatorLabelPart(row.current_assignee_display_name),
      planned: evaluatorLabelPart(row.planned_assignee_display_name),
    };
  }
  return null;
}

function renderEvaluatorPart(part: ReturnType<typeof evaluatorLabelPart>) {
  return (
    <span
      className={
        part.needsAssignment
          ? "assignment-preview-impact-needs-assignment"
          : undefined
      }
    >
      {part.label}
    </span>
  );
}

function impactRowStateClass(
  bucket: PublishPolicyBucket,
  confirmed: boolean,
  requiresConfirmation: boolean,
) {
  if (requiresConfirmation) {
    return confirmed ? "is-confirmed" : "is-unconfirmed";
  }
  if (bucket === "publish") {
    return "is-confirmed";
  }
  if (bucket === "blocked") {
    return "is-blocked";
  }
  return "is-queued";
}

function impactRowStatusLabel(
  bucket: PublishPolicyBucket,
  confirmed: boolean,
  requiresConfirmation: boolean,
  reason: string | null,
) {
  if (requiresConfirmation) {
    return confirmed ? "Confirmed" : "Unconfirmed";
  }
  if (bucket === "publish") {
    return "Confirmed";
  }
  return reason;
}

export function PlannerReviewPanel(props: {
  focusRequestKey: number;
  onConfirmPublish: (confirmedForceReleaseConfirmationKeys: string[]) => void;
  onDismiss: () => void;
  onOpenDraftIssues?: () => void;
  onOpen: () => void;
  open: boolean;
  onRetrySync?: () => void | Promise<void>;
  preview: AdminAssignmentPlan;
  publishPending: boolean;
  retrySyncPending?: boolean;
  selectedBlockLabel: string;
  syncError?: string | null;
}) {
  const { focusRequestKey, onOpen } = props;
  const publishPreview = props.preview.publish_preview;
  const draftIssueCount = publishPreview?.issues.length ?? 0;
  const selectedAcceptedVersion = props.preview.selected_accepted_version;
  const liveVersion = props.preview.live_version;
  const [
    confirmedForceReleaseConfirmationKeys,
    setConfirmedForceReleaseConfirmationKeys,
  ] = useState<string[]>([]);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const lastFocusRequestKeyRef = useRef(0);
  const contentId = useId();
  const syncRecoveryActive = Boolean(props.syncError);
  const publishSummary = summarizeAdminTaskWorkspacePublishPreview(publishPreview);
  const publishGate = resolveAdminTaskWorkspacePublishGate(publishPreview);
  const publishStatusLabel =
    publishGate.status === "blocked"
      ? `Blocked (${publishGate.blockerCount})`
      : publishGate.status === "requires_confirmation"
        ? `Needs confirmation (${publishSummary.confirmationRowCount})`
        : publishGate.status === "partially_publishable"
          ? `Partial apply (${publishSummary.queuedRowCount})`
          : publishSummary.warningCount
            ? `Warnings (${publishSummary.warningCount})`
            : "Ready to apply";
  const summaryChipClassName =
    publishGate.status === "blocked"
      ? "is-blocked"
      : publishGate.status === "requires_confirmation" ||
          publishGate.status === "partially_publishable" ||
          publishSummary.warningCount
        ? "is-warning"
        : "is-ready";

  useEffect(() => {
    if (!focusRequestKey || focusRequestKey === lastFocusRequestKeyRef.current) {
      return;
    }
    lastFocusRequestKeyRef.current = focusRequestKey;
    onOpen();
    panelRef.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [focusRequestKey, onOpen]);

  const forceReleaseRequiredConfirmationKeys = useMemo(
    () =>
      uniqueSortedStrings(
        publishPreview?.force_release_required_confirmation_keys ?? [],
      ),
    [publishPreview],
  );
  const forceReleaseRequiredConfirmationKeySet = useMemo(
    () => new Set(forceReleaseRequiredConfirmationKeys),
    [forceReleaseRequiredConfirmationKeys],
  );

  useEffect(() => {
    setConfirmedForceReleaseConfirmationKeys((current) => {
      const next = current.filter((confirmationKey) =>
        forceReleaseRequiredConfirmationKeys.includes(confirmationKey),
      );
      return sameStringSet(current, next) ? current : next;
    });
  }, [forceReleaseRequiredConfirmationKeys]);

  const rowPolicies = useMemo(
    () =>
      (publishPreview?.impact_rows ?? [])
        .map((row) => ({
          policy: resolveAdminTaskWorkspaceImpactRowPolicy(row),
          row,
        }))
        .filter(({ policy }) => policy.policy !== "unchanged"),
    [publishPreview?.impact_rows],
  );
  const groupedRows = useMemo(() => {
    const buckets: Record<PublishPolicyBucket, typeof rowPolicies> = {
      publish: [],
      confirm_force_release: [],
      queue: [],
      blocked: [],
    };
    rowPolicies.forEach((row) => {
      if (row.policy.policy === "unchanged") {
        return;
      }
      if (row.policy.policy === "publish") {
        buckets.publish.push(row);
      } else if (row.policy.policy === "confirm_force_release") {
        buckets.confirm_force_release.push(row);
      } else if (row.policy.policy === "queue") {
        buckets.queue.push(row);
      } else {
        buckets.blocked.push(row);
      }
    });
    return buckets;
  }, [rowPolicies]);
  const hardBlockers =
    publishPreview?.issues.filter((issue) => issue.severity === "blocker" && !issue.row_scoped) ??
    [];
  const publishDisabled =
    props.publishPending ||
    !selectedAcceptedVersion ||
    publishGate.status === "blocked";
  const primaryActionDisabled = syncRecoveryActive
    ? Boolean(props.retrySyncPending)
    : publishDisabled;

  if (!props.open) {
    return null;
  }

  return (
    <section
      ref={panelRef}
      id="planner-review-panel"
      data-testid="planner-review-panel"
      className="page-card page-card-fill bottom-tray planner-review-panel expanded"
    >
      <div className="bottom-tray-header planner-review-panel-header">
        <div className="planner-review-panel-header-title">
          <h3>Review &amp; Apply</h3>
        </div>
        <div className="bottom-tray-header-actions">
          {draftIssueCount > 0 ? (
            <button
              type="button"
              className={`status-chip status-chip-button admin-workspace-summary-chip ${summaryChipClassName}`}
              aria-label={publishStatusLabel}
              onClick={() => props.onOpenDraftIssues?.()}
            >
              {publishStatusLabel}
            </button>
          ) : (
            <span
              className={`status-chip admin-workspace-summary-chip ${summaryChipClassName}`}
            >
              {publishStatusLabel}
            </span>
          )}
          <button
            type="button"
            className="panel-close-icon-button planner-review-panel-close-button"
            aria-label="Dismiss Review & Apply"
            title="Dismiss Review & Apply"
            onClick={props.onDismiss}
          >
            <XCircleIcon />
          </button>
        </div>
      </div>
      <div
        id={contentId}
        className="bottom-tray-content planner-review-panel-content"
        aria-hidden={false}
      >
        <div className="planner-review-panel-body assignment-preview-modal-section field-stack">
          <div className="planner-review-panel-intro">
            Review live impact, confirm started-work rows, then apply the selected plan.
          </div>

          <div className="planner-review-panel-summary-grid">
            <div className="assignment-preview-context-item planner-review-panel-summary-item">
              <span className="assignment-preview-context-label">Block</span>
              <span className="assignment-preview-context-value">{props.selectedBlockLabel}</span>
            </div>
            <div className="assignment-preview-context-item planner-review-panel-summary-item">
              <span className="assignment-preview-context-label">Selected plan</span>
              <span className="assignment-preview-context-value">
                {selectedAcceptedVersion
                  ? `v${selectedAcceptedVersion.version_number}`
                  : "No saved plan selected"}
              </span>
            </div>
            <div className="assignment-preview-context-item planner-review-panel-summary-item">
              <span className="assignment-preview-context-label">Live plan</span>
              <span className="assignment-preview-context-value">
                {liveVersion ? `v${liveVersion.version_number}` : "Not published yet"}
              </span>
            </div>
            <div className="assignment-preview-context-item planner-review-panel-summary-item">
              <span className="assignment-preview-context-label">Updated</span>
              <span className="assignment-preview-context-value">
                {formatDateTimeLabel(props.preview.working_draft?.generated_at ?? null)}
              </span>
            </div>
            <div className="assignment-preview-impact-stat planner-review-panel-summary-item">
              <span className="assignment-preview-context-label">Publish gate</span>
              <strong>{publishSummary.gateStatus.replaceAll("_", " ")}</strong>
            </div>
            <div className="assignment-preview-impact-stat planner-review-panel-summary-item">
              <span className="assignment-preview-context-label">Publish now</span>
              <strong>{publishSummary.publishableRowCount}</strong>
            </div>
            <div className="assignment-preview-impact-stat planner-review-panel-summary-item">
              <span className="assignment-preview-context-label">Confirm</span>
              <strong>{publishSummary.confirmationRowCount}</strong>
            </div>
            <div className="assignment-preview-impact-stat planner-review-panel-summary-item">
              <span className="assignment-preview-context-label">Queued</span>
              <strong>{publishSummary.queuedRowCount}</strong>
            </div>
            <div className="assignment-preview-impact-stat planner-review-panel-summary-item">
              <span className="assignment-preview-context-label">Blocked</span>
              <strong>{publishSummary.blockedRowCount + publishSummary.globalBlockerCount}</strong>
            </div>
          </div>

          {(["publish", "confirm_force_release", "queue", "blocked"] as const).map((bucket) => {
            const rows = groupedRows[bucket];
            if (!rows.length) {
              return null;
            }
            const heading =
              bucket === "publish"
                ? "Will publish now"
                : bucket === "confirm_force_release"
                  ? "Needs started-work confirmation"
                  : bucket === "queue"
                    ? "Will remain queued"
                    : "Blocked rows";
            return (
              <div key={bucket} className="field-stack">
                <h4>{heading}</h4>
                <div className="assignment-preview-impact-list">
                  {rows.map(({ policy, row }) => {
                    const changeParts = evaluatorChangeParts(row);
                    const confirmationKey = forceReleaseConfirmationKeyForRow(row);
                    const requiresStartedWorkConfirmation =
                      bucket === "confirm_force_release";
                    const confirmable =
                      requiresStartedWorkConfirmation &&
                      Boolean(
                        confirmationKey &&
                          forceReleaseRequiredConfirmationKeySet.has(confirmationKey),
                      );
                    const confirmed = confirmationKey
                      ? confirmedForceReleaseConfirmationKeys.includes(confirmationKey)
                      : false;
                    const statusLabel = impactRowStatusLabel(
                      bucket,
                      confirmed,
                      requiresStartedWorkConfirmation,
                      policy.reason ?? policy.label,
                    );
                    const rowStateClass = impactRowStateClass(
                      bucket,
                      confirmed,
                      requiresStartedWorkConfirmation,
                    );
                    const rowClassName = `assignment-preview-impact-row ${rowStateClass}${
                      confirmable ? " is-toggleable" : ""
                    }`;
                    const toggleConfirmation = () => {
                      if (!confirmable || !confirmationKey) {
                        return;
                      }
                      setConfirmedForceReleaseConfirmationKeys((current) =>
                        current.includes(confirmationKey)
                          ? current.filter((currentKey) => currentKey !== confirmationKey)
                          : uniqueSortedStrings([...current, confirmationKey]),
                      );
                    };
                    const rowContent = (
                      <>
                        <span className="assignment-preview-impact-subject">
                          {`${row.case_id} · ${roleLabel(row.role)}`}
                        </span>
                        <span className="assignment-preview-impact-change">
                          {changeParts ? (
                            <strong>
                              {renderEvaluatorPart(changeParts.current)}
                              <span className="assignment-preview-impact-arrow">
                                {" -> "}
                              </span>
                              {renderEvaluatorPart(changeParts.planned)}
                            </strong>
                          ) : null}
                        </span>
                        {statusLabel ? (
                          <span className="assignment-preview-impact-status">
                            {statusLabel}
                          </span>
                        ) : null}
                      </>
                    );
                    if (confirmable) {
                      return (
                        <button
                          key={`${row.case_id}-${row.role}`}
                          type="button"
                          className={rowClassName}
                          aria-pressed={confirmed}
                          onClick={toggleConfirmation}
                          title={
                            confirmed
                              ? "Click to remove started-work confirmation"
                              : "Click to confirm started-work override"
                          }
                        >
                          {rowContent}
                        </button>
                      );
                    }
                    return (
                      <div
                        key={`${row.case_id}-${row.role}`}
                        className={rowClassName}
                      >
                        {rowContent}
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}

          {hardBlockers.length ? (
            <div className="field-stack">
              <h4>Global blockers</h4>
              <ul className="assignment-preview-warning-list">
                {hardBlockers.map((issue) => (
                  <li key={issue.code}>{issue.detail}</li>
                ))}
              </ul>
            </div>
          ) : null}

          {props.syncError ? (
            <div className="field-error" role="alert">
              {props.syncError}
            </div>
          ) : null}
        </div>
        <div className="planner-review-panel-footer">
          <div className="table-actions">
            <button
              type="button"
              className="primary-button"
              disabled={primaryActionDisabled}
              onClick={() => {
                if (syncRecoveryActive) {
                  void props.onRetrySync?.();
                  return;
                }
                props.onConfirmPublish(confirmedForceReleaseConfirmationKeys);
              }}
            >
              {syncRecoveryActive
                ? props.retrySyncPending
                  ? "Retrying..."
                  : "Retry Sync"
                : props.publishPending
                  ? "Applying Plan..."
                  : "Apply Plan"}
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}
