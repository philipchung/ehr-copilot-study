import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useNavigate, useParams, useSearch } from "@tanstack/react-router";

import { CaseSummary, TaskContextResponse } from "../../../../api/workflows";
import type { WorkflowCommandType } from "../../../../api/requestTypes";
import { createCorrection } from "../../../../api/admin";
import { UsersCircleIcon } from "../../../../components/Icons";
import { ValidationFeedback } from "../../../../components/common/PageScaffold";
import { StudyAppTabScopeProvider } from "../../../../components/focus/StudyAppTabScope";
import {
  formatActionErrorToast,
  useToast,
} from "../../../../components/common/ToastProvider";
import { HelpDrawer } from "../../../../components/help/HelpDrawer";
import { useAppViewModeNavigation } from "../../../../appViewModeContext";
import { useConnectivity } from "../../../../connectivityContext";
import { stableJsonEqual, stableJsonStringify } from "../../../../stableJson";
import { ensureClientIdentity } from "../../../../stores/clientIdentity";
import {
  scanTerminalWorkflowCommandJournalForTask,
  type TerminalWorkflowCommandJournalRecord,
} from "../../../../stores/terminalWorkflowCommandJournal";
import { TASK_TIMER_MOUNT_POLICIES } from "../../../../hooks/taskTimerPolicy";
import { useTaskTimer } from "../../../../hooks/useTaskTimer";
import { artifactTimingEvidence } from "../../../../timingEvidence";
import { caseWorkflowPageMetadata } from "../../../../pageMetadata";
import { SUBSET_SELECTED_HELP } from "../../../../lifecycleHelp";
import {
  buildCompactCaseLabel,
  formatDateTimeLabel,
} from "../../../../pageUtils";
import {
  CHART_REVIEW_SECTIONS,
  parseChatEhrMarkdown,
} from "../../../../studyConfig";
import { buildWorkflowViewSearch } from "../../../../workflowRouting";
import {
  CaseWorkflowView,
  normalizeWorkflowView,
} from "../../../../workflowViews";
import { AdminReviewDetailsDrawer } from "../AdminReviewDetailsDrawer";
import { CaseInfoSummaryCard } from "../CaseInfoSummaryCard";
import { TimerPanel } from "../TimerPanel";
import { useCaseWorkflowScreenState } from "../useTaskScreenState";
import { STUDY_TERMINOLOGY } from "../../../../studyTerminology";
import {
  resolvedSectionLabels,
  validateChatEhrCompletion,
  utilityValidationFeedback,
} from "../workflowValidation";
import { usePlanDrawerLayoutPreferences } from "../workflowPersistence";
import {
  ChatEhrLookback,
  DraftState,
  emptyValidationFeedback,
  normalizeChatEhrLookback,
  normalizeSections,
  normalizeUtilityQuestionnaire,
  sectionIsResolved,
  snapshotPlanValue,
  SectionEntry,
} from "../workflowTypes";
import { WorkflowStatusPanel } from "../WorkflowStatusPanel";
import { useWorkflowAdminReviewState } from "../shared/useWorkflowAdminReviewState";
import { useWorkflowCompactRailPanels } from "../shared/useWorkflowCompactRailPanels";
import { useLocalSyncAttentionController } from "../shared/useLocalSyncAttentionController";
import { useWorkflowSyncState } from "../shared/useWorkflowSyncState";
import { useWorkflowValidationState } from "../shared/useWorkflowValidationState";
import { useWorkflowViewNavigation } from "../shared/useWorkflowViewNavigation";
import { useWorkflowEditAuthority } from "../shared/useWorkflowEditAuthority";
import { useWorkflowTerminalAction } from "../shared/useWorkflowTerminalAction";
import { emitWorkflowSyncDiagnosticEvent } from "../shared/workflowSyncDiagnostics";
import {
  workflowSubsetHeaderBadge,
  workflowTaskStatusHeaderBadge,
} from "../shared/workflowHeaderBadges";
import { useCaseWorkflowUiState } from "../shared/workflowUiState";
import { useSidebarShell } from "../../../../sidebarShellContext";
import type { HelpSurfaceId } from "../../../../tutorialGuidance";
import { AnesAPlanDrawerPresentation } from "./AnesAWorkflowPresentation";
import { CaseWorkflowModals } from "./CaseWorkflowModals";
import { CaseWorkflowPanels } from "./CaseWorkflowPanels";
import { formatDisplayedStudyPromptText } from "./studyPrompt";
import { useCaseParticipants } from "./useCaseParticipants";
import { useCaseWorkflowRefresh } from "./useCaseWorkflowRefresh";
import {
  buildAnesAFormJsonFromEditorState,
  buildAnesAQuestionnaireJsonFromEditorState,
} from "./anesAComposer";
import {
  visibleAnesAWorkflowStep,
  getFormJsonValue,
} from "../../../../terminology";
import {
  engageWorkflowTimer,
  classifyTerminalWorkflowCommandRecovery,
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
  firstWorkflowActionBlocker,
  isLocalSyncAttentionBlocker,
  isWorkflowAvailabilityDialogBlocker,
  shouldShowEditOwnershipPausedRail,
  shouldShowExplicitWorkflowActionBlockerDialog,
  shouldShowWorkflowActionBlockerDialog,
  stalePlanLockConfirmationBlocker,
  terminalWorkflowCommandJournalBlocker,
  type WorkflowActionBlocker,
  workflowActionBlockerDialogKey,
  workflowActionBlockerFromError,
  workflowEditBlockerCopy,
} from "../shared/workflowActionAvailability";
import type { TerminalWorkflowCommandMode } from "../shared/terminalWorkflowPreflightPolicy";

const INITIAL_PLAN_LOCK_CONFIRMATION_MESSAGE =
  "Submitting your Manual Chart Review & Plan is final and you will no longer be able to edit the Manual Chart Review or Anesthetic Plan before ChatEHR Chart Review.";

const UPDATED_PLAN_LOCK_CONFIRMATION_MESSAGE =
  "Submitting your Updated Anesthetic Plan is final and you will no longer be able to edit this workflow step and prior steps.";

const PLAN_LOCK_DRAFT_SYNC_RETRY_MESSAGE =
  "Study App needs to sync your local draft before submission. Study App has not confirmed local workflow changes on the server. If the server is unavailable or responding slowly, wait a moment and retry.";

function jsonValuesMatch(left: unknown, right: unknown) {
  return JSON.stringify(left) === JSON.stringify(right);
}

type CasePlanLockConfirmationSnapshot = {
  allowTerminalCommandRecovery?: boolean;
  artifactId: string;
  draftVersion: number;
  finalVersion: number;
  formJson: Record<string, unknown>;
  planText: string;
  taskId: string;
  taskStep: string;
  terminalCommandId?: string;
  workflowStep: "initial_plan" | "updated_plan";
};

type TerminalRetryOptions = {
  allowTerminalCommandRecovery?: boolean;
  commandMode?: TerminalWorkflowCommandMode;
  terminalCommandId?: string;
  terminalCommandType?: WorkflowCommandType;
};

type CaseWorkflowRetryHandler = (options?: TerminalRetryOptions) => void | Promise<void>;
type CaseWorkflowRetryHandlers = {
  chatEhrChartReview: CaseWorkflowRetryHandler;
  initialPlan: CaseWorkflowRetryHandler;
  questionnaire: CaseWorkflowRetryHandler;
  updatedPlan: CaseWorkflowRetryHandler;
};

function anesACorrectionTimingStepKey(
  activeView: CaseWorkflowView,
  context: TaskContextResponse,
) {
  if (
    context.task.role !== "A" ||
    context.current_work_artifact?.work_kind !== "rater_correction"
  ) {
    return null;
  }
  if (
    activeView === "manual_chart_review" ||
    activeView === "chat_ehr_chart_review" ||
    activeView === "updated_plan" ||
    activeView === "utility_questionnaire"
  ) {
    return activeView;
  }
  return null;
}

function workflowEditorControlHasFocus() {
  if (typeof document === "undefined") {
    return false;
  }
  const activeElement = document.activeElement;
  return (
    activeElement instanceof HTMLInputElement ||
    activeElement instanceof HTMLSelectElement ||
    activeElement instanceof HTMLTextAreaElement
  );
}

export function CaseWorkflowCoordinator(props: {
  caseItem: CaseSummary;
  context: TaskContextResponse;
}) {
  const navigate = useNavigate();
  const { caseId } = useParams({ from: "/cases/$caseId" });
  const search = useSearch({ from: "/cases/$caseId" });
  const toast = useToast();
  const notifyLocalSyncRecovered = useCallback(() => {
    emitWorkflowSyncDiagnosticEvent({ event: "local_sync_recovered" });
  }, []);
  const connectivity = useConnectivity();
  const isOnline = connectivity.browserOnline;
  const appViewModeNavigation = useAppViewModeNavigation();
  const { mode, setCompactRailPanels } = useSidebarShell();
  const currentWorkArtifact = requireCurrentWorkArtifact(props.context);
  const currentStep = currentWorkArtifact.task_step;
  const isRaterCorrection =
    currentWorkArtifact.work_kind === "rater_correction";
  const isNonSubsetAnesACorrection =
    props.context.task.role === "A" &&
    isRaterCorrection &&
    currentStep === "chat_ehr_chart_review" &&
    props.caseItem.subset_selected !== true;
  const isQuestionnaireAnesACorrection =
    props.context.task.role === "A" &&
    isRaterCorrection &&
    currentStep === "utility_questionnaire";
  const workflowSteps = props.context.workflow.steps;
  const activeView = (normalizeWorkflowView(search.view, workflowSteps) ??
    "manual_chart_review") as CaseWorkflowView;
  const page = caseWorkflowPageMetadata({
    caseItem: props.caseItem,
    persona: search.persona,
    origin: search.origin,
    activeView,
    readOnly: !props.context.workflow.can_edit,
    returnHref: search.return_href,
  });
  const isReadOnly = !props.context.workflow.can_edit;
  const isAdminView = props.context.workflow.is_admin_view;
  const serverWorkflowStep = workflowSteps.find((step) => step.is_current)
    ?.key as CaseWorkflowView | undefined;
  const timingStepKey = anesACorrectionTimingStepKey(
    activeView,
    props.context,
  );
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
    serverCanEdit: serverCanEditActiveStep,
    taskId: props.context.task.id,
    taskWorkArtifactId: currentWorkArtifact.id ?? null,
    workflowCanEdit: props.context.workflow.can_edit,
  });
  const screen = useCaseWorkflowScreenState(props.context, editAuthority);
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
  const canEditActiveStep = editAuthority.canEdit;
  const canEditActiveStepRef = useRef(canEditActiveStep);
  canEditActiveStepRef.current = canEditActiveStep;
  const uiState = useCaseWorkflowUiState(caseId);
  const caseInfo = props.caseItem;
  const studyPromptText = formatDisplayedStudyPromptText({
    promptTemplate: props.context.case_artifact.study_prompt_text,
    procedureName: props.context.case.procedure_name,
    procedureDate: props.context.case.procedure_date,
  });
  const taskRawElapsedSeconds = currentWorkArtifact.raw_elapsed_seconds ?? 0;
  const taskSystemActiveSeconds =
    currentWorkArtifact.system_active_seconds ?? 0;
  const timerAuthority = editAuthority.buildTimerAuthority();
  const timer = useTaskTimer(
    props.context.task.id,
    taskRawElapsedSeconds,
    taskSystemActiveSeconds,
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
      timingStepKey,
      timerState: currentWorkArtifact.timer_state,
      trackingEnabled: timerAuthority.trackingEnabled,
      wallClockEnabled: timerAuthority.wallClockEnabled,
    },
  );
  const prepareTimerForCurrentTimingStep = timingStepKey
    ? timer.markCurrentTimingStep
    : undefined;
  const timingStepEntryCheckpointRef = useRef<string | null>(null);
  useEffect(() => {
    if (!timingStepKey || !currentWorkArtifact.id || !timer.isRunning || isReadOnly) {
      return;
    }
    const checkpointKey = `${currentWorkArtifact.id}:${timingStepKey}`;
    if (timingStepEntryCheckpointRef.current === checkpointKey) {
      return;
    }
    timingStepEntryCheckpointRef.current = checkpointKey;
    void timer.markCurrentTimingStep();
  }, [
    currentWorkArtifact.id,
    isReadOnly,
    timer.isRunning,
    timer.markCurrentTimingStep,
    timingStepKey,
  ]);
  const getCurrentTimerSnapshot = () => ({
    timer_snapshot: {
      raw_elapsed_seconds: timer.rawElapsedSeconds,
      system_active_seconds: timer.systemActiveSeconds,
    },
  });
  const [manualSections, setManualSections] = useState(
    screen.editor.manualSections,
  );
  const [planText, setPlanText] = useState(screen.editor.planText);
  const [chatRawText, setChatRawText] = useState(screen.editor.chatRawText);
  const [chatLookback, setChatLookback] = useState(screen.editor.chatLookback);
  const [chatSections, setChatSections] = useState(screen.editor.chatSections);
  const [utilityQuestionnaire, setUtilityQuestionnaire] = useState(
    screen.editor.utilityQuestionnaire,
  );
  const [subsetWaitState, setSubsetWaitState] = useState<
    "idle" | "waiting" | "pending"
  >("idle");
  const { clearValidation, setValidation, validation } =
    useWorkflowValidationState([
      props.context.task.id,
      screen.editor.chatRawText,
      screen.editor.chatLookback,
      screen.editor.chatSections,
      screen.draft?.draftVersion,
      screen.editor.planText,
      screen.editor.manualSections,
      screen.editor.utilityQuestionnaire,
    ]);
  const editorHydrationKey = useMemo(
    () =>
      stableJsonStringify({
        chatLookback: screen.editor.chatLookback,
        chatRawText: screen.editor.chatRawText,
        chatSections: screen.editor.chatSections,
        draftVersion: screen.draft?.draftVersion ?? null,
        manualSections: screen.editor.manualSections,
        planText: screen.editor.planText,
        taskId: props.context.task.id,
        utilityQuestionnaire: screen.editor.utilityQuestionnaire,
      }),
    [
      props.context.task.id,
      screen.draft?.draftVersion,
      screen.editor.chatLookback,
      screen.editor.chatRawText,
      screen.editor.chatSections,
      screen.editor.manualSections,
      screen.editor.planText,
      screen.editor.utilityQuestionnaire,
    ],
  );
  const editorHydrationSnapshotRef = useRef({
    chatLookback: screen.editor.chatLookback,
    chatRawText: screen.editor.chatRawText,
    chatSections: screen.editor.chatSections,
    manualSections: screen.editor.manualSections,
    planText: screen.editor.planText,
    utilityQuestionnaire: screen.editor.utilityQuestionnaire,
  });
  const draftConflictActive = Boolean(screen.draftSync.conflict);
  const previousDraftConflictActiveRef = useRef(draftConflictActive);
  editorHydrationSnapshotRef.current = {
    chatLookback: screen.editor.chatLookback,
    chatRawText: screen.editor.chatRawText,
    chatSections: screen.editor.chatSections,
    manualSections: screen.editor.manualSections,
    planText: screen.editor.planText,
    utilityQuestionnaire: screen.editor.utilityQuestionnaire,
  };
  const [workflowNotice, setWorkflowNotice] = useState<string | null>(null);
  const [workflowActionBlocker, setWorkflowActionBlocker] =
    useState<WorkflowActionBlocker | null>(null);
  const [localSyncActionBlocker, setLocalSyncActionBlocker] =
    useState<WorkflowActionBlocker | null>(null);
  const retryHandlersRef = useRef<Partial<CaseWorkflowRetryHandlers>>({});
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
  const [chatRawModalMode, setChatRawModalMode] = useState<
    "edit" | "view" | null
  >(null);
  const [promptModalOpen, setPromptModalOpen] = useState(false);
  const [planLockConfirmationStep, setPlanLockConfirmationStep] = useState<
    "initial_plan" | "updated_plan" | null
  >(null);
  const [planLockConfirmationSnapshot, setPlanLockConfirmationSnapshot] =
    useState<CasePlanLockConfirmationSnapshot | null>(null);
  const [planLockConfirmationPending, setPlanLockConfirmationPending] =
    useState(false);
  const terminalAction = useWorkflowTerminalAction({
    onBlocked: showWorkflowActionBlocker,
  });
  const refresh = useCaseWorkflowRefresh(caseId, props.context.task.id);
  const [caseOptionsOpen, setCaseOptionsOpen] = useState(false);
  const requestedCaseView = search.view;
  const rawNavigateToCaseView = useCallback(
    async (view?: CaseWorkflowView, replace = false) => {
      await navigate({
        to: "/cases/$caseId",
        params: { caseId },
        search: buildWorkflowViewSearch(search, view),
        replace,
      });
    },
    [caseId, navigate, search.origin, search.persona, search.return_href],
  );
  const { goToView: navigateToCaseView } =
    useWorkflowViewNavigation<CaseWorkflowView>({
      activeView,
      requestedView: requestedCaseView as CaseWorkflowView | undefined,
      serverWorkflowStep,
      workflowSteps,
      navigateToView: rawNavigateToCaseView,
    });
  const retryTerminalCommandRecord = useCallback(
    async (record: TerminalWorkflowCommandJournalRecord) => {
      setWorkflowActionBlocker(null);
      if (record.commandType === "ANES_A_INITIAL_PLAN_COMPLETE") {
        await retryHandlersRef.current.initialPlan?.({
          allowTerminalCommandRecovery: true,
          terminalCommandId: record.commandId,
          terminalCommandType: record.commandType,
        });
        return;
      }
      if (record.commandType === "ANES_A_UPDATED_PLAN_COMPLETE") {
        await retryHandlersRef.current.updatedPlan?.({
          allowTerminalCommandRecovery: true,
          terminalCommandId: record.commandId,
          terminalCommandType: record.commandType,
        });
        return;
      }
      if (record.commandType === "ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE") {
        await retryHandlersRef.current.chatEhrChartReview?.({
          allowTerminalCommandRecovery: true,
          terminalCommandId: record.commandId,
          terminalCommandType: record.commandType,
        });
        return;
      }
      if (record.commandType === "TASK_SUBMIT") {
        await retryHandlersRef.current.questionnaire?.({
          allowTerminalCommandRecovery: true,
          terminalCommandId: record.commandId,
          terminalCommandType: record.commandType,
        });
      }
    },
    [],
  );
  function classifyCaseTerminalCommandRecovery(
    record: TerminalWorkflowCommandJournalRecord,
  ) {
    switch (record.commandType) {
      case "ANES_A_INITIAL_PLAN_COMPLETE":
        return classifyTerminalWorkflowCommandRecovery({
          commandType: record.commandType,
          expectedFinalVersion: currentWorkArtifact.final_version,
          expectedTaskWorkArtifactId: currentWorkArtifact.id ?? null,
          formJson: buildCaseFormJson({ manualSections }),
          planText,
          record,
        });
      case "ANES_A_UPDATED_PLAN_COMPLETE":
        return classifyTerminalWorkflowCommandRecovery({
          commandType: record.commandType,
          expectedFinalVersion: currentWorkArtifact.final_version,
          expectedTaskWorkArtifactId: currentWorkArtifact.id ?? null,
          formJson: buildCaseFormJson(),
          planText,
          record,
        });
      case "ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE":
        return classifyTerminalWorkflowCommandRecovery({
          commandType: record.commandType,
          expectedFinalVersion: currentWorkArtifact.final_version,
          expectedTaskWorkArtifactId: currentWorkArtifact.id ?? null,
          formJson: buildCaseFormJson().chat_ehr_chart_review as Record<string, unknown>,
          planText: "",
          record,
        });
      case "TASK_SUBMIT":
        return classifyTerminalWorkflowCommandRecovery({
          commandType: record.commandType,
          expectedFinalVersion: currentWorkArtifact.final_version,
          expectedTaskWorkArtifactId: currentWorkArtifact.id ?? null,
          formJson: buildCaseFormJson(),
          planText,
          questionnaireJson: isNonSubsetAnesACorrection
            ? {}
            : utilityQuestionnaire,
          record,
        });
      default:
        return undefined;
    }
  }
  const terminalCommandRecoveryInFlightRef = useRef(false);
  const terminalCommandMountRecoveryKeyRef = useRef<string | null>(null);
  const refreshWorkflowStatus = useCallback(async () => {
    const clientIdentity = ensureClientIdentity();
    window.dispatchEvent(new Event("workflow-sync-status-refresh"));
    const recoveredCommands = await recoverCompletedTerminalWorkflowCommandsForTask({
      clearLocalDraft: screen.draftSync.clearLocalDraft,
      stopTracking: () => timer.stopTracking(),
      taskId: props.context.task.id,
      taskWorkArtifactId: currentWorkArtifact.id,
    });
    const commandJournalScan = await scanTerminalWorkflowCommandJournalForTask({
      authenticatedUserId: clientIdentity.authenticatedUserId ?? null,
      taskId: props.context.task.id,
      taskWorkArtifactId: currentWorkArtifact.id,
    });
    const recoveryDescriptor = selectedTerminalWorkflowCommandRecoveryDescriptor({
      classify: classifyCaseTerminalCommandRecovery,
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
      await refresh.invalidateCaseWorkflowSummary();
      await navigate({ to: "/" });
      return;
    }
    await refresh.refetchCaseContext();
  }, [
    currentWorkArtifact.id,
    navigate,
    props.context.task.id,
    refresh,
    retryTerminalCommandRecord,
    screen.draftSync.clearLocalDraft,
    classifyCaseTerminalCommandRecovery,
    timer,
  ]);
  const reconcileTerminalCommandJournalOnReturn = useCallback(async () => {
    if (terminalCommandRecoveryInFlightRef.current) {
      return;
    }
    const clientIdentity = ensureClientIdentity();
    const commandJournalScan = await scanTerminalWorkflowCommandJournalForTask({
      authenticatedUserId: clientIdentity.authenticatedUserId ?? null,
      taskId: props.context.task.id,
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
  }, [currentWorkArtifact.id, props.context.task.id, refreshWorkflowStatus]);

  useEffect(() => {
    const recoverOnReturn = () => {
      if (document.visibilityState === "hidden") {
        return;
      }
      void reconcileTerminalCommandJournalOnReturn();
    };
    const recoveryKey = `${props.context.task.id}:${currentWorkArtifact.id}`;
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
  }, [
    currentWorkArtifact.id,
    props.context.task.id,
    reconcileTerminalCommandJournalOnReturn,
  ]);

  useEffect(() => {
    const focusedHydrationCanWait =
      workflowEditorControlHasFocus() && !previousDraftConflictActiveRef.current;
    previousDraftConflictActiveRef.current = draftConflictActive;
    if (focusedHydrationCanWait) {
      return;
    }
    const snapshot = editorHydrationSnapshotRef.current;
    setManualSections((current) =>
      stableJsonEqual(current, snapshot.manualSections)
        ? current
        : snapshot.manualSections,
    );
    setPlanText((current) =>
      current === snapshot.planText ? current : snapshot.planText,
    );
    setChatRawText((current) =>
      current === snapshot.chatRawText ? current : snapshot.chatRawText,
    );
    setChatLookback((current) =>
      stableJsonEqual(current, snapshot.chatLookback)
        ? current
        : snapshot.chatLookback,
    );
    setChatSections((current) =>
      stableJsonEqual(current, snapshot.chatSections)
        ? current
        : snapshot.chatSections,
    );
    setUtilityQuestionnaire((current) =>
      stableJsonEqual(current, snapshot.utilityQuestionnaire)
        ? current
        : snapshot.utilityQuestionnaire,
    );
  }, [draftConflictActive, editorHydrationKey]);

  useEffect(() => {
    setPlanLockConfirmationStep(null);
    setPlanLockConfirmationSnapshot(null);
    setPlanLockConfirmationPending(false);
    terminalAction.reset();
  }, [
    props.context.task.id,
    currentStep,
    activeView,
    terminalAction.reset,
  ]);

  useEffect(() => {
    setWorkflowNotice(null);
    setWorkflowActionBlocker(null);
    setLocalSyncActionBlocker(null);
  }, [props.context.task.id]);

  const buildCaseFormJson = (overrides?: {
    manualSections?: SectionEntry[];
    rawText?: string;
    lookback?: ChatEhrLookback;
    sections?: SectionEntry[];
  }) =>
    buildAnesAFormJsonFromEditorState({
      rawFormJson: screen.raw.formJson,
      manualSections: overrides?.manualSections ?? manualSections,
      chatRawText: overrides?.rawText ?? chatRawText,
      chatLookback: overrides?.lookback ?? chatLookback,
      chatSections: overrides?.sections ?? chatSections,
    });

  const queueCurrentDraft = async (overrides?: Partial<DraftState>) => {
    if (!canEditActiveStepRef.current) {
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
      formJson: buildCaseFormJson(),
      questionnaireJson: buildAnesAQuestionnaireJsonFromEditorState({
        taskStep: currentStep,
        utilityQuestionnaire,
      }),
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

  const applyChatEhrParse = () => {
    if (!canEditActiveStepRef.current) {
      return;
    }
    const parsed = parseChatEhrMarkdown(chatRawText);
    const nextSections = CHART_REVIEW_SECTIONS.map((section) => ({
      key: section.key,
      label: section.label,
      entry: {
        value: parsed.sections[section.key] ?? "",
        explicit_blank: false,
      },
    }));
    setChatSections(nextSections);
    setValidation(emptyValidationFeedback());
    void queueCurrentDraft({
      formJson: buildCaseFormJson({ sections: nextSections }),
    });
    setChatRawModalMode(null);
    toast.success("ChatEHR draft auto-parsed.");
  };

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
    subsetWaitState === "waiting";
  const terminalCommandRecoveryDescriptor = useMemo(
    () =>
      selectedTerminalWorkflowCommandRecoveryDescriptor({
        classify: classifyCaseTerminalCommandRecovery,
        retry: retryTerminalCommandRecord,
        scan: terminalCommandJournal,
      }),
    [
      classifyCaseTerminalCommandRecovery,
      retryTerminalCommandRecord,
      terminalCommandJournal,
    ],
  );
  const workflowAvailabilityCommandMode: TerminalWorkflowCommandMode =
    activeView === "utility_questionnaire" || isNonSubsetAnesACorrection
      ? "final_submit"
      : "step_complete";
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
      reason: "plan_submission_blocked" | "questionnaire_submission_blocked",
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
  const latestFinalForm =
    (props.context.latest_final?.form_json as
      | Record<string, unknown>
      | undefined) ?? {};
  const draftFormJson = (screen.draft?.formJson ?? latestFinalForm) as Record<
    string,
    unknown
  >;
  const latestFinalChatPayload =
    (getFormJsonValue(latestFinalForm, "chat_ehr_chart_review") as
      | Record<string, unknown>
      | undefined) ?? undefined;
  const lockedChatLookback = normalizeChatEhrLookback(
    (latestFinalChatPayload?.lookback as Record<string, unknown> | undefined) ??
      ((
        props.context.case_artifact.chat_ehr_chart_review_structured as
          | Record<string, unknown>
          | undefined
      )?.lookback as Record<string, unknown> | undefined),
  );
  const lockedManualSections = normalizeSections(
    (getFormJsonValue(latestFinalForm, "manual_chart_review") as
      | Record<string, unknown>
      | undefined) ?? props.context.case_artifact.manual_chart_review,
  );
  const lockedChatSections = normalizeSections(
    latestFinalChatPayload ??
      props.context.case_artifact.chat_ehr_chart_review_structured,
  );
  const lockedChatRawText =
    typeof latestFinalChatPayload?.raw_text === "string" &&
    latestFinalChatPayload.raw_text.trim()
      ? latestFinalChatPayload.raw_text
      : props.context.case_artifact.chat_ehr_chart_review_raw_text;
  const lockedUtilityQuestionnaire = normalizeUtilityQuestionnaire(
    props.context.latest_final?.questionnaire_json ?? utilityQuestionnaire,
  );
  const finalPlanText = props.context.latest_final?.plan_text ?? planText;
  const modalRawText =
    chatRawModalMode === "view" ? lockedChatRawText : chatRawText;
  const initialPlanSnapshot =
    snapshotPlanValue(draftFormJson, "initial_plan_snapshot") ||
    snapshotPlanValue(latestFinalForm, "initial_plan_snapshot") ||
    (currentStep === "initial_plan" || currentStep === "chat_ehr_chart_review"
      ? planText
      : "");
  const updatedPlanSnapshot =
    snapshotPlanValue(draftFormJson, "updated_plan_snapshot") ||
    snapshotPlanValue(latestFinalForm, "updated_plan_snapshot") ||
    (currentStep === "updated_plan" || currentStep === "utility_questionnaire"
      ? planText
      : "") ||
    (currentStep === "submitted" && props.caseItem.subset_selected
      ? finalPlanText
      : "");
  const questionnairePlanText =
    updatedPlanSnapshot || finalPlanText || planText;
  const displayedEditablePlanDrawerExpanded =
    activeView === "manual_chart_review" || activeView === "updated_plan"
      ? uiState.editablePlanDrawerExpanded
      : false;
  const displayedReferencePlanDrawerExpanded =
    activeView === "utility_questionnaire"
      ? uiState.referencePlanDrawerExpanded
      : false;
  const adminReview = useWorkflowAdminReviewState({
    isAdminDetailsDrawerOpen: uiState.adminDetailsDrawerOpen,
    setAdminDetailsDrawerOpen: uiState.setAdminDetailsDrawerOpen,
    initialCorrectionPlan:
      props.context.latest_final?.plan_text ?? screen.draft?.planText ?? "",
    resetKey: props.context.task.id,
  });
  const participants = useCaseParticipants({
    caseId,
    caseOwnerUserId: props.caseItem.anes_a_user_id,
    isAdminView,
    onParticipantsChanged: refresh.refreshAssignmentConcernQueries,
  });
  const planDrawerLayout = usePlanDrawerLayoutPreferences("case-workflow");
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
      surface: "case-workflow",
      entityId: caseId,
      view: activeView,
    }),
    [activeView, caseId],
  );

  const planLockStepLabel = (workflowStep: "initial_plan" | "updated_plan") =>
    workflowStep === "initial_plan"
      ? "Manual Chart Review & Plan"
      : "Updated Anesthetic Plan";
  const requestInitialPlanLock = async (options?: TerminalRetryOptions) => {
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
        terminalCommandType: "ANES_A_INITIAL_PLAN_COMPLETE",
      })
    ) {
      return;
    }
    const missingLabels = resolvedSectionLabels(manualSections);
    if (missingLabels.length) {
      uiState.setEditablePlanDrawerExpanded(true);
      setValidation({
        message: `Complete or mark blank: ${missingLabels.join(", ")}`,
        items: missingLabels,
        sectionKeys: manualSections
          .filter((section) => !sectionIsResolved(section))
          .map((section) => section.key),
        controlKeys: [],
      });
      return;
    }
    if (!planText.trim()) {
      uiState.setEditablePlanDrawerExpanded(true);
      setValidation({
        message: "Anesthetic Plan",
        items: ["Anesthetic Plan"],
        sectionKeys: [],
        controlKeys: ["initial_plan"],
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
      formJson: buildCaseFormJson({ manualSections }),
      planText,
      taskId: props.context.task.id,
      taskStep: currentStep,
      terminalCommandId: options?.terminalCommandId,
      workflowStep: "initial_plan",
    });
    setPlanLockConfirmationStep("initial_plan");
  };
  const requestUpdatedPlanLock = async (options?: TerminalRetryOptions) => {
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
        terminalCommandType: "ANES_A_UPDATED_PLAN_COMPLETE",
      })
    ) {
      return;
    }
    if (!planText.trim()) {
      uiState.setEditablePlanDrawerExpanded(true);
      setValidation({
        message: "Updated Anesthetic Plan",
        items: ["Updated Anesthetic Plan"],
        sectionKeys: [],
        controlKeys: ["updated_plan"],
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
      formJson: buildCaseFormJson(),
      planText,
      taskId: props.context.task.id,
      taskStep: currentStep,
      terminalCommandId: options?.terminalCommandId,
      workflowStep: "updated_plan",
    });
    setPlanLockConfirmationStep("updated_plan");
  };
  const casePlanLockSnapshotIsCurrent = (
    snapshot: CasePlanLockConfirmationSnapshot | null,
    workflowStep: "initial_plan" | "updated_plan",
  ) => {
    if (!snapshot) {
      return false;
    }
    return (
      snapshot.workflowStep === workflowStep &&
      snapshot.taskId === props.context.task.id &&
      snapshot.artifactId === (currentWorkArtifact.id ?? null) &&
      snapshot.taskStep === currentStep &&
      snapshot.finalVersion === currentWorkArtifact.final_version &&
      snapshot.planText === planText &&
      jsonValuesMatch(
        snapshot.formJson,
        workflowStep === "initial_plan"
          ? buildCaseFormJson({ manualSections })
          : buildCaseFormJson(),
      )
    );
  };
  const confirmInitialPlanLock = async () => {
    if (!planLockConfirmationSnapshot) {
      await requestInitialPlanLock();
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
        terminalCommandType: "ANES_A_INITIAL_PLAN_COMPLETE",
      })
    ) {
      setPlanLockConfirmationStep(null);
      setPlanLockConfirmationSnapshot(null);
      terminalAction.end();
      return;
    }
    if (
      !casePlanLockSnapshotIsCurrent(
        planLockConfirmationSnapshot,
        "initial_plan",
      )
    ) {
      setPlanLockConfirmationStep(null);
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
        commandType: "ANES_A_INITIAL_PLAN_COMPLETE",
        draftSync: screen.draftSync,
        expectedDraftVersion: confirmedSnapshot.draftVersion,
        expectedFinalVersion: confirmedSnapshot.finalVersion,
        expectedTaskWorkArtifactId: confirmedSnapshot.artifactId,
        flushPendingTimerEvents: timer.flushPendingEvents,
        formJson: confirmedSnapshot.formJson,
        getTimerSnapshot: getCurrentTimerSnapshot,
        leaseIdentity: editAuthority.leaseIdentity!,
        mode: "step_complete",
        onCommandIdentityResolved: ({ commandId }) => {
          resolvedTerminalCommandId = commandId;
        },
        planText: confirmedSnapshot.planText,
        prepareTimerForTerminalAction: prepareTimerForCurrentTimingStep,
        resumeTrackingAfterFailure: () =>
          timer.resumeTrackingAfterTerminalSubmitFailure(),
        suspendTracking: () => timer.suspendTrackingForTerminalSubmit(),
        taskId: props.context.task.id,
      });
      setPlanLockConfirmationPending(false);
      setPlanLockConfirmationStep(null);
      setPlanLockConfirmationSnapshot(null);
      uiState.setEditablePlanDrawerExpanded(false);
      try {
        await refresh.refetchCaseContext();
        await navigateToCaseView("chat_ehr_chart_review", true, true);
      } catch (error) {
        console.error(
          "Workflow step completed, but refresh/navigation failed.",
          error,
        );
        setWorkflowNotice(
          "Manual Chart Review & Plan was completed, but the page could not refresh automatically. Reload the workflow to continue.",
        );
      }
    } catch (error) {
      setPlanLockConfirmationPending(false);
      setPlanLockConfirmationStep(null);
      setPlanLockConfirmationSnapshot(null);
      const blocker = workflowActionBlockerFromError(
        error,
        "Unable to complete the Manual Chart Review & Plan step. Try syncing again and retry.",
        {
          connectivity,
          refreshStatus: refreshWorkflowStatus,
          retry: async () => {
            setWorkflowActionBlocker(null);
            await retryHandlersRef.current.initialPlan?.({
              allowTerminalCommandRecovery: true,
              terminalCommandId: resolvedTerminalCommandId,
              terminalCommandType: "ANES_A_INITIAL_PLAN_COMPLETE",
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
  const confirmUpdatedPlanLock = async () => {
    if (!planLockConfirmationSnapshot) {
      await requestUpdatedPlanLock();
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
        terminalCommandType: "ANES_A_UPDATED_PLAN_COMPLETE",
      })
    ) {
      setPlanLockConfirmationStep(null);
      setPlanLockConfirmationSnapshot(null);
      terminalAction.end();
      return;
    }
    if (
      !casePlanLockSnapshotIsCurrent(
        planLockConfirmationSnapshot,
        "updated_plan",
      )
    ) {
      setPlanLockConfirmationStep(null);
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
        commandType: "ANES_A_UPDATED_PLAN_COMPLETE",
        draftSync: screen.draftSync,
        expectedDraftVersion: confirmedSnapshot.draftVersion,
        expectedFinalVersion: confirmedSnapshot.finalVersion,
        expectedTaskWorkArtifactId: confirmedSnapshot.artifactId,
        flushPendingTimerEvents: timer.flushPendingEvents,
        formJson: confirmedSnapshot.formJson,
        getTimerSnapshot: getCurrentTimerSnapshot,
        leaseIdentity: editAuthority.leaseIdentity!,
        mode: "step_complete",
        onCommandIdentityResolved: ({ commandId }) => {
          resolvedTerminalCommandId = commandId;
        },
        planText: confirmedSnapshot.planText,
        prepareTimerForTerminalAction: prepareTimerForCurrentTimingStep,
        resumeTrackingAfterFailure: () =>
          timer.resumeTrackingAfterTerminalSubmitFailure(),
        suspendTracking: () => timer.suspendTrackingForTerminalSubmit(),
        taskId: props.context.task.id,
      });
      setPlanLockConfirmationPending(false);
      setPlanLockConfirmationStep(null);
      setPlanLockConfirmationSnapshot(null);
      uiState.setEditablePlanDrawerExpanded(false);
      uiState.setReferencePlanDrawerExpanded(false);
      try {
        await refresh.refetchCaseContext();
        await navigateToCaseView("utility_questionnaire", true, true);
      } catch (error) {
        console.error(
          "Workflow step completed, but refresh/navigation failed.",
          error,
        );
        setWorkflowNotice(
          "Updated Anesthetic Plan was completed, but the page could not refresh automatically. Reload the workflow to continue.",
        );
      }
    } catch (error) {
      setPlanLockConfirmationPending(false);
      setPlanLockConfirmationStep(null);
      setPlanLockConfirmationSnapshot(null);
      const blocker = workflowActionBlockerFromError(
        error,
        "Unable to complete the Updated Anesthetic Plan step. Try syncing again and retry.",
        {
          connectivity,
          refreshStatus: refreshWorkflowStatus,
          retry: async () => {
            setWorkflowActionBlocker(null);
            await retryHandlersRef.current.updatedPlan?.({
              allowTerminalCommandRecovery: true,
              terminalCommandId: resolvedTerminalCommandId,
              terminalCommandType: "ANES_A_UPDATED_PLAN_COMPLETE",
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
  const submitNonSubsetAnesACorrection = async (
    options?: TerminalRetryOptions,
  ) => {
    if (
      !guardWorkflowProgression({
        ...options,
        commandMode: "final_submit",
        terminalCommandType: "TASK_SUBMIT",
      })
    ) {
      return;
    }
    const validationFeedback = validateChatEhrCompletion({
      chatRawText,
      chatSections,
      chatLookback,
    });
    if (validationFeedback.message) {
      setValidation(validationFeedback);
      return;
    }
    const missingManualLabels = resolvedSectionLabels(manualSections);
    if (missingManualLabels.length) {
      uiState.setEditablePlanDrawerExpanded(true);
      setValidation({
        message: `Complete or mark blank: ${missingManualLabels.join(", ")}`,
        items: missingManualLabels,
        sectionKeys: manualSections
          .filter((section) => !sectionIsResolved(section))
          .map((section) => section.key),
        controlKeys: [],
      });
      await navigateToCaseView("manual_chart_review");
      return;
    }
    if (!planText.trim()) {
      uiState.setEditablePlanDrawerExpanded(true);
      setValidation({
        message: "Anesthetic Plan",
        items: ["Anesthetic Plan"],
        sectionKeys: [],
        controlKeys: ["initial_plan"],
      });
      await navigateToCaseView("manual_chart_review");
      return;
    }
    if (!terminalAction.begin()) {
      return;
    }
    try {
      clearValidation();
      setWorkflowNotice(null);
      terminalAction.setPending(true);
      if (!editAuthority.leaseIdentity) {
        throw new Error("Task edit lease is not available.");
      }
      await submitWorkflowQuestionnaire({
        afterSubmit: async () => {
          uiState.clearEntityState();
          await refresh.invalidateCaseWorkflowGraph();
        },
        draft: screen.draft,
        draftSync: screen.draftSync,
        commandId: options?.terminalCommandId,
        formJson: buildCaseFormJson(),
        flushPendingTimerEvents: timer.flushPendingEvents,
        navigateHome: () => navigate({ to: "/" }),
        onSuccess: () => {
          toast.success("Correction submitted.");
        },
        planText,
        prepareTimerForSubmit: prepareTimerForCurrentTimingStep,
        questionnaireJson: {},
        resumeTrackingAfterSubmitFailure: () =>
          timer.resumeTrackingAfterTerminalSubmitFailure(),
        stopTracking: () => timer.stopTracking(),
        suspendTrackingForSubmit: () =>
          timer.suspendTrackingForTerminalSubmit({ finalizesWorkflow: true }),
        leaseIdentity: editAuthority.leaseIdentity,
        taskVersionState: {
          draftVersion: currentWorkArtifact.draft_version,
          finalVersion: currentWorkArtifact.final_version,
        },
        taskId: props.context.task.id,
        getTimerSnapshot: getCurrentTimerSnapshot,
      });
    } catch (error) {
      const blocker = workflowActionBlockerFromError(
        error,
        "Unable to submit the correction. Try syncing again and retry.",
        {
          connectivity,
          refreshStatus: refreshWorkflowStatus,
          retry: async () => {
            setWorkflowActionBlocker(null);
            await retryHandlersRef.current.questionnaire?.({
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
  const completeChatEhrChartReview = async (options?: TerminalRetryOptions) => {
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
    if (isNonSubsetAnesACorrection) {
      await submitNonSubsetAnesACorrection(options);
      return;
    }
    if (
      !guardWorkflowProgression({
        ...options,
        commandMode: "step_complete",
        terminalCommandType: "ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE",
      })
    ) {
      return;
    }
    const validationFeedback = validateChatEhrCompletion({
      chatRawText,
      chatSections,
      chatLookback,
    });
    if (validationFeedback.message) {
      setValidation(validationFeedback);
      return;
    }
    if (!terminalAction.begin()) {
      return;
    }
    try {
      clearValidation();
      setWorkflowNotice(null);
      terminalAction.setPending(true);
      setSubsetWaitState("waiting");
      if (!editAuthority.leaseIdentity) {
        throw new Error("Task edit lease is not available.");
      }
      const leaseIdentity = editAuthority.leaseIdentity;
      const response = await runTerminalWorkflowCommand<{
        draft_reset?: boolean | null;
        next_view?: string | null;
        subset_selected?: boolean | null;
      }>({
        commandId: options?.terminalCommandId,
        commandType: "ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE",
        draftSync: screen.draftSync,
        expectedFinalVersion: currentWorkArtifact.final_version,
        expectedTaskWorkArtifactId: currentWorkArtifact.id ?? null,
        formJson: buildCaseFormJson().chat_ehr_chart_review as Record<
          string,
          unknown
        >,
        getTimerSnapshot: getCurrentTimerSnapshot,
        leaseIdentity,
        mode: "step_complete",
        planText: "",
        prepareTimerForTerminalAction: prepareTimerForCurrentTimingStep,
        resumeTrackingAfterFailure: () =>
          timer.resumeTrackingAfterTerminalSubmitFailure(),
        stopTracking: () => timer.stopTracking(),
        suspendTracking: () => timer.suspendTrackingForTerminalSubmit(),
        taskId: props.context.task.id,
      });
      setSubsetWaitState(
        response.subset_selected === true ||
          response.subset_selected === false
          ? "idle"
          : "pending",
      );
      if (response.draft_reset === true) {
        setWorkflowNotice(
          currentStep === "updated_plan"
            ? "ChatEHR source data was updated. Your in-progress Updated Anesthetic Plan draft was preserved so you can continue editing it."
            : "Downstream draft content was reset because the ChatEHR source data changed. Subset selection remained fixed.",
        );
      }
      const nextView =
        typeof response.next_view === "string"
          ? (visibleAnesAWorkflowStep(response.next_view) ??
            response.next_view)
          : response.subset_selected === true
            ? "updated_plan"
            : "submitted";
      terminalAction.setPending(false);
      terminalAction.end();
      try {
        await refresh.refetchCaseContext();
        await navigateToCaseView(
          nextView as CaseWorkflowView,
          true,
          true,
        );
      } catch (error) {
        console.error(
          "Workflow step completed, but refresh/navigation failed.",
          error,
        );
        setWorkflowNotice(
          "ChatEHR Chart Review was completed, but the page could not refresh automatically. Reload the workflow to continue.",
        );
      }
    } catch (error) {
      setSubsetWaitState("idle");
      terminalAction.setPending(false);
      terminalAction.end();
      showWorkflowActionBlocker(
        workflowActionBlockerFromError(
          error,
          "Unable to complete the ChatEHR Chart Review step. Try syncing again and retry.",
          {
            connectivity,
            refreshStatus: refreshWorkflowStatus,
            retry: async () => {
              setWorkflowActionBlocker(null);
              await retryHandlersRef.current.chatEhrChartReview?.({
                allowTerminalCommandRecovery: true,
                terminalCommandId: options?.terminalCommandId,
                terminalCommandType: "ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE",
              });
            },
          },
        ),
      );
    }
  };
  const submitCaseQuestionnaire = async (options?: TerminalRetryOptions) => {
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
          await refresh.invalidateCaseWorkflowGraph();
        },
        draft: screen.draft,
        draftSync: screen.draftSync,
        commandId: options?.terminalCommandId,
        formJson: buildCaseFormJson(),
        flushPendingTimerEvents: timer.flushPendingEvents,
        navigateHome: () => navigate({ to: "/" }),
        onSuccess: () => {
          toast.success("Case submitted.");
        },
        planText,
        prepareTimerForSubmit: prepareTimerForCurrentTimingStep,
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
        taskId: props.context.task.id,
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
            await retryHandlersRef.current.questionnaire?.({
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
  retryHandlersRef.current.initialPlan = requestInitialPlanLock;
  retryHandlersRef.current.updatedPlan = requestUpdatedPlanLock;
  retryHandlersRef.current.chatEhrChartReview = completeChatEhrChartReview;
  retryHandlersRef.current.questionnaire = isNonSubsetAnesACorrection
    ? submitNonSubsetAnesACorrection
    : submitCaseQuestionnaire;
  const closeCaseOptions = () => {
    setCaseOptionsOpen(false);
    participants.setSelectedParticipantUserId("");
  };
  const helpSurfaceId: HelpSurfaceId =
    activeView === "manual_chart_review"
      ? "anes_a.manual_chart_review"
      : activeView === "chat_ehr_chart_review"
        ? "anes_a.chat_ehr_chart_review"
        : activeView === "updated_plan"
          ? "anes_a.updated_plan"
          : "anes_a.utility_questionnaire";
  const helpDrawerTitle = `Anes-A: ${activeStepDescriptor?.label ?? "Workflow"} Help`;
  const caseFooterContent =
    activeView === "manual_chart_review" ? (
      <AnesAPlanDrawerPresentation
        mode="initial_plan"
        value={canEditActiveStep ? planText : initialPlanSnapshot}
        expanded={displayedEditablePlanDrawerExpanded}
        editable={canEditActiveStep}
        invalid={validation.controlKeys.includes("initial_plan")}
        onToggle={() =>
          uiState.setEditablePlanDrawerExpanded((current) => !current)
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
        actionVisible={canEditActiveStep && !isRaterCorrection}
        actionDisabled={
          !workflowActionAvailability.available || planLockConfirmationPending
        }
        actionPending={planLockConfirmationPending}
        onAction={isRaterCorrection ? undefined : requestInitialPlanLock}
        validation={validation}
        heightRatio={planDrawerLayout.currentRatio}
        shortcutMaximized={planDrawerLayout.shortcutMaximized}
        onHeightRatioChange={planDrawerLayout.setCurrentRatio}
        onToggleHeightPreset={planDrawerLayout.togglePreset}
      />
    ) : activeView === "updated_plan" ? (
      <AnesAPlanDrawerPresentation
        mode="updated_plan"
        value={
          canEditActiveStep ? planText : updatedPlanSnapshot || finalPlanText
        }
        expanded={displayedEditablePlanDrawerExpanded}
        editable={canEditActiveStep}
        invalid={validation.controlKeys.includes("updated_plan")}
        onToggle={() =>
          uiState.setEditablePlanDrawerExpanded((current) => !current)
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
        actionVisible={canEditActiveStep && !isQuestionnaireAnesACorrection}
        actionDisabled={
          !workflowActionAvailability.available || planLockConfirmationPending
        }
        actionPending={planLockConfirmationPending}
        onAction={
          isQuestionnaireAnesACorrection ? undefined : requestUpdatedPlanLock
        }
        validation={validation}
        heightRatio={planDrawerLayout.currentRatio}
        shortcutMaximized={planDrawerLayout.shortcutMaximized}
        onHeightRatioChange={planDrawerLayout.setCurrentRatio}
        onToggleHeightPreset={planDrawerLayout.togglePreset}
      />
    ) : activeView === "utility_questionnaire" ? (
      <AnesAPlanDrawerPresentation
        key={`${props.context.task.id}-utility-reference-plan`}
        mode="updated_plan_reference"
        value={questionnairePlanText}
        expanded={displayedReferencePlanDrawerExpanded}
        onToggle={() =>
          uiState.setReferencePlanDrawerExpanded((current) => !current)
        }
        heightRatio={planDrawerLayout.currentRatio}
        shortcutMaximized={planDrawerLayout.shortcutMaximized}
        onHeightRatioChange={planDrawerLayout.setCurrentRatio}
        onToggleHeightPreset={planDrawerLayout.togglePreset}
      />
    ) : null;
  const subsetHeaderBadge = workflowSubsetHeaderBadge(
    props.caseItem.subset_selected,
  );
  const workflowCompactHeader = !isAdminView
    ? {
        title: buildCompactCaseLabel({
          caseDisplayName: props.caseItem.case_display_name,
          procedureDate: props.caseItem.procedure_date,
          surgicalSpecialty: props.caseItem.surgical_specialty,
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
          ((activeView === "manual_chart_review" ||
            activeView === "updated_plan") &&
            displayedEditablePlanDrawerExpanded) ||
          (activeView === "utility_questionnaire" &&
            displayedReferencePlanDrawerExpanded),
      }
    : undefined;
  const preserveFrozenTableMobileScroll =
    activeView === "updated_plan" ||
    activeView === "utility_questionnaire" ||
    activeView === "submitted";

  const modalContent = (
    <CaseWorkflowModals
      caseOptionsOpen={caseOptionsOpen}
      canEditActiveStep={canEditActiveStep}
      chatRawModalMode={chatRawModalMode}
      chatRawText={chatRawText}
      closeCaseOptions={closeCaseOptions}
      engage={engage}
      isAdminView={isAdminView}
      modalRawText={modalRawText}
      onApplyChatEhrParse={applyChatEhrParse}
      onChatRawModalClose={() => setChatRawModalMode(null)}
      onChatRawTextChange={(next) => {
        if (!canEditActiveStepRef.current) {
          return;
        }
        setChatRawText(next);
        clearValidation();
        void queueCurrentDraft({
          formJson: buildCaseFormJson({ rawText: next }),
        });
      }}
      onParticipantRemovalCancel={() => {
        participants.setParticipantRemovalTarget(null);
        participants.setParticipantRemovalReason("");
      }}
      onPromptModalClose={() => setPromptModalOpen(false)}
      participantHelpText={`Add the active ${STUDY_TERMINOLOGY.studyRaters} who have already seen this patient or participated in care. These anesthetists will be blocked from Anes-B/C/D evaluator matching.`}
      participants={participants}
      promptModalOpen={promptModalOpen}
      studyPromptText={studyPromptText}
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
      <CaseWorkflowPanels
        activeView={activeView}
        canEditActiveStep={canEditActiveStep}
        chatCompleteActionHelp={
          isNonSubsetAnesACorrection
            ? "Submission finalizes this correction. All corrected Anes-A content will no longer be editable."
            : undefined
        }
        chatCompleteActionLabel={
          isNonSubsetAnesACorrection ? "Submit Correction" : undefined
        }
        chatCompleteActionTestId={
          isNonSubsetAnesACorrection
            ? "submit-anes-a-non-subset-correction"
            : undefined
        }
        showChatCompleteAction={!isQuestionnaireAnesACorrection}
        chatLookback={chatLookback}
        chatRawText={chatRawText}
        chatSections={chatSections}
        currentStep={currentStep}
        engage={engage}
        finalPlanText={finalPlanText}
        initialPlanSnapshot={initialPlanSnapshot}
        lockedChatLookback={lockedChatLookback}
        lockedChatSections={lockedChatSections}
        lockedManualSections={lockedManualSections}
        lockedUtilityQuestionnaire={lockedUtilityQuestionnaire}
        manualSections={manualSections}
        onChatComplete={completeChatEhrChartReview}
        onChatLookbackChange={(next) => {
          if (!canEditActiveStep) {
            return;
          }
          setChatLookback(next);
          clearValidation();
          void queueCurrentDraft({
            formJson: buildCaseFormJson({ lookback: next }),
          });
        }}
        onChatRawOpen={() =>
          setChatRawModalMode(canEditActiveStep ? "edit" : "view")
        }
        onChatSectionsChange={(nextSections) => {
          if (!canEditActiveStep) {
            return;
          }
          setChatSections(nextSections);
          clearValidation();
          void queueCurrentDraft({
            formJson: buildCaseFormJson({ sections: nextSections }),
          });
        }}
        onInitialPlanComplete={confirmInitialPlanLock}
        onManualSectionsChange={(nextSections) => {
          if (!canEditActiveStep) {
            return;
          }
          setManualSections(nextSections);
          clearValidation();
          void queueCurrentDraft({
            formJson: buildCaseFormJson({ manualSections: nextSections }),
          });
        }}
        onPromptOpen={() => setPromptModalOpen(true)}
        onSubmitQuestionnaire={submitCaseQuestionnaire}
        onUpdatedPlanComplete={confirmUpdatedPlanLock}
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
        onViewChatRaw={() => setChatRawModalMode("view")}
        planText={planText}
        subsetSelected={Boolean(props.caseItem.subset_selected)}
        subsetWaitState={subsetWaitState}
        updatedPlanSnapshot={updatedPlanSnapshot}
        utilityQuestionnaire={utilityQuestionnaire}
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
            await createCorrection(props.context.task.id, {
              base_final_version:
                props.context.current_work_artifact.final_version,
              reason,
              supersedes_final_id: props.context.latest_final.id,
              plan_text: planText,
              form_json: props.context.latest_final.form_json,
              questionnaire_json: props.context.latest_final.questionnaire_json,
            });
            await refresh.invalidateCaseWorkflowSummary();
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
      tutorialSectionId="anes_a"
      tutorialStepId={
        activeView === "manual_chart_review"
          ? "anes_a_manual_chart_review"
          : activeView === "chat_ehr_chart_review"
            ? "anes_a_chat_ehr_chart_review"
            : activeView === "updated_plan"
              ? "anes_a_updated_plan"
              : "anes_a_utility_questionnaire"
      }
      title={helpDrawerTitle}
    />
  ) : null;

  return (
    <StudyAppTabScopeProvider
      enabled={!isAdminView}
      scopeId={`case:${caseId}:${activeView}`}
    >
      <WorkflowDataFocusProvider scope={workflowDataFocusScope}>
        <WorkflowDataFocusTabEntryPoint enabled={!isAdminView} />
        <WorkflowCoordinatorShell
          title={page.title}
          description={page.description}
          scrollResetKey={`${caseId}:${activeView}`}
          badges={[
            workflowTaskStatusHeaderBadge(props.context.task.status),
            ...(subsetHeaderBadge ? [subsetHeaderBadge] : []),
            syncBadgeForHeader,
            ...(isReadOnly ? ["Read-only"] : []),
          ]}
          badgePlacement={isAdminView ? "above-title" : "subtitle-inline"}
          breadcrumbs={page.breadcrumbs}
          headerActionsPlacement={!isAdminView ? "corner" : "inline"}
          headerActions={
            !isAdminView ? (
              <div className="inline-actions-row">
                <button
                  type="button"
                  className="ghost-button icon-button page-header-utility-button page-header-utility-icon-button"
                  data-testid="workflow-anesthetists-button"
                  aria-label="Anesthetists"
                  title="Manage anesthetists and staffing"
                  onClick={() => setCaseOptionsOpen(true)}
                >
                  <UsersCircleIcon />
                </button>
              </div>
            ) : null
          }
          stickyHeaderContent={
            <WorkflowStatusPanel
              steps={workflowSteps}
              activeStep={activeView}
              tutorialAnchorId="workflow-status-panel"
              variant="full"
              onStepSelect={(stepKey) => {
                setWorkflowNotice(null);
                void navigateToCaseView(stepKey as CaseWorkflowView);
              }}
            />
          }
          workflowCompactHeader={workflowCompactHeader}
          workflowHeaderControl={{
            mode: uiState.workflowHeaderMode,
            onModeChange: uiState.setWorkflowHeaderMode,
          }}
          preserveBoundedScrollOnMobile={preserveFrozenTableMobileScroll}
          footerContent={caseFooterContent}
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
            open: Boolean(planLockConfirmationStep),
            confirmLabel: planLockConfirmationSnapshot ? undefined : "Retry sync",
            confirmationPrompt: planLockConfirmationSnapshot ? undefined : null,
            message:
              !planLockConfirmationSnapshot
                ? PLAN_LOCK_DRAFT_SYNC_RETRY_MESSAGE
                : planLockConfirmationStep === "initial_plan"
                ? INITIAL_PLAN_LOCK_CONFIRMATION_MESSAGE
                : UPDATED_PLAN_LOCK_CONFIRMATION_MESSAGE,
            pending: planLockConfirmationPending,
            pendingConfirmLabel: planLockConfirmationSnapshot ? "Submitting..." : "Saving...",
            onCancel: () => {
              if (planLockConfirmationPending) {
                return;
              }
              setPlanLockConfirmationStep(null);
              setPlanLockConfirmationSnapshot(null);
            },
            onConfirm:
              planLockConfirmationStep === "initial_plan"
                ? confirmInitialPlanLock
                : confirmUpdatedPlanLock,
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
                    caseId,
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
