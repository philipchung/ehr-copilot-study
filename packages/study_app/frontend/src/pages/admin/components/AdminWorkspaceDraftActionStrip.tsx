import {
  resolveAdminTaskWorkspacePublishGate,
  resolveAdminTaskWorkspacePublishStatusViewModel,
  type AdminAssignmentPlan,
} from "../../../api/admin";
import type { AdminCasesSearch } from "../workspace";
import { ActionButton } from "../../../components/common/PageScaffold";
import { formatDateTimeLabel } from "../../../pageUtils";

export function AdminWorkspaceDraftActionStrip(props: {
  onOpenDraftIssues: () => void;
  onRecomputePreview: () => void | Promise<void>;
  onSelectAssignmentPlan: (
    selection:
      | { acceptedVersionId: string; planSelection: "accepted_version" }
      | { acceptedVersionId?: undefined; planSelection: "latest_saved" | "working_draft" },
  ) => void;
  onOpenPlannerReview: () => void;
  preview: AdminAssignmentPlan;
  previewActionsEnabled?: boolean;
  publishPending: boolean;
  recomputePending: boolean;
  search: AdminCasesSearch;
}) {
  const acceptedVersions = props.preview.accepted_versions;
  const selectedAcceptedVersion = props.preview.selected_accepted_version;
  const liveVersion = props.preview.live_version;
  const publishPreview = props.preview.publish_preview;
  const publishStatus = resolveAdminTaskWorkspacePublishStatusViewModel(publishPreview);
  const publishGate = resolveAdminTaskWorkspacePublishGate(publishPreview);
  const publishStatusClassName = `is-${publishStatus.tone}`;
  const previewActionsEnabled = props.previewActionsEnabled ?? true;
  const liveVersionLabel = liveVersion ? `Live Plan v${liveVersion.version_number}` : null;
  const selectedPlanSource =
    props.search.plan_selection ??
    (props.search.accepted_version_id ? "accepted_version" : "working_draft");
  const acceptedVersionSelectValue =
    selectedPlanSource === "accepted_version" && props.search.accepted_version_id
      ? props.search.accepted_version_id
      : selectedPlanSource === "latest_saved"
        ? "__latest_saved__"
        : "__working_draft__";
  const handlePlanSelectionChange = (value: string) => {
    if (value === "__working_draft__") {
      props.onSelectAssignmentPlan({ planSelection: "working_draft" });
      return;
    }
    if (value === "__latest_saved__") {
      props.onSelectAssignmentPlan({ planSelection: "latest_saved" });
      return;
    }
    props.onSelectAssignmentPlan({
      acceptedVersionId: value,
      planSelection: "accepted_version",
    });
  };
  const openPublishStatusDetails = () => {
    if (!previewActionsEnabled) {
      return;
    }
    if (publishStatus.clickTarget === "draft_issues") {
      props.onOpenDraftIssues();
      return;
    }
    props.onOpenPlannerReview();
  };

  return (
    <div className="admin-workspace-draft-strip">
      <div
        className="admin-workspace-command-actions-row"
        data-testid="draft-command-actions-row"
      >
        <ActionButton
          label="Recompute"
          ariaLabel="Recompute Assignment Plan"
          size="dense"
          variant="outline"
          disabled={!props.search.block_id || props.recomputePending}
          onClick={props.onRecomputePreview}
        />
        <div className="admin-workspace-version-control">
          <select
            aria-label="Saved assignment plan"
            value={acceptedVersionSelectValue}
            onChange={(event) => handlePlanSelectionChange(event.target.value)}
          >
            <option value="__working_draft__">Current working draft</option>
            <option value="__latest_saved__" disabled={!acceptedVersions.length}>
              {acceptedVersions.length ? "Latest saved plan" : "No saved plans"}
            </option>
            {acceptedVersions.map((version) => (
              <option key={version.id} value={version.id}>
                {`v${version.version_number} · Saved ${formatDateTimeLabel(version.accepted_at)}${version.is_live ? " · Live" : ""}`}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div
        className="admin-workspace-command-summary-row"
        data-testid="draft-command-summary-row"
      >
        <ActionButton
          label="Review & Apply"
          ariaLabel="Review and Apply"
          size="dense"
          variant="primary"
          disabled={
            !props.search.block_id ||
            !selectedAcceptedVersion?.id ||
            !previewActionsEnabled ||
            props.publishPending ||
            publishGate.status === "blocked"
          }
          onClick={props.onOpenPlannerReview}
        />
        <div className="admin-workspace-command-summary-chips">
          {liveVersionLabel ? (
            <span className="status-chip admin-workspace-summary-chip">{liveVersionLabel}</span>
          ) : null}
          {publishStatus.clickTarget && previewActionsEnabled ? (
            <button
              type="button"
              className={`status-chip status-chip-button admin-workspace-summary-chip ${publishStatusClassName}`}
              data-testid="draft-publish-status-chip"
              onClick={openPublishStatusDetails}
            >
              {publishStatus.label}
            </button>
          ) : (
            <span
              className={`status-chip admin-workspace-summary-chip ${publishStatusClassName}`}
              data-testid="draft-publish-status-chip"
            >
              {publishStatus.label}
            </span>
          )}
        </div>
      </div>
    </div>
  );
}
