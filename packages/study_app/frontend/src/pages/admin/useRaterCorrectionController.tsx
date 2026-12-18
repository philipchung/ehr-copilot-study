import { useCallback, useState } from "react";

import { useMutation, useQueryClient } from "@tanstack/react-query";

import {
  cancelRaterCorrection,
  requestRaterCorrection,
} from "../../api/admin";
import { invalidateTaskGraph } from "../../api/queryInvalidation";
import { queryKeys } from "../../api/queryKeys";
import { Modal } from "../../components/common/Modal";
import { FieldLabel } from "../../components/common/PageScaffold";
import {
  formatActionErrorToast,
  useToast,
} from "../../components/common/ToastProvider";
import type { RaterCorrectionTarget } from "./raterCorrectionActions";

export function useRaterCorrectionController() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [target, setTarget] = useState<RaterCorrectionTarget>(null);
  const [reason, setReason] = useState("");
  const mutation = useMutation({
    mutationFn: async (args: {
      target: NonNullable<RaterCorrectionTarget>;
      reason: string;
    }) => {
      if (args.target.action === "open") {
        return requestRaterCorrection(args.target.taskId, args.reason);
      }
      return cancelRaterCorrection(args.target.taskId, args.reason);
    },
    onSuccess: async (_data, args) => {
      await invalidateTaskGraph(queryClient, {
        taskId: args.target.taskId,
        caseId: args.target.caseId,
        clearTaskContext: true,
      });
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: queryKeys.adminWorkspace.caseDetailRoot(),
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.adminWorkspace.taskDetailRoot(),
        }),
      ]);
      setTarget(null);
      setReason("");
      toast.success(
        args.target.action === "open"
          ? "Rater correction requested."
          : "Rater correction canceled.",
      );
    },
    onError: (error, args) => {
      toast.error(
        formatActionErrorToast(
          args.target.action === "open"
            ? "request rater correction"
            : "cancel rater correction",
          error,
          args.target.action === "open"
            ? "Failed to request rater correction."
            : "Failed to cancel rater correction.",
        ),
      );
    },
  });

  const trimmedReason = reason.trim();
  const dialogTitle =
    target?.action === "open"
      ? "Request Rater Correction"
      : "Cancel Rater Correction";
  const confirmLabel =
    target?.action === "open" ? "Request Correction" : "Cancel Correction";
  const close = useCallback(() => {
    setTarget(null);
    setReason("");
    mutation.reset();
  }, [mutation]);
  const open = useCallback(
    (nextTarget: NonNullable<RaterCorrectionTarget>) => {
      setTarget(nextTarget);
      setReason("");
      mutation.reset();
    },
    [mutation],
  );
  const confirm = () => {
    if (!target || !trimmedReason) {
      return;
    }
    mutation.mutate({
      target,
      reason: trimmedReason,
    });
  };

  return {
    dialog: target ? (
      <Modal
        title={dialogTitle}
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
              <dt>Role</dt>
              <dd>Anes-{target.role}</dd>
            </div>
            {target.assigneeDisplayName ? (
              <div className="compact-info-row">
                <dt>Rater</dt>
                <dd>{target.assigneeDisplayName}</dd>
              </div>
            ) : null}
          </dl>
          <label className="field-stack">
            <FieldLabel
              label="Reason"
              help="Stored in the correction audit trail."
            />
            <textarea
              rows={4}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              placeholder="Correction reason"
            />
          </label>
          {mutation.isError ? (
            <div className="field-error" role="alert">
              {(mutation.error as Error).message}
            </div>
          ) : null}
          <div className="modal-actions">
            <button type="button" className="ghost-button" onClick={close}>
              Close
            </button>
            <button
              type="button"
              className={target.action === "open" ? "success-button" : "danger-button"}
              disabled={!trimmedReason || mutation.isPending}
              onClick={confirm}
            >
              {mutation.isPending ? "Saving..." : confirmLabel}
            </button>
          </div>
        </div>
      </Modal>
    ) : null,
    isPending: mutation.isPending,
    open,
    target,
  };
}
