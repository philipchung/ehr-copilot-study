import { useEffect, useMemo, useRef, useState } from "react";

import type { HeaderBadge } from "../../../../components/common/PageScaffold";
import {
  buildLocalSyncAttentionState,
  isLocalSyncAttentionBlocker,
  shouldShowLocalSyncAttentionModal,
  type LocalSyncAttentionState,
  type WorkflowActionAvailability,
  type WorkflowActionBlocker,
  workflowActionBlockerDialogKey,
} from "./workflowActionAvailability";
import {
  createWorkflowSyncDiagnosticId,
  emitWorkflowSyncDiagnosticEvent,
  workflowSyncAttentionDiagnosticSummary,
  type WorkflowSyncAttentionReason,
  type WorkflowSyncAttentionSource,
} from "./workflowSyncDiagnostics";

export type LocalSyncAttentionOpenReason = WorkflowSyncAttentionReason;

export type LocalSyncAttentionOpenRequest = {
  blocker?: WorkflowActionBlocker | null;
  reason: LocalSyncAttentionOpenReason;
};

export type LocalSyncAttentionProps = {
  diagnosticId: string;
  onDismiss: () => void;
  state: LocalSyncAttentionState;
};

function isTimerOnlyAttention(state: LocalSyncAttentionState) {
  return state.issues.length > 0 && state.issues.every((issue) => issue.kind === "timer");
}

function pendingSubmissionMessage(
  state: LocalSyncAttentionState,
  terminalTarget: "plan" | "questionnaire",
) {
  if (isTimerOnlyAttention(state)) {
    return "Background timer sync is pending. Same-workflow timer activity can be included with submission; recover timer sync only if the issue cannot be safely bundled with this workflow action.";
  }
  return terminalTarget === "plan"
    ? "Your latest work must finish syncing before the plan can be submitted."
    : "Your latest work must finish syncing before the questionnaire can be submitted.";
}

function contextualLocalSyncAttentionState(
  state: LocalSyncAttentionState,
  reason: LocalSyncAttentionOpenReason,
): LocalSyncAttentionState {
  if (reason === "plan_submission_blocked") {
    if (state.tone === "pending") {
      return {
        ...state,
        title: "Submission paused",
        message: pendingSubmissionMessage(state, "plan"),
      };
    }
    return {
      ...state,
      title: "Resolve Local Sync Before Submitting Plan",
      message:
        "Your plan cannot be submitted until locally saved work is recovered or cleared. Review the sync issue below, then retry submission.",
    };
  }
  if (reason === "questionnaire_submission_blocked") {
    if (state.tone === "pending") {
      return {
        ...state,
        title: "Submission paused",
        message: pendingSubmissionMessage(state, "questionnaire"),
      };
    }
    return {
      ...state,
      title: "Resolve Local Sync Before Submitting Questionnaire",
      message:
        "Your questionnaire cannot be submitted until locally saved work is recovered or cleared. Review the sync issue below, then retry submission.",
    };
  }
  return state;
}

function localSyncBlockerIdentity(blocker: WorkflowActionBlocker) {
  return workflowActionBlockerDialogKey(blocker) ?? `${blocker.code}:${blocker.title}`;
}

function shouldEmitLocalSyncAttentionDiagnostic(state: LocalSyncAttentionState) {
  return state.tone !== "pending";
}

export function useLocalSyncAttentionController(options: {
  explicitLocalSyncBlocker: WorkflowActionBlocker | null;
  onClearExplicitLocalSyncBlocker: () => void;
  resetKey: string;
  syncBadge: HeaderBadge;
  workflowActionAvailability: WorkflowActionAvailability;
}) {
  const [dismissedLocalSyncAttentionKey, setDismissedLocalSyncAttentionKey] =
    useState<string | null>(null);
  const [localSyncAttentionReviewRequested, setLocalSyncAttentionReviewRequested] =
    useState(false);
  const [localSyncAttentionOpenRequest, setLocalSyncAttentionOpenRequest] =
    useState<LocalSyncAttentionOpenRequest | null>(null);
  const openedDiagnosticInstanceKeyRef = useRef<string | null>(null);

  useEffect(() => {
    options.onClearExplicitLocalSyncBlocker();
    setDismissedLocalSyncAttentionKey(null);
    setLocalSyncAttentionReviewRequested(false);
    setLocalSyncAttentionOpenRequest(null);
  }, [options.onClearExplicitLocalSyncBlocker, options.resetKey]);

  const localSyncAttention = useMemo(
    () =>
      buildLocalSyncAttentionState(
        options.workflowActionAvailability,
        [
          options.explicitLocalSyncBlocker,
          localSyncAttentionOpenRequest?.blocker,
        ].filter((blocker): blocker is WorkflowActionBlocker => Boolean(blocker)),
      ),
    [
      localSyncAttentionOpenRequest?.blocker,
      options.explicitLocalSyncBlocker,
      options.workflowActionAvailability,
    ],
  );

  useEffect(() => {
    if (!localSyncAttention) {
      options.onClearExplicitLocalSyncBlocker();
      setDismissedLocalSyncAttentionKey(null);
      setLocalSyncAttentionReviewRequested(false);
      setLocalSyncAttentionOpenRequest(null);
    }
  }, [localSyncAttention, options.onClearExplicitLocalSyncBlocker]);

  useEffect(() => {
    if (!options.explicitLocalSyncBlocker) {
      return;
    }
    const explicitIdentity = localSyncBlockerIdentity(options.explicitLocalSyncBlocker);
    const supportedIdentities = new Set(
      options.workflowActionAvailability.blockers
        .filter(isLocalSyncAttentionBlocker)
        .map(localSyncBlockerIdentity),
    );
    if (!supportedIdentities.has(explicitIdentity)) {
      options.onClearExplicitLocalSyncBlocker();
    }
  }, [
    options.explicitLocalSyncBlocker,
    options.onClearExplicitLocalSyncBlocker,
    options.workflowActionAvailability,
  ]);

  const requestedExplicitLocalSyncBlocker =
    localSyncAttentionOpenRequest?.blocker ?? null;
  const explicitLocalSyncBlocker =
    options.explicitLocalSyncBlocker ?? requestedExplicitLocalSyncBlocker;
  const visibleLocalSyncAttentionReason: LocalSyncAttentionOpenReason =
    localSyncAttentionOpenRequest?.reason ??
    (options.explicitLocalSyncBlocker ? "submission_blocked" : "manual_badge_review");
  const shouldOpenLocalSyncAttention = shouldShowLocalSyncAttentionModal({
    attention: localSyncAttention,
    dismissedKey: dismissedLocalSyncAttentionKey,
    explicitBlocker: explicitLocalSyncBlocker,
    reviewRequested:
      localSyncAttentionReviewRequested || localSyncAttentionOpenRequest !== null,
  });
  const visibleLocalSyncAttention =
    shouldOpenLocalSyncAttention && localSyncAttention
      ? contextualLocalSyncAttentionState(
          localSyncAttention,
          visibleLocalSyncAttentionReason,
        )
      : null;
  const visibleLocalSyncAttentionSource: WorkflowSyncAttentionSource =
    explicitLocalSyncBlocker ? "explicit_blocker" : "passive_review";
  const visibleLocalSyncAttentionDiagnosticInstanceKey =
    visibleLocalSyncAttention
      ? JSON.stringify({
          attentionKey: visibleLocalSyncAttention.key,
          reason: visibleLocalSyncAttentionReason,
          source: visibleLocalSyncAttentionSource,
        })
      : null;
  const visibleLocalSyncAttentionDiagnosticId = useMemo(
    () =>
      visibleLocalSyncAttentionDiagnosticInstanceKey
        ? createWorkflowSyncDiagnosticId()
        : null,
    [visibleLocalSyncAttentionDiagnosticInstanceKey],
  );

  useEffect(() => {
    if (
      !visibleLocalSyncAttention ||
      !visibleLocalSyncAttentionDiagnosticId ||
      !visibleLocalSyncAttentionDiagnosticInstanceKey
    ) {
      openedDiagnosticInstanceKeyRef.current = null;
      return;
    }
    if (!shouldEmitLocalSyncAttentionDiagnostic(visibleLocalSyncAttention)) {
      return;
    }
    if (
      openedDiagnosticInstanceKeyRef.current ===
      visibleLocalSyncAttentionDiagnosticInstanceKey
    ) {
      return;
    }
    openedDiagnosticInstanceKeyRef.current =
      visibleLocalSyncAttentionDiagnosticInstanceKey;
    const summary = workflowSyncAttentionDiagnosticSummary(
      visibleLocalSyncAttention,
      visibleLocalSyncAttentionDiagnosticId,
    );
    emitWorkflowSyncDiagnosticEvent({
      event: "local_sync_attention_opened",
      reason: visibleLocalSyncAttentionReason,
      source: visibleLocalSyncAttentionSource,
      ...summary,
    });
  }, [
    visibleLocalSyncAttention,
    visibleLocalSyncAttentionDiagnosticId,
    visibleLocalSyncAttentionDiagnosticInstanceKey,
    visibleLocalSyncAttentionReason,
    visibleLocalSyncAttentionSource,
  ]);

  const syncBadgeForHeader = localSyncAttention
    ? {
        ...options.syncBadge,
        title: "Click to review local sync recovery options.",
        onClick: () => {
          setLocalSyncAttentionOpenRequest({ reason: "manual_badge_review" });
          setLocalSyncAttentionReviewRequested(true);
          setDismissedLocalSyncAttentionKey(null);
        },
      }
    : options.syncBadge;

  const openLocalSyncAttention = (request: LocalSyncAttentionOpenRequest) => {
    setLocalSyncAttentionOpenRequest(request);
    setLocalSyncAttentionReviewRequested(true);
    setDismissedLocalSyncAttentionKey(null);
  };

  const localSyncAttentionProps: LocalSyncAttentionProps | null =
    visibleLocalSyncAttention && visibleLocalSyncAttentionDiagnosticId
      ? {
          diagnosticId: visibleLocalSyncAttentionDiagnosticId,
          state: visibleLocalSyncAttention,
          onDismiss: () => {
            if (shouldEmitLocalSyncAttentionDiagnostic(visibleLocalSyncAttention)) {
              emitWorkflowSyncDiagnosticEvent({
                diagnosticId: visibleLocalSyncAttentionDiagnosticId,
                event: "local_sync_attention_dismissed",
                reason: visibleLocalSyncAttentionReason,
                source: visibleLocalSyncAttentionSource,
              });
            }
            options.onClearExplicitLocalSyncBlocker();
            setDismissedLocalSyncAttentionKey(visibleLocalSyncAttention.key);
            setLocalSyncAttentionReviewRequested(false);
            setLocalSyncAttentionOpenRequest(null);
          },
        }
      : null;

  return {
    localSyncAttention,
    localSyncAttentionProps,
    openLocalSyncAttention,
    syncBadgeForHeader,
  };
}
