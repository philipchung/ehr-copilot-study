import { useCallback, useMemo, useState } from "react";

import { useMutation, useQueryClient } from "@tanstack/react-query";

import {
  previewAnesAStepReopen,
  reopenAnesAStep,
  type AnesAStepReopenPreviewResponse,
  type AnesAStepReopenTarget,
} from "../../api/admin";
import { applyAdminWorkspaceRefreshHint } from "../../api/queryInvalidation";
import { Modal } from "../../components/common/Modal";
import { FieldLabel } from "../../components/common/PageScaffold";
import {
  formatActionErrorToast,
  useToast,
} from "../../components/common/ToastProvider";
import type { AnesAStepReopenActionTarget } from "./anesAStepReopenActions";

type StepTarget = NonNullable<AnesAStepReopenActionTarget>;

function formatStepLabel(step: string | null | undefined) {
  if (!step) {
    return "Unknown";
  }
  return step
    .split("_")
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function formatMilestoneLabel(milestone: string) {
  return formatStepLabel(milestone.replace(/_completed$/, ""));
}

function selectedTargetOption(
  preview: AnesAStepReopenPreviewResponse | undefined,
  selectedTargetStep: string,
): AnesAStepReopenTarget | null {
  if (!preview?.targets.length) {
    return null;
  }
  return (
    preview.targets.find(
      (target) => String(target.target_step) === selectedTargetStep,
    ) ?? preview.targets[0]
  );
}

export function useAnesAStepReopenController() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [target, setTarget] = useState<StepTarget | null>(null);
  const [reason, setReason] = useState("");
  const [selectedTargetStep, setSelectedTargetStep] = useState("");

  const previewMutation = useMutation({
    mutationFn: async (nextTarget: StepTarget) =>
      previewAnesAStepReopen(nextTarget.taskId, {
        expected_task_work_artifact_id:
          nextTarget.expectedTaskWorkArtifactId ?? undefined,
      }),
    onSuccess: (preview) => {
      setSelectedTargetStep(String(preview.targets[0]?.target_step ?? ""));
    },
    onError: (error) => {
      toast.error(
        formatActionErrorToast(
          "load Anes-A step reopen preview",
          error,
          "Failed to load Anes-A step reopen preview.",
        ),
      );
    },
  });

  const reopenMutation = useMutation({
    mutationFn: async (args: {
      preview: AnesAStepReopenPreviewResponse;
      reason: string;
      target: StepTarget;
      targetOption: AnesAStepReopenTarget;
    }) =>
      reopenAnesAStep(args.target.taskId, {
        target_step: args.targetOption.target_step,
        reason: args.reason,
        expected_task_work_artifact_id:
          args.preview.task_work_artifact_id ?? undefined,
        expected_draft_version:
          typeof args.preview.latest_draft_version === "number"
            ? args.preview.latest_draft_version
            : undefined,
      }),
    onSuccess: async (response) => {
      await applyAdminWorkspaceRefreshHint(queryClient, {
        refreshHint: response.refresh_hint,
        includeDashboard: true,
      });
      setTarget(null);
      setReason("");
      setSelectedTargetStep("");
      previewMutation.reset();
      toast.success("Anes-A step reopened.");
    },
    onError: (error) => {
      toast.error(
        formatActionErrorToast(
          "reopen Anes-A step",
          error,
          "Failed to reopen Anes-A step.",
        ),
      );
    },
  });

  const close = useCallback(() => {
    setTarget(null);
    setReason("");
    setSelectedTargetStep("");
    previewMutation.reset();
    reopenMutation.reset();
  }, [previewMutation, reopenMutation]);

  const open = useCallback(
    (nextTarget: StepTarget) => {
      setTarget(nextTarget);
      setReason("");
      setSelectedTargetStep("");
      previewMutation.reset();
      reopenMutation.reset();
      previewMutation.mutate(nextTarget);
    },
    [previewMutation, reopenMutation],
  );

  const trimmedReason = reason.trim();
  const preview = previewMutation.data;
  const selectedOption = useMemo(
    () => selectedTargetOption(preview, selectedTargetStep),
    [preview, selectedTargetStep],
  );
  const canConfirm = Boolean(
    target &&
      preview?.eligible &&
      selectedOption &&
      trimmedReason &&
      !previewMutation.isPending &&
      !reopenMutation.isPending,
  );

  const confirm = () => {
    if (!target || !preview || !selectedOption || !trimmedReason) {
      return;
    }
    reopenMutation.mutate({
      preview,
      reason: trimmedReason,
      target,
      targetOption: selectedOption,
    });
  };

  return {
    dialog: target ? (
      <Modal
        title="Reopen Anes-A Step"
        onClose={close}
        panelClassName="modal-panel-compact"
      >
        <div className="field-stack">
          <dl className="compact-info-grid">
            <div className="compact-info-row">
              <dt>Case</dt>
              <dd>{target.caseDisplayName}</dd>
            </div>
            <div className="compact-info-row">
              <dt>Task</dt>
              <dd>{target.taskId}</dd>
            </div>
            <div className="compact-info-row">
              <dt>Current Step</dt>
              <dd>
                {preview?.current_step_label ??
                  formatStepLabel(preview?.current_step ?? target.currentStep)}
              </dd>
            </div>
            {target.assigneeDisplayName ? (
              <div className="compact-info-row">
                <dt>Rater</dt>
                <dd>{target.assigneeDisplayName}</dd>
              </div>
            ) : null}
          </dl>

          {previewMutation.isPending ? (
            <div className="panel-context-label">Loading current task state...</div>
          ) : null}
          {previewMutation.isError ? (
            <div className="field-error" role="alert">
              {(previewMutation.error as Error).message}
            </div>
          ) : null}

          {preview && !preview.eligible ? (
            <div className="field-error" role="alert">
              {preview.blocking_reasons.length
                ? preview.blocking_reasons.join(" ")
                : "This task is not eligible for step reopen."}
            </div>
          ) : null}

          {preview?.eligible ? (
            <>
              <label className="field-stack">
                <FieldLabel
                  label="Rollback Target"
                  help="Only currently eligible rollback targets are shown."
                />
                <select
                  aria-label="Rollback Target"
                  value={selectedTargetStep}
                  onChange={(event) => setSelectedTargetStep(event.target.value)}
                >
                  {preview.targets.map((option) => (
                    <option
                      key={String(option.target_step)}
                      value={String(option.target_step)}
                    >
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>

              {selectedOption ? (
                <div className="panel-context-label">
                  Clears completion markers:{" "}
                  {selectedOption.cleared_milestones.length
                    ? selectedOption.cleared_milestones
                        .map(formatMilestoneLabel)
                        .join(", ")
                    : "None"}
                </div>
              ) : null}

              {preview.preserved_content_summary.length ? (
                <div className="field-stack">
                  {preview.preserved_content_summary.map((item) => (
                    <div key={item} className="panel-context-label">
                      {item}
                    </div>
                  ))}
                </div>
              ) : null}

              <label className="field-stack">
                <FieldLabel
                  label="Reason"
                  help="Stored in the task audit trail."
                />
                <textarea
                  aria-label="Reason"
                  rows={4}
                  value={reason}
                  onChange={(event) => setReason(event.target.value)}
                  placeholder="Rollback reason"
                />
              </label>
            </>
          ) : null}

          {reopenMutation.isError ? (
            <div className="field-error" role="alert">
              {(reopenMutation.error as Error).message}
            </div>
          ) : null}

          <div className="modal-actions">
            <button type="button" className="ghost-button" onClick={close}>
              Close
            </button>
            <button
              type="button"
              className="danger-button"
              disabled={!canConfirm}
              onClick={confirm}
            >
              {reopenMutation.isPending ? "Saving..." : "Reopen Step"}
            </button>
          </div>
        </div>
      </Modal>
    ) : null,
    isPending: previewMutation.isPending || reopenMutation.isPending,
    open,
    target,
  };
}
