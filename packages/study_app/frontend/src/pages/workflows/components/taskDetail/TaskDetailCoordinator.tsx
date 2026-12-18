import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useNavigate, useParams, useSearch } from "@tanstack/react-router";

import { TaskContextResponse } from "../../../../api/workflows";
import type { WorkflowCommandType } from "../../../../api/requestTypes";
import { createCorrection } from "../../../../api/admin";
import { ValidationFeedback } from "../../../../components/common/PageScaffold";
import { StudyAppTabScopeProvider } from "../../../../components/focus/StudyAppTabScope";
import {
  formatActionErrorToast,
  useToast,
} from "../../../../components/common/ToastProvider";
import { HelpDrawer } from "../../../../components/help/HelpDrawer";
import { WorkflowActionProgressPanel } from "../../../../components/workflows/WorkflowActionProgressPanel";
import { useAppViewModeNavigation } from "../../../../appViewModeContext";
import { useConnectivity } from "../../../../connectivityContext";
import { stableJsonStringify } from "../../../../stableJson";
import { ensureClientIdentity } from "../../../../stores/clientIdentity";
import {
  scanTerminalWorkflowCommandJournalForTask,
  type TerminalWorkflowCommandJournalRecord,
} from "../../../../stores/terminalWorkflowCommandJournal";
import { useTaskTimer } from "../../../../hooks/useTaskTimer";
import { artifactTimingEvidence } from "../../../../timingEvidence";
import { TASK_TIMER_MOUNT_POLICIES } from "../../../../hooks/taskTimerPolicy";
import { taskPageMetadata } from "../../../../pageMetadata";
import {
  buildCompactCaseLabel,
  humanizeCaseStatus,
} from "../../../../pageUtils";
import { buildWorkflowViewSearch } from "../../../../workflowRouting";
import {
  TaskWorkflowView,
  normalizeWorkflowView,
} from "../../../../workflowViews";
import { AdminReviewDetailsDrawer } from "../AdminReviewDetailsDrawer";
import { AnestheticPlanDrawer } from "../AnestheticPlanDrawer";
import { CaseInfoSummaryCard } from "../CaseInfoSummaryCard";
import { TimerPanel } from "../TimerPanel";
import { useTaskDetailScreenState } from "../useTaskScreenState";
import { usePlanDrawerLayoutPreferences } from "../workflowPersistence";
import {
  efficiencyValidationFeedback,
  utilityValidationFeedback,
} from "../workflowValidation";
import {
  ChatEhrLookback,
  DraftState,
  emptyValidationFeedback,
  normalizeChatEhrLookback,
  normalizeEfficiencyQuestionnaire,
  normalizeSections,
  normalizeUtilityQuestionnaire,
  sectionIsResolved,
  snapshotPlanValue,
  SectionEntry,
} from "../workflowTypes";
import { WorkflowStatusPanel } from "../WorkflowStatusPanel";
import { useWorkflowAdminReviewState } from "../shared/useWorkflowAdminReviewState";
import { useWorkflowCompactRailPanels } from "../shared/useWorkflowCompactRailPanels";
import { useWorkflowSyncState } from "../shared/useWorkflowSyncState";
import { useWorkflowValidationState } from "../shared/useWorkflowValidationState";
import { useWorkflowViewNavigation } from "../shared/useWorkflowViewNavigation";
import { useWorkflowEditAuthority } from "../shared/useWorkflowEditAuthority";
import { useWorkflowActionProgress } from "../shared/useWorkflowActionProgress";
import { useWorkflowTerminalAction } from "../shared/useWorkflowTerminalAction";
import { emitWorkflowSyncDiagnosticEvent } from "../shared/workflowSyncDiagnostics";
import {
  workflowSubsetHeaderBadge,
  workflowTaskStatusHeaderBadge,
} from "../shared/workflowHeaderBadges";
import { useTaskDetailUiState } from "../shared/workflowUiState";
import { useSidebarShell } from "../../../../sidebarShellContext";
import {
  sectionForTaskRole,
  type HelpSurfaceId,
} from "../../../../tutorialGuidance";
import { TaskDetailModals } from "./TaskDetailModals";
import { TaskDetailPanels } from "./TaskDetailPanels";
import {
  normalizeReviewerSourcePanels,
  RETROSPECTIVE_CHAT_ONLY_REVIEW_NOTE,
  RETROSPECTIVE_MANUAL_AND_CHAT_REVIEW_NOTE,
  TaskSourceMaterialPanels,
} from "./TaskSourceMaterialPanels";
import {
  useReviewerDecisionFlow,
  type AssignmentConcernDecision,
  type ReviewerEligibilityDecision,
  type ReviewerTerminalCommandFailureRetryContext,
} from "./useReviewerDecisionFlow";
import { useTaskDetailRefresh } from "./useTaskDetailRefresh";
import {
  classifyTerminalWorkflowCommandRecovery,
  engageWorkflowTimer,
  queueWorkflowDraft,
  recoverCompletedTerminalWorkflowCommandsForTask,
  runTerminalWorkflowCommand,
  selectedTerminalWorkflowCommandRecoveryDescriptor,
  submitWorkflowQuestionnaire,
} from "../shared/workflowCoordinatorShared";
import { WorkflowCoordinatorShell } from "../shared/WorkflowCoordinatorShell";
import { requireCurrentWorkArtifact } from "../shared/currentWorkArtifact";
import {
  WorkflowDataFocusTabEntryPoint,
  WorkflowDataFocusProvider,
} from "../shared/workflowDataFocus";
import {
  buildWorkflowActionAvailability,
  EDIT_OWNERSHIP_PAUSED_RAIL_MESSAGE,
  editSessionLockedBlocker,
  firstWorkflowActionBlocker,
  isLocalSyncAttentionBlocker,
  isWorkflowAvailabilityDialogBlocker,
  shouldShowEditOwnershipPausedRail,
  shouldShowExplicitWorkflowActionBlockerDialog,
  shouldShowWorkflowActionBlockerDialog,
  stalePlanLockConfirmationBlocker,
  terminalWorkflowCommandJournalBlocker,
  type WorkflowActionAvailability,
  type WorkflowActionBlocker,
  workflowActionBlockerDialogKey,
  workflowActionBlockerFromError,
  workflowEditBlockerCopy,
} from "../shared/workflowActionAvailability";
import { useLocalSyncAttentionController } from "../shared/useLocalSyncAttentionController";
import type { TerminalWorkflowCommandMode } from "../shared/terminalWorkflowPreflightPolicy";

const TASK_PLAN_LOCK_CONFIRMATION_MESSAGE =
  "Submitting your Anesthetic Plan is final and you will no longer be able to edit the Anesthetic Plan.";

const TASK_PLAN_LOCK_DRAFT_SYNC_RETRY_MESSAGE =
  "Study App needs to sync your local draft before submission. Study App has not confirmed local workflow changes on the server. If the server is unavailable or responding slowly, wait a moment and retry.";

type ReviewerDeclineDecision =
  | "declined_prior_care"
  | "declined_insufficient_expertise";

type TaskPlanLockConfirmationSnapshot = {
  allowTerminalCommandRecovery?: boolean;
  artifactId: string;
  draftVersion: number;
  finalVersion: number;
  planText: string;
  taskId: string;
  taskStep: string;
  terminalCommandId?: string;
};

type TerminalRetryOptions = {
  allowTerminalCommandRecovery?: boolean;
  commandMode?: TerminalWorkflowCommandMode;
  terminalCommandId?: string;
  terminalCommandType?: WorkflowCommandType;
};

type TaskDetailRetryHandler = (options?: TerminalRetryOptions) => void | Promise<void>;
type TaskDetailRetryHandlers = {
  efficiencyQuestionnaire: TaskDetailRetryHandler;
  reviewer: (retryContext: ReviewerTerminalCommandFailureRetryContext) => Promise<void>;
  taskPlan: TaskDetailRetryHandler;
  utilityQuestionnaire: TaskDetailRetryHandler;
};

function reviewerRetryContextFromRecord(
  record: TerminalWorkflowCommandJournalRecord,
  retry: () => Promise<void>,
): ReviewerTerminalCommandFailureRetryContext | null {
  if (record.commandType.endsWith("_ASSIGNMENT_CONCERN_RESPONSE")) {
    const decision = record.decision;
    if (decision !== "confirm_concern" && decision !== "reaffirm_eligible") {
      return null;
    }
    return {
      decision: decision as AssignmentConcernDecision,
      intent: "assignment_concern_response",
      reason: record.reason ?? undefined,
      retry,
      terminalCommandId: record.commandId,
      terminalCommandType: record.commandType,
    };
  }
  if (record.commandType.endsWith("_REVIEWER_ELIGIBILITY_DECISION")) {
    const decision = record.decision;
    if (
      decision !== "attested_eligible" &&
      decision !== "declined_prior_care" &&
      decision !== "declined_insufficient_expertise"
    ) {
      return null;
    }
    return {
      decision: decision as ReviewerEligibilityDecision,
      intent: "reviewer_eligibility_decision",
      reason: record.reason ?? undefined,
      retry,
      terminalCommandId: record.commandId,
      terminalCommandType: record.commandType,
    };
  }
  return null;
}

function terminalCommandRecordCanRetry(record: TerminalWorkflowCommandJournalRecord) {
  return (
    record.commandType === "TASK_PLAN_COMPLETE" ||
    record.commandType === "TASK_SUBMIT" ||
    Boolean(reviewerRetryContextFromRecord(record, async () => undefined))
  );
}

export function TaskDetailCoordinator(props: { context: TaskContextResponse }) {
  const navigate = useNavigate();
  const { taskId } = useParams({ from: "/tasks/$taskId" });
  const search = useSearch({ from: "/tasks/$taskId" });
  const connectivity = useConnectivity();
  const isOnline = connectivity.browserOnline;
  const appViewModeNavigation = useAppViewModeNavigation();
  const toast = useToast();
  const notifyLocalSyncRecovered = useCallback(() => {
    emitWorkflowSyncDiagnosticEvent({ event: "local_sync_recovered" });
  }, []);
  const { mode, setCompactRailPanels } = useSidebarShell();
  const currentWorkArtifact = requireCurrentWorkArtifact(props.context);
  const currentStep = currentWorkArtifact.task_step;
  const workflowSteps = props.context.workflow.steps;
  const activeView = (normalizeWorkflowView(search.view, workflowSteps) ??
    "plan") as TaskWorkflowView;
  const page = taskPageMetadata({
    context: props.context,
    persona: search.persona,
    origin: search.origin,
    readOnly: !props.context.workflow.can_edit,
    returnHref: search.return_href,
  });
  const isReadOnly = !props.context.workflow.can_edit;
  const isAdminView = props.context.workflow.is_admin_view;
  const reviewerEligibilityStatus =
    props.context.workflow.reviewer_eligibility_status;
  const assignmentConcernBlocksEditing =
    !isAdminView && Boolean(props.context.assignment_concern);
  const assignmentConcernReviewerResponseRequired =
    !isAdminView &&
    props.context.assignment_concern?.status === "pending_reviewer_response";
  const reviewerAttestationRequired =
    !isAdminView &&
    props.context.workflow.reviewer_attestation_required &&
    !assignmentConcernBlocksEditing &&
    reviewerEligibilityStatus === "pending";
  const reviewerSkipLeaseRequired =
    !isAdminView &&
    reviewerEligibilityStatus === "attested_eligible" &&
    !assignmentConcernBlocksEditing;
  const reviewerActionLeaseRequired =
    !isAdminView &&
    (reviewerAttestationRequired ||
      assignmentConcernReviewerResponseRequired ||
      reviewerSkipLeaseRequired);
  const serverWorkflowStep = workflowSteps.find((step) => step.is_current)
    ?.key as TaskWorkflowView | undefined;
  const activeStepDescriptor = workflowSteps.find(
    (step) => step.key === activeView,
  );
  const serverCanEditActiveStep = Boolean(activeStepDescriptor?.can_edit);
  const editAuthority = useWorkflowEditAuthority({
    fallbackAuthenticatedUserId:
      props.context.task.assignee_user_id ??
      currentWorkArtifact.owner_user_id ??
      null,
    isAdminView,
    leaseRequired: reviewerActionLeaseRequired,
    serverCanEdit: serverCanEditActiveStep || reviewerActionLeaseRequired,
    taskId: props.context.task.id,
    taskWorkArtifactId: currentWorkArtifact.id ?? null,
    workflowCanEdit: props.context.workflow.can_edit,
  });
  const screen = useTaskDetailScreenState(props.context, editAuthority);
  const editSessionLocked =
    props.context.workflow.can_edit &&
    !isAdminView &&
    serverCanEditActiveStep &&
    !editAuthority.canEdit;
  const showEditOwnershipPausedRail =
    editSessionLocked &&
    shouldShowEditOwnershipPausedRail(editAuthority.editBlockReason);
  const showInlineEditSessionLock = editSessionLocked && !showEditOwnershipPausedRail;
  const editBlockNotice = workflowEditBlockerCopy(
    editAuthority.editBlockReason,
    editAuthority.serverLeaseError,
  );
  const canEditActiveStep = editAuthority.canEdit && serverCanEditActiveStep;
  const reviewerActionLeaseBlocker =
    reviewerActionLeaseRequired && !editAuthority.leaseIdentity
      ? editSessionLockedBlocker(
          editAuthority.editBlockReason,
          editAuthority.serverLeaseError,
          {
            canTakeOver: editAuthority.canTakeOver,
            takeOver: editAuthority.takeOver,
          },
        )
      : null;
  const uiState = useTaskDetailUiState(taskId);
  const questionnaireView = (
    props.context.workflow.questionnaire_kind === "efficiency"
      ? "efficiency_questionnaire"
      : "utility_questionnaire"
  ) as TaskWorkflowView;
  const [planText, setPlanText] = useState(screen.draft?.planText ?? "");
  const [utilityQuestionnaire, setUtilityQuestionnaire] = useState(
    screen.display.utilityQuestionnaire,
  );
  const [efficiencyQuestionnaire, setEfficiencyQuestionnaire] = useState(
    screen.display.efficiencyQuestionnaire,
  );
  const [eligibilityReviewModalOpen, setEligibilityReviewModalOpen] =
    useState(false);
  const { clearValidation, setValidation, validation } =
    useWorkflowValidationState([
      props.context.task.id,
      screen.draft?.draftVersion,
      screen.draft?.planText,
      screen.display.efficiencyQuestionnaire,
      screen.display.utilityQuestionnaire,
    ]);
  const [chatRawModalOpen, setChatRawModalOpen] = useState(false);
  const [workflowNotice, setWorkflowNotice] = useState<string | null>(null);
  const [workflowActionBlocker, setWorkflowActionBlocker] =
    useState<WorkflowActionBlocker | null>(null);
  const [localSyncActionBlocker, setLocalSyncActionBlocker] =
    useState<WorkflowActionBlocker | null>(null);
  const retryHandlersRef = useRef<Partial<TaskDetailRetryHandlers>>({});
  const showWorkflowActionBlocker = useCallback(
    (blocker: WorkflowActionBlocker) => {
      if (isLocalSyncAttentionBlocker(blocker)) {
        setLocalSyncActionBlocker(blocker);
        return;
      }
      if (shouldShowExplicitWorkflowActionBlockerDialog(blocker)) {
        setWorkflowActionBlocker(blocker);
      }
    },
    [],
  );
  const [planLockConfirmationOpen, setPlanLockConfirmationOpen] =
    useState(false);
  const [planLockConfirmationSnapshot, setPlanLockConfirmationSnapshot] =
    useState<TaskPlanLockConfirmationSnapshot | null>(null);
  const [planLockConfirmationPending, setPlanLockConfirmationPending] =
    useState(false);
  const terminalAction = useWorkflowTerminalAction({
    onBlocked: showWorkflowActionBlocker,
  });
  const workflowActionProgress = useWorkflowActionProgress({
    title: "Submission checks",
  });
  const {
    begin: beginWorkflowActionProgress,
    complete: completeWorkflowActionProgress,
    fail: failWorkflowActionProgress,
    progress: workflowActionProgressState,
    reset: resetWorkflowActionProgress,
    update: updateWorkflowActionProgress,
  } = workflowActionProgress;
  const refresh = useTaskDetailRefresh(taskId, props.context.case.case_id);
  const requestedTaskView = search.view;
  const [skipDialogOpen, setSkipDialogOpen] = useState(false);
  const [skipDecision, setSkipDecision] = useState<ReviewerDeclineDecision>(
    "declined_prior_care",
  );
  const [skipReason, setSkipReason] = useState("");
  const [assignmentConcernReleaseReason, setAssignmentConcernReleaseReason] =
    useState("");
  const [reviewerEligibilityPending, setReviewerEligibilityPending] =
    useState(false);
  const [reviewerEligibilityError, setReviewerEligibilityError] = useState<
    string | null
  >(null);
  const rawNavigateToTaskView = useCallback(
    async (view?: TaskWorkflowView, replace = false) => {
      await navigate({
        to: "/tasks/$taskId",
        params: { taskId },
        search: buildWorkflowViewSearch(search, view),
        replace,
      });
    },
    [navigate, search.origin, search.persona, search.return_href, taskId],
  );
  const { goToView: navigateToTaskView } =
    useWorkflowViewNavigation<TaskWorkflowView>({
      activeView,
      requestedView: requestedTaskView as TaskWorkflowView | undefined,
      serverWorkflowStep,
      workflowSteps,
      navigateToView: rawNavigateToTaskView,
    });
  const stopTimerTrackingForRecoveryRef = useRef<(() => void) | null>(null);
  const retryTerminalCommandRecord = useCallback(
    async (record: TerminalWorkflowCommandJournalRecord) => {
      setWorkflowActionBlocker(null);
      if (record.commandType === "TASK_PLAN_COMPLETE") {
        await retryHandlersRef.current.taskPlan?.({
          allowTerminalCommandRecovery: true,
          terminalCommandId: record.commandId,
          terminalCommandType: record.commandType,
        });
        return;
      }
      if (record.commandType !== "TASK_SUBMIT") {
        const reviewerRetryContext = reviewerRetryContextFromRecord(
          record,
          () => retryTerminalCommandRecord(record),
        );
        if (reviewerRetryContext) {
          await retryHandlersRef.current.reviewer?.(reviewerRetryContext);
        }
        return;
      }
      if (props.context.workflow.questionnaire_kind === "efficiency") {
        await retryHandlersRef.current.efficiencyQuestionnaire?.({
          allowTerminalCommandRecovery: true,
          terminalCommandId: record.commandId,
          terminalCommandType: record.commandType,
        });
        return;
      }
      await retryHandlersRef.current.utilityQuestionnaire?.({
        allowTerminalCommandRecovery: true,
        terminalCommandId: record.commandId,
        terminalCommandType: record.commandType,
      });
    },
    [props.context.workflow.questionnaire_kind],
  );
  function classifyTaskTerminalCommandRecovery(
    record: TerminalWorkflowCommandJournalRecord,
  ) {
    if (record.commandType === "TASK_PLAN_COMPLETE") {
      return classifyTerminalWorkflowCommandRecovery({
        commandType: record.commandType,
        expectedFinalVersion: currentWorkArtifact.final_version,
        expectedTaskWorkArtifactId: currentWorkArtifact.id ?? null,
        formJson: screen.raw.formJson,
        planText,
        record,
      });
    }
    if (record.commandType === "TASK_SUBMIT") {
      return classifyTerminalWorkflowCommandRecovery({
        commandType: record.commandType,
        expectedFinalVersion: currentWorkArtifact.final_version,
        expectedTaskWorkArtifactId: currentWorkArtifact.id ?? null,
        formJson: screen.raw.formJson,
        planText,
        questionnaireJson:
          props.context.workflow.questionnaire_kind === "efficiency"
            ? (efficiencyQuestionnaire as unknown as Record<string, unknown>)
            : (utilityQuestionnaire as unknown as Record<string, unknown>),
        record,
      });
    }
    return terminalCommandRecordCanRetry(record)
      ? "retry_saved_command"
      : "legacy_unrecoverable";
  }
  const terminalCommandRecoveryInFlightRef = useRef(false);
  const terminalCommandMountRecoveryKeyRef = useRef<string | null>(null);
  const refreshWorkflowStatus = useCallback(async () => {
    const clientIdentity = ensureClientIdentity();
    window.dispatchEvent(new Event("workflow-sync-status-refresh"));
    const recoveredCommands = await recoverCompletedTerminalWorkflowCommandsForTask({
      clearLocalDraft: screen.draftSync.clearLocalDraft,
      stopTracking: () => stopTimerTrackingForRecoveryRef.current?.(),
      taskId,
      taskWorkArtifactId: currentWorkArtifact.id,
    });
    const commandJournalScan = await scanTerminalWorkflowCommandJournalForTask({
      authenticatedUserId: clientIdentity.authenticatedUserId ?? null,
      taskId,
      taskWorkArtifactId: currentWorkArtifact.id,
    });
    const recoveryDescriptor = selectedTerminalWorkflowCommandRecoveryDescriptor({
      canRetry: terminalCommandRecordCanRetry,
      classify: classifyTaskTerminalCommandRecovery,
      retry: retryTerminalCommandRecord,
      scan: commandJournalScan,
    });
    const commandJournalBlocker = terminalWorkflowCommandJournalBlocker(
      commandJournalScan,
      {
        descriptor: recoveryDescriptor,
        refreshStatus: async () => {
          await refreshWorkflowStatus();
        },
        recoveryKind: recoveryDescriptor?.recoveryKind,
        retry: recoveryDescriptor?.retry,
      },
    );
    if (commandJournalBlocker) {
      setWorkflowActionBlocker(commandJournalBlocker);
      return;
    }
    if (recoveredCommands.length > 0 || commandJournalScan.status === "idle") {
      setWorkflowActionBlocker(null);
      setLocalSyncActionBlocker(null);
    }
    if (recoveredCommands.some((command) => command.effects.returnsToDashboard)) {
      await refresh.invalidateTaskSummary();
      await navigate({ to: "/" });
      return;
    }
    await refresh.refetchTaskContext();
  }, [
    currentWorkArtifact.id,
    navigate,
    refresh,
    retryTerminalCommandRecord,
    screen.draftSync.clearLocalDraft,
    classifyTaskTerminalCommandRecovery,
    taskId,
  ]);
  const reconcileTerminalCommandJournalOnReturn = useCallback(async () => {
    if (terminalCommandRecoveryInFlightRef.current) {
      return;
    }
    const clientIdentity = ensureClientIdentity();
    const commandJournalScan = await scanTerminalWorkflowCommandJournalForTask({
      authenticatedUserId: clientIdentity.authenticatedUserId ?? null,
      taskId,
      taskWorkArtifactId: currentWorkArtifact.id,
    });
    if (commandJournalScan.status === "idle" || commandJournalScan.status === "scan_failed") {
      return;
    }
    terminalCommandRecoveryInFlightRef.current = true;
    try {
      await refreshWorkflowStatus();
    } catch (error) {
      console.error("Terminal workflow command recovery failed.", error);
    } finally {
      terminalCommandRecoveryInFlightRef.current = false;
    }
  }, [currentWorkArtifact.id, refreshWorkflowStatus, taskId]);

  useEffect(() => {
    const recoverOnReturn = () => {
      if (document.visibilityState === "hidden") {
        return;
      }
      void reconcileTerminalCommandJournalOnReturn();
    };
    const recoveryKey = `${taskId}:${currentWorkArtifact.id}`;
    if (terminalCommandMountRecoveryKeyRef.current !== recoveryKey) {
      terminalCommandMountRecoveryKeyRef.current = recoveryKey;
      void reconcileTerminalCommandJournalOnReturn();
    }
    window.addEventListener("focus", recoverOnReturn);
    window.addEventListener("pageshow", recoverOnReturn);
    document.addEventListener("visibilitychange", recoverOnReturn);
    return () => {
      window.removeEventListener("focus", recoverOnReturn);
      window.removeEventListener("pageshow", recoverOnReturn);
      document.removeEventListener("visibilitychange", recoverOnReturn);
    };
  }, [currentWorkArtifact.id, reconcileTerminalCommandJournalOnReturn, taskId]);

  useEffect(() => {
    setPlanText(screen.draft?.planText ?? "");
    setUtilityQuestionnaire(screen.display.utilityQuestionnaire);
    setEfficiencyQuestionnaire(screen.display.efficiencyQuestionnaire);
  }, [
    screen.draft?.draftVersion,
    screen.draft?.planText,
    screen.display.efficiencyQuestionnaire,
    screen.display.utilityQuestionnaire,
  ]);

  useEffect(() => {
    setEligibilityReviewModalOpen(false);
    setPlanLockConfirmationOpen(false);
    setPlanLockConfirmationSnapshot(null);
    setPlanLockConfirmationPending(false);
    terminalAction.reset();
    setSkipDialogOpen(false);
    setReviewerEligibilityPending(false);
    setReviewerEligibilityError(null);
    setWorkflowNotice(null);
    setWorkflowActionBlocker(null);
    setLocalSyncActionBlocker(null);
    resetWorkflowActionProgress();
  }, [props.context.task.id, terminalAction.reset, resetWorkflowActionProgress]);

  useEffect(() => {
    setPlanLockConfirmationOpen(false);
    setPlanLockConfirmationSnapshot(null);
    setPlanLockConfirmationPending(false);
    resetWorkflowActionProgress();
  }, [props.context.task.id, activeView, currentStep, resetWorkflowActionProgress]);

  const queueCurrentDraft = async (overrides?: Partial<DraftState>) => {
    if (!editAuthority.canEdit) {
      return;
    }
    await queueWorkflowDraft({
      draft: screen.draft,
      draftSync: screen.draftSync,
      taskVersionState: {
        draftVersion: currentWorkArtifact.draft_version,
        finalVersion: currentWorkArtifact.final_version,
      },
      planText,
      formJson: screen.raw.formJson,
      questionnaireJson:
        props.context.workflow.questionnaire_kind === "efficiency"
          ? (efficiencyQuestionnaire as unknown as Record<string, unknown>)
          : (utilityQuestionnaire as unknown as Record<string, unknown>),
      overrides,
    });
  };

  const engage = async () => {
    await engageWorkflowTimer(timer);
  };
  const syncScope = useMemo(
    () => ({
      taskId: props.context.task.id,
      taskWorkArtifactId: currentWorkArtifact.id ?? null,
    }),
    [currentWorkArtifact.id, props.context.task.id],
  );

  const {
    activeDraftSyncStale,
    pendingWork,
    pendingWorkScanComplete,
    retrySync,
    syncBadge,
    terminalCommandJournal,
    unsavedChangesGuard,
  } = useWorkflowSyncState({
    canEdit: props.context.workflow.can_edit,
    isAdminView,
    isOnline,
    draftSync: screen.draftSync,
    leaseIdentity: editAuthority.leaseIdentity,
    syncScope,
    connectivityQuality: connectivity,
    onLocalSyncRecovered: notifyLocalSyncRecovered,
  });
  const terminalActionPending =
    planLockConfirmationPending ||
    terminalAction.pending ||
    reviewerEligibilityPending;
  const terminalCommandRecoveryDescriptor = useMemo(
    () =>
      selectedTerminalWorkflowCommandRecoveryDescriptor({
        canRetry: terminalCommandRecordCanRetry,
        classify: classifyTaskTerminalCommandRecovery,
        retry: retryTerminalCommandRecord,
        scan: terminalCommandJournal,
      }),
    [
      classifyTaskTerminalCommandRecovery,
      retryTerminalCommandRecord,
      terminalCommandJournal,
    ],
  );
  const workflowAvailabilityCommandMode: TerminalWorkflowCommandMode =
    activeView === "plan" ? "step_complete" : "final_submit";
  const buildWorkflowActionAvailabilityForMode = useCallback(
    (commandMode: TerminalWorkflowCommandMode) =>
      buildWorkflowActionAvailability({
        commandMode,
        isOnline,
        connectivityQuality: connectivity,
        draftSync: screen.draftSync,
        pendingWork,
        pendingWorkScanComplete,
        terminalCommandJournal,
        syncScope,
        editSessionLocked,
        editBlockReason: editAuthority.editBlockReason,
        editBlockDetail: editAuthority.serverLeaseError,
        editSessionCanTakeOver: editAuthority.canTakeOver,
        editSessionTakeOver: editAuthority.takeOver,
        terminalActionPending,
        staleActiveDraftSync: activeDraftSyncStale,
        syncResolutionActions: {
          discardActiveDraft: async () => {
            await screen.draftSync.clearLocalDraft();
            await refreshWorkflowStatus();
          },
          refresh: async () => {
            await refreshWorkflowStatus();
          },
          retry: retrySync,
          retryTerminalCommand: terminalCommandRecoveryDescriptor?.retry,
          terminalCommandRecoveryDescriptor,
          terminalCommandRecoveryKind:
            terminalCommandRecoveryDescriptor?.recoveryKind,
        },
      }),
    [
      activeDraftSyncStale,
      connectivity,
      isOnline,
      screen.draftSync,
      screen.draftSync.conflict,
      screen.draftSync.hasPendingSync,
      screen.draftSync.isSyncing,
      retrySync,
      terminalCommandRecoveryDescriptor,
      syncScope,
      pendingWork,
      pendingWorkScanComplete,
      editSessionLocked,
      editAuthority.canTakeOver,
      editAuthority.editBlockReason,
      editAuthority.serverLeaseError,
      editAuthority.takeOver,
      terminalActionPending,
      terminalCommandJournal,
      refresh,
      refreshWorkflowStatus,
    ],
  );
  const workflowActionAvailability = useMemo(
    () => buildWorkflowActionAvailabilityForMode(workflowAvailabilityCommandMode),
    [buildWorkflowActionAvailabilityForMode, workflowAvailabilityCommandMode],
  );
  const reviewerActionAvailability = useMemo<WorkflowActionAvailability>(() => {
    if (!reviewerActionLeaseBlocker) {
      return workflowActionAvailability;
    }
    const blockers = [...workflowActionAvailability.blockers, reviewerActionLeaseBlocker];
    const availability: WorkflowActionAvailability = {
      available: false,
      blockers,
      primaryBlocker: null,
    };
    return {
      ...availability,
      primaryBlocker:
        firstWorkflowActionBlocker(availability) ?? blockers[0] ?? null,
    };
  }, [reviewerActionLeaseBlocker, workflowActionAvailability]);
  const reviewerActionBlocker = firstWorkflowActionBlocker(
    reviewerActionAvailability,
  );
  const reviewerActionDisabled = !reviewerActionAvailability.available;
  const reviewerActionBlockerIsLeaseBlocker = Boolean(
    reviewerActionLeaseBlocker && reviewerActionBlocker?.code === "edit_session_locked",
  );
  const reviewerActionBlockerMessage =
    reviewerActionBlockerIsLeaseBlocker
      ? "This tab does not currently own editing for this task. Take over editing when available, or wait for Study App to verify edit ownership."
      : shouldShowExplicitWorkflowActionBlockerDialog(reviewerActionBlocker)
        ? reviewerActionBlocker.message
        : null;
  const workflowAvailabilityDialogBlocker =
    shouldShowWorkflowActionBlockerDialog(
      workflowActionAvailability.primaryBlocker,
    )
      ? workflowActionAvailability.primaryBlocker
      : null;
  const workflowAvailabilityDialogBlockerKey = workflowActionBlockerDialogKey(
    workflowAvailabilityDialogBlocker,
  );
  useEffect(() => {
    if (
      workflowActionBlocker &&
      isWorkflowAvailabilityDialogBlocker(workflowActionBlocker) &&
      workflowActionBlockerDialogKey(workflowActionBlocker) !==
        workflowAvailabilityDialogBlockerKey
    ) {
      setWorkflowActionBlocker(null);
    }
  }, [workflowActionBlocker, workflowAvailabilityDialogBlockerKey]);
  const dismissWorkflowActionBlocker = useCallback(() => {
    setWorkflowActionBlocker(null);
  }, []);
  const clearLocalSyncActionBlocker = useCallback(() => {
    setLocalSyncActionBlocker(null);
  }, []);
  const {
    localSyncAttentionProps,
    openLocalSyncAttention,
    syncBadgeForHeader,
  } =
    useLocalSyncAttentionController({
      explicitLocalSyncBlocker: localSyncActionBlocker,
      onClearExplicitLocalSyncBlocker: clearLocalSyncActionBlocker,
      resetKey: props.context.task.id,
      syncBadge,
      workflowActionAvailability,
    });
  const openSubmissionSyncRecovery = useCallback(
    (
      reason:
        | "plan_submission_blocked"
        | "questionnaire_submission_blocked"
        | "submission_blocked",
      blocker: WorkflowActionBlocker,
    ) => {
      if (isLocalSyncAttentionBlocker(blocker)) {
        openLocalSyncAttention({ reason, blocker });
        return true;
      }
      return false;
    },
    [openLocalSyncAttention],
  );
  const guardWorkflowProgression = useCallback((options?: TerminalRetryOptions) => {
    const commandMode = options?.commandMode ?? workflowAvailabilityCommandMode;
    const actionAvailability =
      commandMode === workflowAvailabilityCommandMode
        ? workflowActionAvailability
        : buildWorkflowActionAvailabilityForMode(commandMode);
    const allowSameCommandNotFoundRecovery =
      Boolean(
        options?.allowTerminalCommandRecovery &&
          options.terminalCommandType &&
          options.terminalCommandId,
      ) &&
      actionAvailability.blockers.some(
        (blocker) => blocker.code === "terminal_command_recovery_not_found",
      ) &&
      terminalCommandRecoveryDescriptor?.record.status === "not_found" &&
      terminalCommandRecoveryDescriptor.record.commandType ===
        options?.terminalCommandType &&
      terminalCommandRecoveryDescriptor.record.commandId === options?.terminalCommandId;
    const blocker = firstWorkflowActionBlocker(actionAvailability, {
      allowTerminalCommandRecovery: allowSameCommandNotFoundRecovery,
    });
    if (!blocker) {
      return true;
    }
    showWorkflowActionBlocker(blocker);
    return false;
  }, [
    buildWorkflowActionAvailabilityForMode,
    showWorkflowActionBlocker,
    terminalCommandRecoveryDescriptor,
    workflowAvailabilityCommandMode,
    workflowActionAvailability,
  ]);
  const caseArtifactManualSections = normalizeSections(
    props.context.case_artifact.manual_chart_review,
  );
  const caseArtifactChatSections = normalizeSections(
    props.context.case_artifact.chat_ehr_chart_review_structured,
  );
  const latestUtilityQuestionnaire = normalizeUtilityQuestionnaire(
    props.context.latest_final?.questionnaire_json ?? utilityQuestionnaire,
  );
  const latestEfficiencyQuestionnaire = normalizeEfficiencyQuestionnaire(
    props.context.latest_final?.questionnaire_json ?? efficiencyQuestionnaire,
  );
  const displayedUtilityQuestionnaire =
    currentStep === "utility_questionnaire" && !props.context.latest_final
      ? utilityQuestionnaire
      : latestUtilityQuestionnaire;
  const displayedEfficiencyQuestionnaire =
    currentStep === "efficiency_questionnaire" && !props.context.latest_final
      ? efficiencyQuestionnaire
      : latestEfficiencyQuestionnaire;
  const showUtilityReview =
    props.context.workflow.questionnaire_kind === "utility" &&
    (currentStep === "utility_questionnaire" ||
      currentStep === "submitted" ||
      Boolean(props.context.latest_final) ||
      latestUtilityQuestionnaire.sections.some(
        (section) =>
          Boolean(section.rating) || Boolean(section.rationale.value.trim()),
      ) ||
      latestUtilityQuestionnaire.near_miss !== null ||
      Boolean(latestUtilityQuestionnaire.clinical_impact));
  const showEfficiencyReview =
    props.context.workflow.questionnaire_kind === "efficiency" &&
    (currentStep === "efficiency_questionnaire" ||
      currentStep === "submitted" ||
      Boolean(props.context.latest_final) ||
      latestEfficiencyQuestionnaire.additional_manual_chart_review !== null ||
      Boolean(latestEfficiencyQuestionnaire.reason.value.trim()));
  const referenceSourcePanels = normalizeReviewerSourcePanels(
    props.context.workflow.source_panels,
  );
  const submittedSourcePanels =
    props.context.workflow.questionnaire_kind === "efficiency"
      ? referenceSourcePanels
      : [];
  const isEfficiencyWorkflow =
    props.context.workflow.questionnaire_kind === "efficiency";
  const taskPlanHelpText = isEfficiencyWorkflow
    ? `Use the ChatEHR Chart Review to formulate your Anesthetic Plan. If you need additional information, you are permitted to perform additional chart review. ${RETROSPECTIVE_CHAT_ONLY_REVIEW_NOTE}`
    : `Use the ChatEHR Chart Review in combination with the original Manual Chart Review to update your Anesthetic Plan. ${RETROSPECTIVE_MANUAL_AND_CHAT_REVIEW_NOTE}`;
  const latestPlanText = props.context.latest_final?.plan_text ?? planText;
  const caseInfo = props.context.case;
  const showSkipCaseButton = reviewerSkipLeaseRequired;
  const showEligibilityReviewModal =
    !isAdminView &&
    !assignmentConcernBlocksEditing &&
    !skipDialogOpen &&
    (reviewerAttestationRequired || eligibilityReviewModalOpen);
  const displayedPlanEntryDrawerExpanded =
    activeView === "plan" ? uiState.planEntryDrawerExpanded : false;
  const displayedPlanReferenceDrawerExpanded =
    activeView === "utility_questionnaire" ||
    activeView === "efficiency_questionnaire"
      ? uiState.planReferenceDrawerExpanded
      : false;
  const adminReview = useWorkflowAdminReviewState({
    isAdminDetailsDrawerOpen: uiState.adminDetailsDrawerOpen,
    setAdminDetailsDrawerOpen: uiState.setAdminDetailsDrawerOpen,
    initialCorrectionPlan:
      props.context.latest_final?.plan_text ?? screen.draft?.planText ?? "",
    resetKey: props.context.task.id,
  });
  const planDrawerLayout = usePlanDrawerLayoutPreferences("task-workflow");
  const timerAuthority = editAuthority.buildTimerAuthority({
    interactionEnabled:
      !assignmentConcernBlocksEditing &&
      !reviewerAttestationRequired &&
      !skipDialogOpen &&
      !reviewerEligibilityPending,
  });
  const timer = useTaskTimer(
    props.context.task.id,
    currentWorkArtifact.raw_elapsed_seconds ?? 0,
    currentWorkArtifact.system_active_seconds ?? 0,
    {
      interactionEnabled: timerAuthority.interactionEnabled,
      elapsedTimerAnchorAt: currentWorkArtifact.elapsed_timer_anchor_at,
      leaseIdentity: timerAuthority.leaseIdentity,
      mountPolicy: TASK_TIMER_MOUNT_POLICIES.START_OR_RESUME,
      openedAt: currentWorkArtifact.opened_at,
      questionnaireStartedAt: currentWorkArtifact.questionnaire_started_at,
      startedAt: currentWorkArtifact.started_at,
      taskWorkArtifactId: currentWorkArtifact.id,
      timingEvidence: artifactTimingEvidence(currentWorkArtifact),
      timerState: currentWorkArtifact.timer_state,
      trackingEnabled: timerAuthority.trackingEnabled,
      wallClockEnabled: timerAuthority.wallClockEnabled,
    },
  );
  useEffect(() => {
    stopTimerTrackingForRecoveryRef.current = () => timer.stopTracking();
    return () => {
      stopTimerTrackingForRecoveryRef.current = null;
    };
  }, [timer]);
  const getCurrentTimerSnapshot = () => ({
    timer_snapshot: {
      raw_elapsed_seconds: timer.rawElapsedSeconds,
      system_active_seconds: timer.systemActiveSeconds,
    },
  });
  const handleReviewerTerminalCommandFailure = useCallback(
    (
      error: unknown,
      fallbackMessage: string,
      _reason: unknown,
      retryContext?: ReviewerTerminalCommandFailureRetryContext,
    ) => {
      const blocker = workflowActionBlockerFromError(
        error,
        fallbackMessage,
        {
          connectivity,
          refreshStatus: refreshWorkflowStatus,
          retry: retryContext
            ? async () => {
                setWorkflowActionBlocker(null);
                await retryHandlersRef.current.reviewer?.(retryContext);
              }
            : undefined,
        },
      );
      if (!openSubmissionSyncRecovery("submission_blocked", blocker)) {
        showWorkflowActionBlocker(blocker);
      }
    },
    [
      connectivity,
      openSubmissionSyncRecovery,
      refreshWorkflowStatus,
      showWorkflowActionBlocker,
    ],
  );
  const reviewerFlow = useReviewerDecisionFlow({
    caseId: props.context.case.case_id,
    clearUiState: uiState.clearEntityState,
    draftSync: screen.draftSync,
    expectedFinalVersion: currentWorkArtifact.final_version,
    getTimerSnapshot: getCurrentTimerSnapshot,
    guardWorkflowProgression,
    leaseIdentity: editAuthority.leaseIdentity,
    navigateHome: () => navigate({ to: "/", replace: true }),
    onTerminalCommandFailure: handleReviewerTerminalCommandFailure,
    resumeTrackingAfterTerminalSubmitFailure: () =>
      timer.resumeTrackingAfterTerminalSubmitFailure(),
    setReviewerEligibilityError,
    setReviewerEligibilityPending,
    stopTracking: () => timer.stopTracking(),
    suspendTrackingForTerminalSubmit: (options) =>
      timer.suspendTrackingForTerminalSubmit(options),
    taskId,
    taskRole: props.context.task.role as "B" | "C" | "D",
    workflowActionProgress: {
      begin: beginWorkflowActionProgress,
      complete: completeWorkflowActionProgress,
      fail: failWorkflowActionProgress,
      update: updateWorkflowActionProgress,
    },
  });
  const { respondToAssignmentConcern, submitReviewerEligibilityDecision } =
    reviewerFlow;
  retryHandlersRef.current.reviewer = async (retryContext) => {
    if (retryContext.intent === "assignment_concern_response") {
      await respondToAssignmentConcern(retryContext.decision, retryContext.reason, {
        allowTerminalCommandRecovery: true,
        terminalCommandId: retryContext.terminalCommandId,
        terminalCommandType: retryContext.terminalCommandType,
      });
      return;
    }
    await submitReviewerEligibilityDecision(retryContext.decision, retryContext.reason, {
      allowTerminalCommandRecovery: true,
      terminalCommandId: retryContext.terminalCommandId,
      terminalCommandType: retryContext.terminalCommandType,
    });
  };
  const compactRailCaseInfoPanel = useMemo(
    () => <CaseInfoSummaryCard variant="dense" caseInfo={caseInfo} />,
    [caseInfo],
  );
  const compactRailCaseInfoPanelKey = useMemo(
    () => stableJsonStringify(caseInfo),
    [caseInfo],
  );
  const compactRailTimerPanel = useMemo(
    () => (
      <TimerPanel
        title="Timer"
        timer={timer}
        offline={!isOnline}
        interactive={
          timerAuthority.interactionEnabled && !terminalActionPending
        }
      />
    ),
    [
      isOnline,
      timer,
      timer.isRunning,
      timer.rawElapsedSeconds,
      timer.systemActiveSeconds,
      terminalActionPending,
      timerAuthority.interactionEnabled,
    ],
  );
  const compactRailTimerPanelKey = [
    isOnline ? "online" : "offline",
    timerAuthority.interactionEnabled && !terminalActionPending
      ? "interactive"
      : "locked",
    timer.isRunning ? "running" : "stopped",
    timer.rawElapsedSeconds,
    timer.systemActiveSeconds,
  ].join(":");
  useWorkflowCompactRailPanels({
    caseInfoPanel: compactRailCaseInfoPanel,
    caseInfoPanelKey: compactRailCaseInfoPanelKey,
    mode,
    setCompactRailPanels,
    timerPanel: compactRailTimerPanel,
    timerPanelKey: compactRailTimerPanelKey,
  });
  const workflowDataFocusScope = useMemo(
    () => ({
      surface: "task-detail",
      entityId: taskId,
      view: activeView,
    }),
    [activeView, taskId],
  );
  const requestTaskPlanLock = async (options?: TerminalRetryOptions) => {
    if (!canEditActiveStep) {
      if (options?.allowTerminalCommandRecovery) {
        setWorkflowActionBlocker({
          code: "workflow_action_failed",
          title: "Workflow action no longer available",
          message: "Refresh workflow status before trying this workflow action again.",
        });
      }
      return;
    }
    if (
      !guardWorkflowProgression({
        ...options,
        commandMode: "step_complete",
        terminalCommandType: "TASK_PLAN_COMPLETE",
      })
    ) {
      return;
    }
    if (!planText.trim()) {
      uiState.setPlanEntryDrawerExpanded(true);
      setValidation({
        message: "Anesthetic Plan",
        items: ["Anesthetic Plan"],
        sectionKeys: [],
        controlKeys: ["task_plan"],
      });
      return;
    }
    clearValidation();
    if (!currentWorkArtifact.id) {
      setWorkflowActionBlocker({
        code: "workflow_action_failed",
        title: "Workflow state incomplete",
        message: "Reload the workflow before submitting progress.",
      });
      return;
    }
    setPlanLockConfirmationSnapshot(null);
    setPlanLockConfirmationSnapshot({
      allowTerminalCommandRecovery: options?.allowTerminalCommandRecovery,
      artifactId: currentWorkArtifact.id,
      draftVersion: currentWorkArtifact.draft_version,
      finalVersion: currentWorkArtifact.final_version,
      planText,
      taskId: props.context.task.id,
      taskStep: currentStep,
      terminalCommandId: options?.terminalCommandId,
    });
    setPlanLockConfirmationOpen(true);
  };
  const taskPlanLockSnapshotIsCurrent = (
    snapshot: TaskPlanLockConfirmationSnapshot | null,
  ) => {
    if (!snapshot) {
      return false;
    }
    return (
      snapshot.taskId === props.context.task.id &&
      snapshot.artifactId === (currentWorkArtifact.id ?? null) &&
      snapshot.taskStep === currentStep &&
      snapshot.finalVersion === currentWorkArtifact.final_version &&
      snapshot.planText === planText
    );
  };
  const confirmTaskPlanLock = async () => {
    if (!planLockConfirmationSnapshot) {
      await requestTaskPlanLock();
      return;
    }
    if (!terminalAction.begin()) {
      return;
    }
    if (
      !guardWorkflowProgression({
        allowTerminalCommandRecovery:
          planLockConfirmationSnapshot.allowTerminalCommandRecovery,
        commandMode: "step_complete",
        terminalCommandId: planLockConfirmationSnapshot.terminalCommandId,
        terminalCommandType: "TASK_PLAN_COMPLETE",
      })
    ) {
      setPlanLockConfirmationOpen(false);
      setPlanLockConfirmationSnapshot(null);
      terminalAction.end();
      return;
    }
    if (!taskPlanLockSnapshotIsCurrent(planLockConfirmationSnapshot)) {
      setPlanLockConfirmationOpen(false);
      setPlanLockConfirmationSnapshot(null);
      setWorkflowActionBlocker(stalePlanLockConfirmationBlocker());
      terminalAction.end();
      return;
    }
    const confirmedSnapshot = planLockConfirmationSnapshot;
    let resolvedTerminalCommandId = confirmedSnapshot.terminalCommandId;
    setPlanLockConfirmationPending(true);
    try {
      if (!editAuthority.leaseIdentity) {
        throw new Error("Task edit lease is not available.");
      }
      await runTerminalWorkflowCommand({
        commandId: confirmedSnapshot.terminalCommandId,
        commandType: "TASK_PLAN_COMPLETE",
        draftSync: screen.draftSync,
        expectedDraftVersion: confirmedSnapshot.draftVersion,
        expectedFinalVersion: confirmedSnapshot.finalVersion,
        expectedTaskWorkArtifactId: confirmedSnapshot.artifactId,
        flushPendingTimerEvents: timer.flushPendingEvents,
        formJson: screen.raw.formJson,
        getTimerSnapshot: getCurrentTimerSnapshot,
        leaseIdentity: editAuthority.leaseIdentity!,
        mode: "step_complete",
        onCommandIdentityResolved: ({ commandId }) => {
          resolvedTerminalCommandId = commandId;
        },
        planText: confirmedSnapshot.planText,
        resumeTrackingAfterFailure: () =>
          timer.resumeTrackingAfterTerminalSubmitFailure(),
        suspendTracking: () => timer.suspendTrackingForTerminalSubmit(),
        taskId,
      });
      setPlanLockConfirmationPending(false);
      setPlanLockConfirmationOpen(false);
      setPlanLockConfirmationSnapshot(null);
      uiState.setPlanEntryDrawerExpanded(false);
      uiState.setPlanReferenceDrawerExpanded(false);
      try {
        await refresh.refetchTaskContext();
        await navigateToTaskView(questionnaireView, true, true);
      } catch (error) {
        console.error(
          "Workflow step completed, but refresh/navigation failed.",
          error,
        );
        setWorkflowNotice(
          "Anesthetic Plan was completed, but the page could not refresh automatically. Reload the workflow to continue.",
        );
      }
    } catch (error) {
      setPlanLockConfirmationPending(false);
      setPlanLockConfirmationOpen(false);
      setPlanLockConfirmationSnapshot(null);
      const blocker = workflowActionBlockerFromError(
        error,
        "Unable to complete the Anesthetic Plan step. Try syncing again and retry.",
        {
          connectivity,
          refreshStatus: refreshWorkflowStatus,
          retry: async () => {
            setWorkflowActionBlocker(null);
            await retryHandlersRef.current.taskPlan?.({
              allowTerminalCommandRecovery: true,
              terminalCommandId: resolvedTerminalCommandId,
              terminalCommandType: "TASK_PLAN_COMPLETE",
            });
          },
        },
      );
      if (!openSubmissionSyncRecovery("plan_submission_blocked", blocker)) {
        showWorkflowActionBlocker(blocker);
      }
    }
    terminalAction.end();
  };
  const submitEfficiencyQuestionnaire = async (options?: TerminalRetryOptions) => {
    if (
      !guardWorkflowProgression({
        ...options,
        commandMode: "final_submit",
        terminalCommandType: "TASK_SUBMIT",
      })
    ) {
      return;
    }
    const feedback = efficiencyValidationFeedback(
      efficiencyQuestionnaire,
    );
    if (feedback.message) {
      setValidation(feedback);
      return;
    }
    if (!terminalAction.begin()) {
      return;
    }
    try {
      clearValidation();
      terminalAction.setPending(true);
      if (!editAuthority.leaseIdentity) {
        throw new Error("Task edit lease is not available.");
      }
      const leaseIdentity = editAuthority.leaseIdentity;
      await submitWorkflowQuestionnaire({
        afterSubmit: async () => {
          uiState.clearEntityState();
          await refresh.invalidateTaskGraph();
        },
        draft: screen.draft,
        draftSync: screen.draftSync,
        commandId: options?.terminalCommandId,
        formJson: screen.raw.formJson,
        flushPendingTimerEvents: timer.flushPendingEvents,
        navigateHome: () => navigate({ to: "/" }),
        onSuccess: () => {
          toast.success("Task submitted.");
        },
        planText,
        questionnaireJson: efficiencyQuestionnaire,
        resumeTrackingAfterSubmitFailure: () =>
          timer.resumeTrackingAfterTerminalSubmitFailure(),
        stopTracking: () => timer.stopTracking(),
        suspendTrackingForSubmit: () =>
          timer.suspendTrackingForTerminalSubmit({ finalizesWorkflow: true }),
        leaseIdentity,
        taskVersionState: {
          draftVersion: currentWorkArtifact.draft_version,
          finalVersion: currentWorkArtifact.final_version,
        },
        taskId,
        getTimerSnapshot: getCurrentTimerSnapshot,
      });
    } catch (error) {
      const blocker = workflowActionBlockerFromError(
        error,
        "Unable to submit the questionnaire. Try syncing again and retry.",
        {
          connectivity,
          refreshStatus: refreshWorkflowStatus,
          retry: async () => {
            setWorkflowActionBlocker(null);
            await retryHandlersRef.current.efficiencyQuestionnaire?.({
              allowTerminalCommandRecovery: true,
              terminalCommandId: options?.terminalCommandId,
              terminalCommandType: "TASK_SUBMIT",
            });
          },
        },
      );
      if (
        !openSubmissionSyncRecovery(
          "questionnaire_submission_blocked",
          blocker,
        )
      ) {
        showWorkflowActionBlocker(blocker);
      }
    } finally {
      terminalAction.setPending(false);
      terminalAction.end();
    }
  };
  const submitUtilityQuestionnaire = async (options?: TerminalRetryOptions) => {
    if (
      !guardWorkflowProgression({
        ...options,
        commandMode: "final_submit",
        terminalCommandType: "TASK_SUBMIT",
      })
    ) {
      return;
    }
    const feedback = utilityValidationFeedback(utilityQuestionnaire);
    if (feedback.message) {
      setValidation(feedback);
      return;
    }
    if (!terminalAction.begin()) {
      return;
    }
    try {
      clearValidation();
      terminalAction.setPending(true);
      if (!editAuthority.leaseIdentity) {
        throw new Error("Task edit lease is not available.");
      }
      const leaseIdentity = editAuthority.leaseIdentity;
      await submitWorkflowQuestionnaire({
        afterSubmit: async () => {
          uiState.clearEntityState();
          await refresh.invalidateTaskGraph();
        },
        draft: screen.draft,
        draftSync: screen.draftSync,
        commandId: options?.terminalCommandId,
        formJson: screen.raw.formJson,
        flushPendingTimerEvents: timer.flushPendingEvents,
        navigateHome: () => navigate({ to: "/" }),
        onSuccess: () => {
          toast.success("Task submitted.");
        },
        planText,
        questionnaireJson: utilityQuestionnaire,
        resumeTrackingAfterSubmitFailure: () =>
          timer.resumeTrackingAfterTerminalSubmitFailure(),
        stopTracking: () => timer.stopTracking(),
        suspendTrackingForSubmit: () =>
          timer.suspendTrackingForTerminalSubmit({ finalizesWorkflow: true }),
        leaseIdentity,
        taskVersionState: {
          draftVersion: currentWorkArtifact.draft_version,
          finalVersion: currentWorkArtifact.final_version,
        },
        taskId,
        getTimerSnapshot: getCurrentTimerSnapshot,
      });
    } catch (error) {
      const blocker = workflowActionBlockerFromError(
        error,
        "Unable to submit the questionnaire. Try syncing again and retry.",
        {
          connectivity,
          refreshStatus: refreshWorkflowStatus,
          retry: async () => {
            setWorkflowActionBlocker(null);
            await retryHandlersRef.current.utilityQuestionnaire?.({
              allowTerminalCommandRecovery: true,
              terminalCommandId: options?.terminalCommandId,
              terminalCommandType: "TASK_SUBMIT",
            });
          },
        },
      );
      if (
        !openSubmissionSyncRecovery(
          "questionnaire_submission_blocked",
          blocker,
        )
      ) {
        showWorkflowActionBlocker(blocker);
      }
    } finally {
      terminalAction.setPending(false);
      terminalAction.end();
    }
  };
  retryHandlersRef.current.taskPlan = requestTaskPlanLock;
  retryHandlersRef.current.efficiencyQuestionnaire = submitEfficiencyQuestionnaire;
  retryHandlersRef.current.utilityQuestionnaire = submitUtilityQuestionnaire;
  const taskFooterContent =
    activeView === "plan" ? (
      <AnestheticPlanDrawer
        title="Anesthetic Plan"
        help={taskPlanHelpText}
        tutorialAnchorId="reviewer-plan-drawer"
        value={canEditActiveStep ? planText : latestPlanText}
        expanded={displayedPlanEntryDrawerExpanded}
        editable={canEditActiveStep}
        invalid={validation.controlKeys.includes("task_plan")}
        onToggle={() =>
          uiState.setPlanEntryDrawerExpanded((current) => !current)
        }
        onEngage={() => void engage()}
        onChange={(next) => {
          if (!canEditActiveStep) {
            return;
          }
          setPlanText(next);
          clearValidation();
          void queueCurrentDraft({ planText: next });
        }}
        actionLabel={canEditActiveStep ? "Submit Anesthetic Plan" : undefined}
        actionHelp={
          canEditActiveStep
            ? "Submission will finalize the Anesthetic Plan such that it will no longer be editable."
            : undefined
        }
        actionTestId="task-plan-complete"
        textareaTestId="task-plan-textarea"
        actionDisabled={
          !workflowActionAvailability.available || planLockConfirmationPending
        }
        actionPending={planLockConfirmationPending}
        actionPendingLabel="Submitting Anesthetic Plan..."
        onAction={requestTaskPlanLock}
        dataFocusFieldId="plan.text"
        dataFocusFallbackOrder={0}
        validation={validation}
        heightRatio={planDrawerLayout.currentRatio}
        shortcutMaximized={planDrawerLayout.shortcutMaximized}
        onHeightRatioChange={planDrawerLayout.setCurrentRatio}
        onToggleHeightPreset={planDrawerLayout.togglePreset}
      />
    ) : activeView === "utility_questionnaire" ? (
      <AnestheticPlanDrawer
        key={`${props.context.task.id}-utility-questionnaire-reference-plan`}
        title="Anesthetic Plan"
        help="Reference the saved anesthetic plan while completing the questionnaire."
        tutorialAnchorId="reviewer-plan-drawer"
        value={latestPlanText}
        expanded={displayedPlanReferenceDrawerExpanded}
        onToggle={() =>
          uiState.setPlanReferenceDrawerExpanded((current) => !current)
        }
        heightRatio={planDrawerLayout.currentRatio}
        shortcutMaximized={planDrawerLayout.shortcutMaximized}
        onHeightRatioChange={planDrawerLayout.setCurrentRatio}
        onToggleHeightPreset={planDrawerLayout.togglePreset}
      />
    ) : activeView === "efficiency_questionnaire" ? (
      <AnestheticPlanDrawer
        key={`${props.context.task.id}-efficiency-questionnaire-reference-plan`}
        title="Anesthetic Plan"
        help="Reference the saved anesthetic plan while completing the questionnaire."
        tutorialAnchorId="reviewer-plan-drawer"
        value={latestPlanText}
        expanded={displayedPlanReferenceDrawerExpanded}
        onToggle={() =>
          uiState.setPlanReferenceDrawerExpanded((current) => !current)
        }
        heightRatio={planDrawerLayout.currentRatio}
        shortcutMaximized={planDrawerLayout.shortcutMaximized}
        onHeightRatioChange={planDrawerLayout.setCurrentRatio}
        onToggleHeightPreset={planDrawerLayout.togglePreset}
      />
    ) : null;
  const subsetHeaderBadge = workflowSubsetHeaderBadge(
    props.context.case.subset_selected,
  );
  const workflowCompactHeader = !isAdminView
    ? {
        title: buildCompactCaseLabel({
          caseDisplayName: props.context.case.case_display_name,
          procedureDate: props.context.case.procedure_date,
          surgicalSpecialty: props.context.case.surgical_specialty,
        }),
        statusContent: (
          <WorkflowStatusPanel
            steps={workflowSteps}
            activeStep={activeView}
            tutorialAnchorId="workflow-status-panel"
            variant="compact"
          />
        ),
        badges: [
          ...(subsetHeaderBadge ? [subsetHeaderBadge] : []),
          syncBadgeForHeader,
        ],
        forceCompact:
          (activeView === "plan" && displayedPlanEntryDrawerExpanded) ||
          ((activeView === "utility_questionnaire" ||
            activeView === "efficiency_questionnaire") &&
            displayedPlanReferenceDrawerExpanded),
      }
    : undefined;
  const preserveFrozenTableMobileScroll =
    activeView === "plan" ||
    activeView === "utility_questionnaire" ||
    activeView === "submitted";
  const helpSurfaceId: HelpSurfaceId =
    activeView === "plan"
      ? "task.plan"
      : activeView === "efficiency_questionnaire"
        ? "task.efficiency_questionnaire"
        : activeView === "submitted"
          ? isEfficiencyWorkflow
            ? "task.submitted_efficiency"
            : "task.submitted_utility"
          : "task.utility_questionnaire";
  const tutorialSectionId = sectionForTaskRole(props.context.task.role);
  const helpDrawerTitle = `Anes-${props.context.task.role}: ${
    activeStepDescriptor?.label ?? "Workflow"
  } Help`;

  const modalContent = (
    <TaskDetailModals
      caseInfo={caseInfo}
      chatRawModalOpen={chatRawModalOpen}
      eligibilityReviewModalOpen={eligibilityReviewModalOpen}
      assignmentConcernBlocksEditing={assignmentConcernBlocksEditing}
      onChatRawClose={() => setChatRawModalOpen(false)}
      onEligibilityReviewClose={() => setEligibilityReviewModalOpen(false)}
      onAssignmentConcernReleaseReasonChange={setAssignmentConcernReleaseReason}
      onRespondAssignmentConcern={(decision, reason) =>
        void respondToAssignmentConcern(decision, reason)
      }
      onReturnHome={() => void navigate({ to: "/", replace: true })}
      onShowSkip={() => {
        setEligibilityReviewModalOpen(false);
        setReviewerEligibilityError(null);
        setSkipDecision("declined_prior_care");
        setSkipReason("");
        setSkipDialogOpen(true);
      }}
      onSkipCancel={() => {
        setReviewerEligibilityError(null);
        setSkipDialogOpen(false);
      }}
      onSkipConfirm={() =>
        void submitReviewerEligibilityDecision(skipDecision, skipReason)
      }
      onSkipDecisionChange={setSkipDecision}
      onSkipReasonChange={setSkipReason}
      onSubmitEligibilityReview={() => {
        if (reviewerAttestationRequired) {
          void submitReviewerEligibilityDecision("attested_eligible");
          return;
        }
        setEligibilityReviewModalOpen(false);
      }}
      reviewerActionAvailability={reviewerActionAvailability}
      reviewerActionBlockerMessage={reviewerActionBlockerMessage}
      reviewerAttestationRequired={reviewerAttestationRequired}
      reviewerEligibilityError={reviewerEligibilityError}
      reviewerEligibilityPending={reviewerEligibilityPending}
      reviewerProgressContent={
        reviewerEligibilityPending && workflowActionProgressState.active ? (
          <WorkflowActionProgressPanel progress={workflowActionProgressState} />
        ) : undefined
      }
      searchReturnToDashboard={() => navigate({ to: "/", replace: true })}
      showEligibilityReviewModal={showEligibilityReviewModal}
      assignmentConcernReleaseReason={assignmentConcernReleaseReason}
      skipDecision={skipDecision}
      skipDialogOpen={skipDialogOpen}
      skipReason={skipReason}
      taskContext={props.context}
    />
  );
  const sidebarContent = (
    <>
      <CaseInfoSummaryCard
        variant="dense"
        caseInfo={caseInfo}
        tutorialAnchorId="case-info-summary-card"
      />
      <TimerPanel
        title="Timer"
        timer={timer}
        offline={!isOnline}
        interactive={
          timerAuthority.interactionEnabled && !terminalActionPending
        }
        tutorialAnchorId="timer-panel"
      />
    </>
  );
  const bodyContent = (
    <>
      {workflowNotice ? (
        <div className="workflow-inline-notice">{workflowNotice}</div>
      ) : null}
      {showInlineEditSessionLock ? (
        <div
          className="workflow-inline-notice workflow-action-blocker-notice"
          data-testid="workflow-edit-session-lock-notice"
        >
          <div className="field-stack">
            <strong>{editBlockNotice.title}</strong>
            <p>{editBlockNotice.message}</p>
            {editBlockNotice.details?.map((detail) => (
              <p key={detail}>{detail}</p>
            ))}
          </div>
          {editAuthority.canTakeOver ? (
            <div className="modal-actions">
              <button
                type="button"
                className="ghost-button"
                onClick={editAuthority.takeOver}
              >
                Take over editing
              </button>
            </div>
          ) : null}
        </div>
      ) : null}
      <TaskSourceMaterialPanels
        activeView={activeView}
        chatSections={caseArtifactChatSections}
        manualSections={caseArtifactManualSections}
        questionnaireKind={props.context.workflow.questionnaire_kind}
        sourcePanels={referenceSourcePanels}
      />

      <TaskDetailPanels
        activeView={activeView}
        caseArtifactChatSections={caseArtifactChatSections}
        caseArtifactManualSections={caseArtifactManualSections}
        canEditActiveStep={canEditActiveStep}
        displayedEfficiencyQuestionnaire={displayedEfficiencyQuestionnaire}
        displayedUtilityQuestionnaire={displayedUtilityQuestionnaire}
        engage={engage}
        latestEfficiencyQuestionnaire={latestEfficiencyQuestionnaire}
        latestPlanText={props.context.latest_final?.plan_text ?? planText}
        latestUtilityQuestionnaire={latestUtilityQuestionnaire}
        retrospectiveEfficiencyReviewNote={RETROSPECTIVE_CHAT_ONLY_REVIEW_NOTE}
        retrospectiveUtilityReviewNote={
          props.context.task.role === "B"
            ? undefined
            : RETROSPECTIVE_MANUAL_AND_CHAT_REVIEW_NOTE
        }
        onEfficiencyQuestionnaireChange={(next) => {
          if (!canEditActiveStep) {
            return;
          }
          setEfficiencyQuestionnaire(next);
          clearValidation();
          void timer.markQuestionnaireStarted();
          void queueCurrentDraft({
            questionnaireJson: next as unknown as Record<string, unknown>,
          });
        }}
        onSubmitEfficiencyQuestionnaire={submitEfficiencyQuestionnaire}
        onSubmitUtilityQuestionnaire={submitUtilityQuestionnaire}
        onUtilityQuestionnaireChange={(next) => {
          if (!canEditActiveStep) {
            return;
          }
          setUtilityQuestionnaire(next);
          clearValidation();
          void timer.markQuestionnaireStarted();
          void queueCurrentDraft({
            questionnaireJson: next as unknown as Record<string, unknown>,
          });
        }}
        onViewChatRaw={() => setChatRawModalOpen(true)}
        planText={planText}
        showEfficiencyReview={showEfficiencyReview}
        submittedSourcePanels={submittedSourcePanels}
        showUtilityReview={showUtilityReview}
        validation={validation}
        workflowActionAvailability={workflowActionAvailability}
      />
    </>
  );
  const adminDetailsDrawer = isAdminView ? (
    <AdminReviewDetailsDrawer
      context={props.context}
      taskLabel={page.title.split(" · ")[0]}
      open={adminReview.isAdminDetailsDrawerOpen}
      onToggle={adminReview.toggleAdminDetailsDrawer}
      correctionReason={adminReview.correctionReason}
      onCorrectionReasonChange={adminReview.setCorrectionReason}
      correctionPlan={adminReview.correctionPlan}
      onCorrectionPlanChange={adminReview.setCorrectionPlan}
      correctionDisabled={
        !isOnline ||
        !props.context.latest_final ||
        !props.context.current_work_artifact
      }
      onCreateCorrection={async () =>
        adminReview
          .submitCorrection(async ({ reason, planText }) => {
            if (
              !props.context.latest_final ||
              !props.context.current_work_artifact
            ) {
              return;
            }
            await createCorrection(taskId, {
              base_final_version:
                props.context.current_work_artifact.final_version,
              reason,
              supersedes_final_id: props.context.latest_final.id,
              plan_text: planText,
              form_json: props.context.latest_final.form_json,
              questionnaire_json: props.context.latest_final.questionnaire_json,
            });
            await refresh.invalidateTaskSummary();
          })
          .then(() => {
            toast.success("Correction created for this submission.");
          })
          .catch((error) => {
            toast.error(
              formatActionErrorToast(
                "create a correction",
                error,
                "Failed to create a correction.",
              ),
            );
          })
      }
    />
  ) : null;
  const helpDrawer = !isAdminView ? (
    <HelpDrawer
      open={uiState.helpOpen}
      onToggle={uiState.toggleHelpOpen}
      surfaceId={helpSurfaceId}
      tutorialSectionId={tutorialSectionId}
      tutorialStepId={
        activeView === "plan"
          ? "reviewer_plan"
          : activeView === "efficiency_questionnaire"
            ? "reviewer_efficiency_questionnaire"
            : activeView === "submitted" && isEfficiencyWorkflow
              ? "reviewer_efficiency_questionnaire"
              : "reviewer_utility_questionnaire"
      }
      title={helpDrawerTitle}
    />
  ) : null;

  return (
    <StudyAppTabScopeProvider
      enabled={!isAdminView}
      scopeId={`task:${taskId}:${activeView}`}
    >
      <WorkflowDataFocusProvider scope={workflowDataFocusScope}>
        <WorkflowDataFocusTabEntryPoint enabled={!isAdminView} />
        <WorkflowCoordinatorShell
          title={page.title}
          description={page.description}
          scrollResetKey={`${taskId}:${activeView}`}
          badgePlacement={isAdminView ? "above-title" : "subtitle-inline"}
          badges={
            isAdminView
              ? [
                  workflowTaskStatusHeaderBadge(props.context.task.status),
                  humanizeCaseStatus(props.context.case.status),
                  ...(subsetHeaderBadge ? [subsetHeaderBadge] : []),
                  syncBadgeForHeader,
                  ...(isReadOnly ? ["Read-only"] : []),
                ]
              : [
                  workflowTaskStatusHeaderBadge(props.context.task.status),
                  ...(subsetHeaderBadge ? [subsetHeaderBadge] : []),
                  syncBadgeForHeader,
                  ...(isReadOnly ? ["Read-only"] : []),
                ]
          }
          breadcrumbs={page.breadcrumbs}
          headerActions={
            !isAdminView && showSkipCaseButton ? (
              <button
                type="button"
                className="ghost-button"
                data-testid="workflow-skip-case-button"
                disabled={reviewerEligibilityPending}
                onClick={() => {
                  setReviewerEligibilityError(null);
                  setEligibilityReviewModalOpen(false);
                  setSkipDecision("declined_prior_care");
                  setSkipReason("");
                  setSkipDialogOpen(true);
                }}
              >
                Skip Case
              </button>
            ) : null
          }
          stickyHeaderContent={
            <WorkflowStatusPanel
              steps={workflowSteps}
              activeStep={activeView}
              tutorialAnchorId="workflow-status-panel"
              variant="full"
              onStepSelect={(stepKey) => {
                void navigateToTaskView(stepKey as TaskWorkflowView);
              }}
              showWorkflowMetadata={isAdminView}
              workflowLabel={
                isAdminView
                  ? humanizeCaseStatus(props.context.case.status)
                  : undefined
              }
            />
          }
          workflowCompactHeader={workflowCompactHeader}
          workflowHeaderControl={{
            mode: uiState.workflowHeaderMode,
            onModeChange: uiState.setWorkflowHeaderMode,
          }}
          preserveBoundedScrollOnMobile={preserveFrozenTableMobileScroll}
          footerContent={taskFooterContent}
          topStatusRail={
            showEditOwnershipPausedRail ? (
              <div
                className="workflow-top-status-rail workflow-top-status-rail-danger"
                data-testid="workflow-edit-session-lock-notice"
                role="status"
              >
                {EDIT_OWNERSHIP_PAUSED_RAIL_MESSAGE}
              </div>
            ) : null
          }
          unsavedChangesGuard={unsavedChangesGuard}
          onClearPendingModeSwitch={
            appViewModeNavigation.clearPendingModeSwitch
          }
          draftConflict={
            screen.draftSync.conflict
              ? {
                  localDraft: screen.draftSync.conflict.localDraft,
                  serverDraft: screen.draftSync.conflict.serverDraft,
                  onKeepMine: () =>
                    void screen.draftSync.resolveConflictKeepMine(),
                  onUseServer: () =>
                    void screen.draftSync.resolveConflictUseServer(),
                }
              : null
          }
          planLock={{
            open: planLockConfirmationOpen,
            confirmLabel: planLockConfirmationSnapshot ? undefined : "Retry sync",
            confirmationPrompt: planLockConfirmationSnapshot ? undefined : null,
            message: planLockConfirmationSnapshot
              ? TASK_PLAN_LOCK_CONFIRMATION_MESSAGE
              : TASK_PLAN_LOCK_DRAFT_SYNC_RETRY_MESSAGE,
            pending: planLockConfirmationPending,
            pendingConfirmLabel: planLockConfirmationSnapshot ? "Submitting..." : "Saving...",
            onCancel: () => {
              if (planLockConfirmationPending) {
                return;
              }
              setPlanLockConfirmationOpen(false);
              setPlanLockConfirmationSnapshot(null);
              resetWorkflowActionProgress();
            },
            onConfirm: confirmTaskPlanLock,
          }}
          workflowActionBlocker={
            workflowActionBlocker
              ? {
                  blocker: workflowActionBlocker,
                  onDismiss: dismissWorkflowActionBlocker,
                }
              : null
          }
          localSyncAttention={
            localSyncAttentionProps
              ? {
                  ...localSyncAttentionProps,
                  connectivity,
                  reportContext: {
                    caseId: props.context.case.case_id,
                    taskId: props.context.task.id,
                    taskWorkArtifactId: currentWorkArtifact.id ?? null,
                    syncStatus: syncBadge?.label ?? null,
                    pendingWork: pendingWork
                      ? {
                          status: pendingWork.status,
                          pendingBatchCount: pendingWork.pendingBatchCount,
                          pendingDraftBatchCount: pendingWork.pendingDraftBatchCount,
                          pendingTimerBatchCount: pendingWork.pendingTimerBatchCount,
                          failedBatchCount: pendingWork.failedBatchCount,
                          blockedBatchCount: pendingWork.blockedBatchCount,
                          scanFailed: pendingWork.scanFailed,
                        }
                      : {},
                    timerQueue: pendingWork
                      ? {
                          malformedOwnedTimerEventCount:
                            pendingWork.malformedOwnedTimerEventCount,
                          malformedTimerEventCount: pendingWork.malformedTimerEventCount,
                          malformedUnknownOwnerTimerEventCount:
                            pendingWork.malformedUnknownOwnerTimerEventCount,
                          pendingRawTimerEventCount: pendingWork.pendingRawTimerEventCount,
                          pendingTimerBatchCount: pendingWork.pendingTimerBatchCount,
                          pendingTimerEventCount: pendingWork.pendingRawTimerEventCount,
                          scanFailed: pendingWork.scanFailed,
                        }
                      : {},
                    terminalCommandJournal: terminalCommandJournal
                      ? {
                          status: terminalCommandJournal.status,
                          activeRecordCount:
                            terminalCommandJournal.activeRecords.length,
                          notFoundCount: terminalCommandJournal.notFoundCount,
                          pendingCount: terminalCommandJournal.pendingCount,
                          unreachableCount:
                            terminalCommandJournal.unreachableCount,
                          scanFailed: terminalCommandJournal.scanFailed,
                          selected: terminalCommandRecoveryDescriptor
                            ? {
                                commandIdPresent: Boolean(
                                  terminalCommandRecoveryDescriptor.commandId,
                                ),
                                commandType:
                                  terminalCommandRecoveryDescriptor.commandType,
                                projectionStatus:
                                  terminalCommandRecoveryDescriptor.projectionStatus,
                                recoveryKind:
                                  terminalCommandRecoveryDescriptor.recoveryKind,
                                status:
                                  terminalCommandRecoveryDescriptor.record.status,
                              }
                            : null,
                        }
                      : {},
                    editLease: {
                      canEdit: editAuthority.canEdit,
                      canTakeOver: editAuthority.canTakeOver,
                      leaseGenerationPresent:
                        typeof editAuthority.leaseIdentity?.lease_generation ===
                        "number",
                      localStatus: editAuthority.localLeaseStatus,
                      serverStatus: editAuthority.serverLeaseStatus,
                      taskWorkArtifactIdPresent: Boolean(
                        editAuthority.leaseIdentity?.task_work_artifact_id,
                      ),
                    },
                  },
                }
              : null
          }
          modalContent={modalContent}
          sidebarContent={sidebarContent}
          bodyContent={bodyContent}
          adminDetailsDrawer={adminDetailsDrawer}
          helpDrawer={helpDrawer}
        />
      </WorkflowDataFocusProvider>
    </StudyAppTabScopeProvider>
  );
}
