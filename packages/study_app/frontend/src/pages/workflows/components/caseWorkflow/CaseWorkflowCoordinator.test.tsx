import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createCorrection } from "../../../../api/admin";
import type { CaseSummary, TaskContextResponse } from "../../../../api/workflows";
import type { ValidationFeedback } from "../../../../components/common/PageScaffold";
import { CaseWorkflowCoordinator } from "./CaseWorkflowCoordinator";
import type {
  ChatEhrLookback,
  SectionEntry,
  UtilityQuestionnaire,
} from "../workflowTypes";
import {
  runTerminalWorkflowCommand,
  submitWorkflowQuestionnaire,
} from "../shared/workflowCoordinatorShared";

type WorkflowScreenFixture = {
  draft: WorkflowDraftFixture;
  draftSync: {
    clearLocalDraft: ReturnType<typeof vi.fn>;
    conflict: null;
    draftState: WorkflowDraftFixture | null;
    flushDraft: ReturnType<typeof vi.fn>;
  };
  raw: {
    chatLookback: ChatEhrLookback | null;
    chatRawText: string;
    chatSections: SectionEntry[];
    formJson: Record<string, unknown>;
    hasChatPayload: boolean;
    hasManualChartPayload: boolean;
    manualSections: SectionEntry[];
    questionnaireJson: Record<string, unknown>;
    utilityQuestionnaire: UtilityQuestionnaire;
  };
  display: {
    chatLookback: ChatEhrLookback | null;
    chatRawText: string;
    chatSections: SectionEntry[];
    manualSections: SectionEntry[];
    utilityQuestionnaire: UtilityQuestionnaire;
  };
  editor: {
    chatLookback: ChatEhrLookback | null;
    chatRawText: string;
    chatSections: SectionEntry[];
    manualSections: SectionEntry[];
    planText: string;
    utilityQuestionnaire: UtilityQuestionnaire;
  };
};

type WorkflowDraftFixture = {
  baseFinalVersion: number;
  draftVersion: number;
  formJson: Record<string, unknown>;
  planText: string;
  questionnaireJson: Record<string, unknown>;
};

const {
  adminSubmitCorrectionMock,
  clearValidationMock,
  caseWorkflowModalsPropsSpy,
  invalidateCaseWorkflowGraphMock,
  leaseIdentity,
  navigateMock,
  pageLayoutPropsSpy,
  releaseTaskMock,
  resolvedSectionLabelsMock,
  routeState,
  queueWorkflowDraftMock,
  screenState,
  timerMarkCurrentTimingStepMock,
  setValidationMock,
  timerStopTrackingMock,
  useWorkflowEditAuthorityMock,
  useTaskTimerMock,
  useWorkflowSyncStateMock,
  validateChatEhrCompletionMock,
} = vi.hoisted(() => {
  const buildEmptyUtilityQuestionnaire = (): UtilityQuestionnaire => ({
    clinical_impact: null,
    clinical_impact_rationale: { explicit_blank: false, value: "" },
    near_miss: null,
    near_miss_rationale: { explicit_blank: false, value: "" },
    sections: [],
  });
  const buildValidationFeedback = (
    overrides: Partial<ValidationFeedback> = {},
  ): ValidationFeedback => ({
    controlKeys: [],
    items: [],
    message: null,
    sectionKeys: [],
    ...overrides,
  });

  return {
    adminSubmitCorrectionMock: vi.fn(
      async (submitter: (payload: { reason: string; planText: string }) => Promise<void>) =>
        submitter({
          reason: "Admin correction reason",
          planText: "Admin corrected plan",
        }),
    ),
    clearValidationMock: vi.fn(),
    caseWorkflowModalsPropsSpy: vi.fn(),
    invalidateCaseWorkflowGraphMock: vi.fn(async () => undefined),
    leaseIdentity: {
      client_device_id: "device-test",
      client_session_id: "session-test",
      tab_instance_id: "tab-test",
      task_work_artifact_id: "artifact-a-1",
    },
    navigateMock: vi.fn().mockResolvedValue(undefined),
    pageLayoutPropsSpy: vi.fn(),
    releaseTaskMock: vi.fn(async () => undefined),
    resolvedSectionLabelsMock: vi.fn((): string[] => []),
    routeState: {
      caseId: "CASE-1",
      search: { view: "manual_chart_review" },
    },
    queueWorkflowDraftMock: vi.fn(async () => undefined),
    screenState: {
      draft: {
        baseFinalVersion: 0,
        draftVersion: 1,
        formJson: {},
        planText: "Plan text",
        questionnaireJson: {},
      },
      draftSync: {
        clearLocalDraft: vi.fn(async () => undefined),
        conflict: null,
        draftState: null,
        flushDraft: vi.fn(async () => ({ status: "clean" as const, draft: null })),
      },
      raw: {
        chatLookback: null,
        chatRawText: "",
        chatSections: [],
        formJson: {},
        hasChatPayload: true,
        hasManualChartPayload: true,
        manualSections: [],
        questionnaireJson: {},
        utilityQuestionnaire: buildEmptyUtilityQuestionnaire(),
      },
      display: {
        chatLookback: null,
        chatRawText: "",
        chatSections: [],
        manualSections: [],
        utilityQuestionnaire: buildEmptyUtilityQuestionnaire(),
      },
      editor: {
        chatLookback: null,
        chatRawText: "",
        chatSections: [],
        manualSections: [],
        planText: "Plan text",
        utilityQuestionnaire: buildEmptyUtilityQuestionnaire(),
      },
    } as WorkflowScreenFixture,
    setValidationMock: vi.fn(),
    timerMarkCurrentTimingStepMock: vi.fn(async () => undefined),
    timerStopTrackingMock: vi.fn(),
    useWorkflowEditAuthorityMock: vi.fn(),
    useWorkflowSyncStateMock: vi.fn(() => ({
      hasDraftConflict: false,
      pendingWork: null,
      pendingWorkScanComplete: true,
      syncBadge: "Server Synced",
      syncStatus: "Server Synced",
      unsavedChangesGuard: { isBlocked: false },
    })),
    useTaskTimerMock: vi.fn(() => ({
      isRunning: false,
      isSuspended: false,
      markCurrentTimingStep: timerMarkCurrentTimingStepMock,
      markQuestionnaireStarted: vi.fn(async () => undefined),
      pause: vi.fn(),
      rawElapsedSeconds: 0,
      resume: vi.fn(),
      resumeTrackingAfterTerminalSubmitFailure: vi.fn(),
      start: vi.fn(async () => undefined),
      stopTracking: timerStopTrackingMock,
      suspendTrackingForTerminalSubmit: vi.fn(),
      systemActiveSeconds: 0,
      touch: vi.fn(),
    })),
    validateChatEhrCompletionMock: vi.fn<() => ValidationFeedback>(() =>
      buildValidationFeedback(),
    ),
  };
});

vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => navigateMock,
  useParams: () => ({ caseId: routeState.caseId }),
  useSearch: () => routeState.search,
}));

vi.mock("../../../../api/workflows", async () => {
  const actual = await vi.importActual<object>("../../../../api/workflows");
  return actual;
});

vi.mock("../../../../api/admin", async () => {
  const actual = await vi.importActual<object>("../../../../api/admin");
  return {
    ...actual,
    createCorrection: vi.fn(async () => undefined),
    previewReleaseTask: vi.fn(async () => null),
    releaseTask: releaseTaskMock,
  };
});

vi.mock("../../../../components/SidebarPortal", () => ({
  SidebarPortal: (props: { children?: ReactNode }) => <>{props.children}</>,
}));

vi.mock("../../../../components/common/PageScaffold", () => ({
  PageLayout: (props: {
    title?: string;
    badges?: Array<string | { label: string; tone?: string }>;
    children?: ReactNode;
    headerActions?: ReactNode;
    headerActionsPlacement?: "inline" | "corner";
    stickyHeaderContent?: ReactNode;
    topStatusRail?: ReactNode;
    footerContent?: ReactNode;
    workflowHeaderControl?: {
      mode: "expanded" | "collapsed" | "expanded-by-user";
      onModeChange: (nextMode: "expanded" | "collapsed" | "expanded-by-user") => void;
    };
    workflowCompactHeader?: {
      title: string;
      badges?: Array<string | { label: string; tone?: string }>;
      forceCompact?: boolean;
      statusContent?: ReactNode;
    };
  }) => {
    pageLayoutPropsSpy(props);
    return (
      <section aria-label={props.title}>
        {props.topStatusRail}
        {props.headerActions}
        {props.stickyHeaderContent}
        {props.workflowCompactHeader?.statusContent}
        {props.children}
        {props.footerContent}
      </section>
    );
  },
  ValidationFeedback: () => null,
}));

vi.mock("../../../../components/common/ToastProvider", () => ({
  formatActionErrorToast: () => "action error",
  useToast: () => ({
    error: vi.fn(),
    info: vi.fn(),
    success: vi.fn(),
  }),
}));

vi.mock("../../../../components/help/HelpDrawer", () => ({
  HelpDrawer: () => null,
}));

vi.mock("../../../../appViewModeContext", () => ({
  useAppViewModeNavigation: () => ({
    clearPendingModeSwitch: vi.fn(),
  }),
}));

vi.mock("../../../../connectivityContext", () => ({
  useConnectivity: () => ({
    apiReachable: true,
    browserOnline: true,
    consecutiveFailures: 0,
    description: "Connected to the Study App server.",
    label: "Online",
    lastLatencyMs: 25,
    lastProbeAt: 1_795_000_000_000,
    lastSuccessfulProbeAt: 1_795_000_000_000,
    probe: vi.fn(),
    quality: "online",
    recentFailureCount: 0,
    recentProbeCount: 1,
    recentProbes: [],
    refresh: vi.fn(),
    serverReachable: true,
    status: "online",
  }),
}));

vi.mock("../../../../hooks/useTaskTimer", () => ({
  useTaskTimer: useTaskTimerMock,
}));

vi.mock("../../../../pageMetadata", () => ({
  caseWorkflowPageMetadata: () => ({
    title: "Anes-A Workflow",
    description: "Manual Chart Review",
    breadcrumbs: [],
  }),
}));

vi.mock("../../../../pageUtils", async () => {
  const actual = await vi.importActual<object>("../../../../pageUtils");
  return {
    ...actual,
    formatDateTimeLabel: () => "2030-03-15 08:00",
    humanizeTaskStatus: (value: string) => value,
  };
});

vi.mock("../../../../studyConfig", () => ({
  CHART_REVIEW_SECTIONS: [],
  parseChatEhrMarkdown: () => [],
}));

vi.mock("../../../../workflowRouting", () => ({
  buildWorkflowViewSearch: (search: Record<string, unknown>) => search,
}));

vi.mock("../../../../workflowViews", () => ({
  normalizeWorkflowView: (view: string | undefined) => view ?? "manual_chart_review",
}));

vi.mock("../../../../components/workflows/UnsavedChangesModal", () => ({
  UnsavedChangesModal: () => null,
}));

vi.mock("../../../../components/workflows/PlanLockConfirmationModal", () => ({
  PlanLockConfirmationModal: (props: {
    confirmLabel?: string;
    message: string;
    onCancel: () => void;
    onConfirm: () => void | Promise<void>;
    pending?: boolean;
    pendingConfirmLabel?: string;
  }) => (
    <div data-testid="plan-lock-confirmation-modal">
      <p>{props.message}</p>
      <button type="button" data-testid="plan-lock-confirm-no" onClick={props.onCancel}>
        No
      </button>
      <button type="button" data-testid="plan-lock-confirm-yes" onClick={() => void props.onConfirm()}>
        {props.pending && props.pendingConfirmLabel
          ? props.pendingConfirmLabel
          : props.confirmLabel ?? "Yes"}
      </button>
      {props.pending ? <span>Submitting</span> : null}
    </div>
  ),
}));

vi.mock("../AdminReviewDetailsDrawer", () => ({
  AdminReviewDetailsDrawer: (props: {
    onCreateCorrection?: () => void | Promise<void>;
  }) => (
    <button
      type="button"
      data-testid="case-admin-review-details-drawer"
      onClick={() => void props.onCreateCorrection?.()}
    >
      Admin Review
    </button>
  ),
}));

vi.mock("../AnestheticPlanDrawer", () => ({
  AnestheticPlanDrawer: (props: {
    actionLabel?: string;
    actionTestId?: string;
    editable?: boolean;
    expanded?: boolean;
    onAction?: () => void;
    onChange?: (value: string) => void;
    onToggle?: () => void;
    textareaTestId?: string;
    value?: string;
  }) => (
    <section>
      <button
        type="button"
        data-testid="case-plan-drawer-toggle"
        aria-expanded={props.expanded ? "true" : "false"}
        onClick={props.onToggle}
      >
        Toggle case drawer
      </button>
      {props.editable ? (
        <>
          <textarea
            data-testid={props.textareaTestId}
            value={props.value ?? ""}
            onChange={(event) => props.onChange?.(event.target.value)}
          />
          {props.actionLabel ? (
            <button type="button" data-testid={props.actionTestId} onClick={props.onAction}>
              {props.actionLabel}
            </button>
          ) : null}
        </>
      ) : null}
    </section>
  ),
}));

vi.mock("../ConflictResolutionModal", () => ({
  ConflictResolutionModal: () => null,
}));

vi.mock("../CaseInfoSummaryCard", () => ({
  CaseInfoSummaryCard: () => null,
}));

vi.mock("../TimerPanel", () => ({
  TimerPanel: () => null,
}));

vi.mock("../useTaskScreenState", () => ({
  useCaseWorkflowScreenState: () => screenState,
}));

vi.mock("../../../../studyTerminology", () => ({
  STUDY_TERMINOLOGY: { studyRaters: "raters" },
}));

vi.mock("../workflowValidation", () => ({
  actionErrorFeedback: () => ({ controlKeys: [], items: [], message: null, sectionKeys: [] }),
  resolvedSectionLabels: resolvedSectionLabelsMock,
  validateChatEhrCompletion: validateChatEhrCompletionMock,
  utilityValidationFeedback: () => ({ controlKeys: [], items: [], message: null, sectionKeys: [] }),
}));

vi.mock("../workflowTypes", () => ({
  emptyValidationFeedback: {
    controlKeys: [],
    items: [],
    message: null,
    sectionKeys: [],
  },
  normalizeChatEhrLookback: () => null,
  normalizeSections: () => [],
  normalizeUtilityQuestionnaire: (value: unknown) =>
    value ??
    {
      clinical_impact: null,
      clinical_impact_rationale: { explicit_blank: false, value: "" },
      near_miss: null,
      near_miss_rationale: { explicit_blank: false, value: "" },
      sections: [],
    },
  sectionIsResolved: () => false,
  snapshotPlanValue: () => "",
}));

vi.mock("../WorkflowStatusPanel", () => ({
  WorkflowStatusPanel: (props: { variant?: "full" | "compact" }) => (
    <div data-testid={`workflow-status-panel-${props.variant ?? "full"}`} />
  ),
}));

vi.mock("../shared/useWorkflowAdminReviewState", () => ({
  useWorkflowAdminReviewState: () => ({
    correctionPlan: "",
    correctionReason: "",
    isAdminDetailsDrawerOpen: false,
    setCorrectionPlan: vi.fn(),
    setCorrectionReason: vi.fn(),
    submitCorrection: adminSubmitCorrectionMock,
    toggleAdminDetailsDrawer: vi.fn(),
  }),
}));

vi.mock("../shared/useWorkflowCompactRailPanels", () => ({
  useWorkflowCompactRailPanels: () => undefined,
}));

vi.mock("../shared/useWorkflowEditAuthority", () => ({
  useWorkflowEditAuthority: useWorkflowEditAuthorityMock,
}));

vi.mock("../shared/useWorkflowSyncState", () => ({
  useWorkflowSyncState: useWorkflowSyncStateMock,
}));

vi.mock("../shared/useWorkflowValidationState", () => ({
  useWorkflowValidationState: () => ({
    clearValidation: clearValidationMock,
    setValidation: setValidationMock,
    validation: {
      controlKeys: [],
      items: [],
      message: null,
      sectionKeys: [],
    },
  }),
}));

vi.mock("../shared/useWorkflowViewNavigation", () => ({
  useWorkflowViewNavigation: () => ({
    goToView: vi.fn(async () => undefined),
  }),
}));

vi.mock("../shared/workflowCoordinatorShared", () => ({
  engageWorkflowTimer: vi.fn(async () => undefined),
  flushAndRequireWorkflowDurableSyncComplete: vi.fn(async () => undefined),
  getOrCreateTerminalWorkflowCommandId: vi.fn(() => "command-test"),
  isRetryableWorkflowDraftFlushBlockedError: (error: unknown) =>
    error instanceof Error && error.message === "blocked:failed",
  queueWorkflowDraft: queueWorkflowDraftMock,
  recoverCompletedTerminalWorkflowCommandsForTask: vi.fn(async () => []),
  selectedTerminalWorkflowCommandRecoveryDescriptor: vi.fn((options: {
    classify: (record: { status: string }) => unknown;
    retry: (record: { status: string }) => void | Promise<void>;
    scan?: { activeRecords?: Array<{ status: string }> } | null;
  }) => {
    const record =
      options.scan?.activeRecords?.find((candidate) => candidate.status === "not_found") ??
      null;
    if (!record) {
      return null;
    }
    return {
      canRefresh: true,
      canRetrySavedCommand: true,
      canSubmitCurrentVersion: false,
      commandId: "command-test",
      commandType: "TASK_PLAN_COMPLETE",
      projectionStatus: null,
      record,
      recoveryKind: options.classify(record),
      retry: () => options.retry(record),
    };
  }),
  runTerminalWorkflowCommand: vi.fn(async (options: {
    commandType: string;
    draftSync: { clearLocalDraft: () => Promise<void> };
    mode: "final_submit" | "release" | "step_complete" | "workflow_action";
    resumeTrackingAfterFailure: () => void;
    stopTracking?: () => void;
    suspendTracking: () => void;
  }) => {
    options.suspendTracking();
    if (options.mode === "final_submit" || options.mode === "release") {
      options.stopTracking?.();
    }
    if (options.mode !== "workflow_action") {
      await options.draftSync.clearLocalDraft();
    }
    return options.commandType === "ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE"
      ? { draft_reset: false, next_view: "updated_plan", subset_selected: true }
      : { status: "ok" };
  }),
  runTerminalWorkflowMutation: async (options: {
    draft?: { draftVersion: number } | null;
    draftSync: {
      clearLocalDraft: () => Promise<void>;
      draftState?: { draftVersion: number } | null;
      flushDraft: () => Promise<{ status: string; draft?: { draftVersion: number } | null }>;
    };
    flushTimerEvents?: () => Promise<void>;
    getTimerSnapshot: () => unknown;
    mode: "final_submit" | "step_complete";
    mutate: (payload: unknown) => Promise<unknown>;
    payload: (args: { baseFinalVersion: number; draftVersion: number; timerSnapshot: unknown }) => unknown;
    resumeTrackingAfterFailure: () => void;
    stopTracking?: () => void;
    suspendTracking: () => void;
    taskVersionState: { draftVersion: number; finalVersion: number };
  }) => {
    const flushResult = await options.draftSync.flushDraft();
    if (flushResult.status !== "clean" && flushResult.status !== "saved") {
      throw new Error(`blocked:${flushResult.status}`);
    }
    const draftVersion =
      flushResult.draft?.draftVersion ??
      options.draftSync.draftState?.draftVersion ??
      options.draft?.draftVersion ??
      options.taskVersionState.draftVersion;
    options.suspendTracking();
    try {
      await options.flushTimerEvents?.();
      const result = await options.mutate(
        options.payload({
          baseFinalVersion: options.taskVersionState.finalVersion,
          draftVersion,
          timerSnapshot: options.getTimerSnapshot(),
        }),
      );
      if (options.mode === "final_submit") {
        options.stopTracking?.();
      }
      await options.draftSync.clearLocalDraft();
      return result;
    } catch (error) {
      options.resumeTrackingAfterFailure();
      throw error;
    }
  },
  requireWorkflowCompletionDraftVersion: (options: {
    draft?: { draftVersion: number } | null;
    draftSync: { draftState?: { draftVersion: number } | null };
    flushResult: { status: string; draft?: { draftVersion: number } | null };
    taskVersionState: { draftVersion: number };
  }) => {
    if (options.flushResult.status !== "clean" && options.flushResult.status !== "saved") {
      throw new Error(`blocked:${options.flushResult.status}`);
    }
    return (
      options.flushResult.draft?.draftVersion ??
      options.draftSync.draftState?.draftVersion ??
      options.draft?.draftVersion ??
      options.taskVersionState.draftVersion
    );
  },
  submitWorkflowQuestionnaire: vi.fn(async () => undefined),
}));

vi.mock("../../../../sidebarShellContext", () => ({
  useSidebarShell: () => ({
    mode: "full",
    setCompactRailPanels: vi.fn(),
  }),
}));

vi.mock("../../../../tutorialGuidance", () => ({
  sectionForTaskRole: () => "anes-a",
}));

vi.mock("./CaseWorkflowModals", () => ({
  CaseWorkflowModals: (props: {
    canEditActiveStep: boolean;
    onApplyChatEhrParse: () => void;
    onChatRawTextChange: (next: string) => void;
  }) => {
    caseWorkflowModalsPropsSpy(props);
    return null;
  },
}));

vi.mock("./CaseWorkflowPanels", () => ({
  CaseWorkflowPanels: (props: {
    activeView?: string;
    chatCompleteActionLabel?: string;
    chatCompleteActionTestId?: string;
    onChatComplete?: () => void | Promise<void>;
    onSubmitQuestionnaire?: () => void | Promise<void>;
    onUtilityQuestionnaireChange?: (next: Record<string, unknown>) => void;
    showChatCompleteAction?: boolean;
  }) => (
    <>
      <div data-testid="case-workflow-active-view">{props.activeView}</div>
      {props.showChatCompleteAction !== false ? (
        <button
          type="button"
          data-testid={props.chatCompleteActionTestId ?? "chat-ehr-chart-review-complete"}
          onClick={() => void props.onChatComplete?.()}
        >
          {props.chatCompleteActionLabel ?? "Complete ChatEHR"}
        </button>
      ) : null}
      <button
        type="button"
        onClick={() =>
          props.onUtilityQuestionnaireChange?.({
            sections: [
              {
                key: "patient_info",
                rating: "Helpful",
                rationale: { value: "Useful summary", explicit_blank: false },
              },
            ],
            near_miss: false,
            near_miss_rationale: { value: "", explicit_blank: false },
            clinical_impact: null,
            clinical_impact_rationale: { value: "", explicit_blank: false },
          })
        }
      >
        Update Questionnaire
      </button>
      <button
        type="button"
        data-testid="submit-anes-a-questionnaire"
        onClick={() => void props.onSubmitQuestionnaire?.()}
      >
        Submit Questionnaire
      </button>
    </>
  ),
}));

vi.mock("./studyPrompt", () => ({
  formatDisplayedStudyPromptText: () => "Study prompt",
}));

vi.mock("./useCaseParticipants", () => ({
  useCaseParticipants: () => ({
    participantOptions: [],
    participantRemovalReason: "",
    participantRemovalTarget: null,
    selectedParticipantId: "",
    setParticipantRemovalReason: vi.fn(),
    setParticipantRemovalTarget: vi.fn(),
  }),
}));

vi.mock("./useCaseWorkflowRefresh", () => ({
  useCaseWorkflowRefresh: () => ({
    invalidateCaseWorkflowGraph: invalidateCaseWorkflowGraphMock,
    invalidateCaseWorkflowSummary: invalidateCaseWorkflowGraphMock,
    refetchCaseContext: vi.fn(async () => undefined),
    refetchCaseWorkflow: vi.fn(async () => undefined),
  }),
}));

vi.mock("../../../../terminology", () => ({
  getFormJsonValue: () => null,
  visibleAnesAWorkflowStep: () => "manual_chart_review",
}));

function buildCaseItem(): CaseSummary {
  return {
    anes_a_workflow_task_id: "TASK-A-1",
    anes_a_workflow_task_uuid: "00000000-0000-0000-0000-000000000010",
    anes_a_user_id: "11111111-1111-1111-1111-111111111111",
    assignment_block_id: null,
    block_id: null,
    accrual_block_id: null,
    case_display_name: "EB · 2030-03-15 · General Surgery",
    case_id: "CASE-1",
    case_uuid: "00000000-0000-0000-0000-000000000001",
    id: "CASE-1",
    index_accrued_at: "2030-03-14T08:00:00Z",
    patient_first_name: "Ellen",
    patient_last_name: "Baker",
    patient_mrn: "MRN-1",
    procedure_date: "2030-03-15",
    procedure_name: "Appendectomy",
    rater_service: "OR",
    status: "case_phase_1_active",
    subset_locked_at: null,
    subset_selected: true,
    surgical_specialty: "General Surgery",
  } as unknown as CaseSummary;
}

function buildContext(): TaskContextResponse {
  return {
    case_artifact: {
      chat_ehr_chart_review_raw_text: "",
      chat_ehr_chart_review_structured: { sections: [] },
      manual_chart_review: { sections: [] },
      study_prompt_text: "",
    },
    assignment_history: [],
    case: buildCaseItem(),
    current_work_artifact: {
      draft_version: 1,
      final_version: 0,
      id: "artifact-a-1",
      opened_at: null,
      questionnaire_started_at: null,
      raw_elapsed_seconds: 0,
      started_at: null,
      submitted_at: null,
      system_active_seconds: 0,
      task_step: "manual_chart_review",
      timer_state: "not_started",
      locked_at: null,
    },
    draft: null,
    final_history: [],
    assignment_concern: null,
    latest_final: null,
    task: {
      adjusted_active_seconds: 0,
      case_id: "CASE-1",
      case_uuid: "00000000-0000-0000-0000-000000000001",
      chat_ehr_chart_review_completed_at: null,
      draft_version: 1,
      due_at: null,
      final_version: 0,
      id: "TASK-A-1",
      initial_plan_active_seconds: 0,
      initial_plan_completed_at: null,
      initial_plan_raw_elapsed_seconds: 0,
      locked_at: null,
      manual_chart_review_completed_at: null,
      milestone_timings_json: {},
      opened_at: null,
      plan_completed_at: null,
      plan_completion_active_seconds: 0,
      plan_completion_raw_elapsed_seconds: 0,
      questionnaire_started_at: null,
      raw_elapsed_seconds: 0,
      role: "A",
      self_reported_inactive_seconds: 0,
      started_at: null,
      status: "task_in_progress",
      submitted_at: null,
      system_active_seconds: 0,
      task_id: "TASK-A-1",
      task_step: "manual_chart_review",
      task_uuid: "00000000-0000-0000-0000-000000000002",
      updated_plan_completed_at: null,
      assignee_user_id: "22222222-2222-2222-2222-222222222222",
    },
    workflow: {
      can_edit: true,
      is_admin_view: false,
      is_assignee: true,
      questionnaire_kind: "utility",
      reviewer_attestation_required: false,
      reviewer_eligibility_status: null,
      source_panels: ["manual_chart_review", "chat_ehr_chart_review"],
      steps: [
        {
          can_edit: true,
          can_view: true,
          is_complete: false,
          is_current: true,
          key: "manual_chart_review",
          label: "Manual Chart Review & Plan",
          workflow_step_id: "manual_chart_review",
          workstream_id: "workflow",
        },
      ],
    },
  } as unknown as TaskContextResponse;
}

function buildNonSubsetCorrectionCaseItem(): CaseSummary {
  return {
    ...buildCaseItem(),
    subset_selected: false,
  };
}

function buildNonSubsetCorrectionContext(): TaskContextResponse {
  const context = buildContext();
  context.current_work_artifact = {
    ...context.current_work_artifact!,
    task_step: "chat_ehr_chart_review",
    work_kind: "rater_correction",
  } as TaskContextResponse["current_work_artifact"];
  context.workflow.steps = [
    {
      can_edit: true,
      can_view: true,
      is_complete: false,
      is_current: false,
      key: "manual_chart_review",
      label: "Manual Chart Review & Plan",
      workflow_step_id: "manual_chart_review",
      workstream_id: "workflow",
    },
    {
      can_edit: true,
      can_view: true,
      is_complete: false,
      is_current: true,
      key: "chat_ehr_chart_review",
      label: "ChatEHR Chart Review",
      workflow_step_id: "chat_ehr_chart_review",
      workstream_id: "workflow",
    },
  ];
  return context;
}

function buildSubsetCorrectionContext(): TaskContextResponse {
  const context = buildContext();
  context.current_work_artifact = {
    ...context.current_work_artifact!,
    task_step: "utility_questionnaire",
    work_kind: "rater_correction",
  } as TaskContextResponse["current_work_artifact"];
  context.workflow.steps = [
    {
      can_edit: true,
      can_view: true,
      is_complete: true,
      is_current: false,
      key: "manual_chart_review",
      label: "Manual Chart Review & Plan",
      workflow_step_id: "manual_chart_review",
      workstream_id: "workflow",
    },
    {
      can_edit: true,
      can_view: true,
      is_complete: true,
      is_current: false,
      key: "chat_ehr_chart_review",
      label: "ChatEHR Chart Review",
      workflow_step_id: "chat_ehr_chart_review",
      workstream_id: "workflow",
    },
    {
      can_edit: true,
      can_view: true,
      is_complete: true,
      is_current: false,
      key: "updated_plan",
      label: "Updated Plan",
      workflow_step_id: "updated_plan",
      workstream_id: "workflow",
    },
    {
      can_edit: true,
      can_view: true,
      is_complete: false,
      is_current: true,
      key: "utility_questionnaire",
      label: "Questionnaire",
      workflow_step_id: "utility_questionnaire",
      workstream_id: "workflow",
    },
  ];
  return context;
}

function terminalTimeoutError() {
  return Object.assign(
    new Error("The workflow action did not finish within 30 seconds."),
    { name: "WorkflowTerminalActionTimeoutError" },
  );
}

function latestCaseWorkflowModalsProps() {
  const props = caseWorkflowModalsPropsSpy.mock.calls.slice(-1)[0]?.[0];
  if (!props) {
    throw new Error("CaseWorkflowModals was not rendered.");
  }
  return props as {
    canEditActiveStep: boolean;
    onApplyChatEhrParse: () => void;
    onChatRawTextChange: (next: string) => void;
  };
}

function mockLostEditAuthority() {
  useWorkflowEditAuthorityMock.mockReturnValue({
    buildTimerAuthority: vi.fn(() => ({
      interactionEnabled: false,
      leaseIdentity: null,
      trackingEnabled: false,
      wallClockEnabled: false,
    })),
    canEdit: false,
    canSyncDraft: false,
    canTakeOver: false,
    editBlockReason: "server_lease_pending",
    leaseIdentity: null,
    localLeaseStatus: "owned",
    serverLeaseError: null,
    serverLeaseStatus: "pending",
    takeOver: vi.fn(),
  });
}

function mockTaskTimerOnce(overrides: Partial<ReturnType<typeof useTaskTimerMock>> = {}) {
  useTaskTimerMock.mockImplementationOnce(() => ({
    isRunning: false,
    isSuspended: false,
    markCurrentTimingStep: timerMarkCurrentTimingStepMock,
    markQuestionnaireStarted: vi.fn(async () => undefined),
    pause: vi.fn(),
    rawElapsedSeconds: 0,
    resume: vi.fn(),
    resumeTrackingAfterTerminalSubmitFailure: vi.fn(),
    start: vi.fn(async () => undefined),
    stopTracking: timerStopTrackingMock,
    suspendTrackingForTerminalSubmit: vi.fn(),
    systemActiveSeconds: 0,
    touch: vi.fn(),
    ...overrides,
  }));
}

describe("CaseWorkflowCoordinator", () => {
  beforeEach(() => {
    clearValidationMock.mockClear();
    caseWorkflowModalsPropsSpy.mockClear();
    adminSubmitCorrectionMock.mockClear();
    adminSubmitCorrectionMock.mockImplementation(
      async (submitter: (payload: { reason: string; planText: string }) => Promise<void>) =>
        submitter({
          reason: "Admin correction reason",
          planText: "Admin corrected plan",
        }),
    );
    navigateMock.mockClear();
    pageLayoutPropsSpy.mockClear();
    queueWorkflowDraftMock.mockClear();
    vi.mocked(runTerminalWorkflowCommand).mockReset();
    vi.mocked(runTerminalWorkflowCommand).mockResolvedValue({
      draft_reset: false,
      next_view: "updated_plan",
      subset_selected: true,
    });
    vi.mocked(submitWorkflowQuestionnaire).mockReset();
    vi.mocked(submitWorkflowQuestionnaire).mockResolvedValue(undefined);
    vi.mocked(createCorrection).mockClear();
    invalidateCaseWorkflowGraphMock.mockClear();
    releaseTaskMock.mockClear();
    resolvedSectionLabelsMock.mockReset();
    resolvedSectionLabelsMock.mockReturnValue([]);
    routeState.caseId = "CASE-1";
    routeState.search = { view: "manual_chart_review" };
    screenState.draft = {
      baseFinalVersion: 0,
      draftVersion: 1,
      formJson: {},
      planText: "Plan text",
      questionnaireJson: {},
    };
    screenState.raw.chatLookback = null;
    screenState.raw.chatRawText = "";
    screenState.raw.chatSections = [];
    screenState.raw.formJson = {};
    screenState.raw.questionnaireJson = {};
    screenState.display.chatLookback = null;
    screenState.display.chatRawText = "";
    screenState.display.chatSections = [];
    screenState.display.manualSections = [];
    screenState.editor.chatLookback = null;
    screenState.editor.chatRawText = "";
    screenState.editor.chatSections = [];
    screenState.editor.manualSections = [];
    screenState.editor.planText = "Plan text";
    screenState.draftSync.conflict = null;
    screenState.draftSync.draftState = null;
    screenState.draftSync.flushDraft.mockReset();
    screenState.draftSync.flushDraft.mockResolvedValue({ status: "clean", draft: null });
    setValidationMock.mockClear();
    timerStopTrackingMock.mockReset();
    useWorkflowEditAuthorityMock.mockReset();
    useWorkflowSyncStateMock.mockClear();
    useWorkflowSyncStateMock.mockReturnValue({
      hasDraftConflict: false,
      pendingWork: null,
      pendingWorkScanComplete: true,
      syncBadge: "Server Synced",
      syncStatus: "Server Synced",
      unsavedChangesGuard: { isBlocked: false },
    });
    useWorkflowEditAuthorityMock.mockReturnValue({
      buildTimerAuthority: vi.fn((options: Record<string, boolean> = {}) => ({
        interactionEnabled: options.interactionEnabled ?? true,
        leaseIdentity,
        trackingEnabled: options.trackingEnabled ?? true,
        wallClockEnabled: options.wallClockEnabled ?? true,
      })),
      canEdit: true,
      canSyncDraft: true,
      canTakeOver: false,
      editBlockReason: null,
      leaseIdentity,
      localLeaseStatus: "owned",
      serverLeaseError: null,
      serverLeaseStatus: "owned",
      takeOver: vi.fn(),
    });
    useTaskTimerMock.mockClear();
    timerMarkCurrentTimingStepMock.mockClear();
    validateChatEhrCompletionMock.mockReset();
    validateChatEhrCompletionMock.mockReturnValue({
      controlKeys: [],
      items: [],
      message: null,
      sectionKeys: [],
    });
  });

  it("passes the active task and work artifact as the workflow sync scope", () => {
    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={buildContext()}
      />,
    );

    expect(useWorkflowSyncStateMock).toHaveBeenCalledWith(
      expect.objectContaining({
        syncScope: {
          taskId: "TASK-A-1",
          taskWorkArtifactId: "artifact-a-1",
        },
      }),
    );
  });

  it("starts Anes-A workflow headers expanded and compacts after opening the plan drawer", () => {
    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={buildContext()}
      />,
    );

    expect(pageLayoutPropsSpy.mock.calls.slice(-1)[0]?.[0]?.workflowCompactHeader).toMatchObject({
      title: "EB · 3/15 · General Surgery",
      badges: expect.arrayContaining([
        expect.objectContaining({ label: "Subset Case", tone: "locked" }),
      ]),
      forceCompact: false,
    });
    expect(pageLayoutPropsSpy.mock.calls.slice(-1)[0]?.[0]?.badges).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ label: "Subset Case", tone: "locked" }),
      ]),
    );
    expect(pageLayoutPropsSpy.mock.calls.slice(-1)[0]?.[0]?.headerActionsPlacement).toBe("corner");
    expect(screen.getByTestId("workflow-status-panel-compact")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("case-plan-drawer-toggle"));

    expect(pageLayoutPropsSpy.mock.calls.slice(-1)[0]?.[0]?.workflowCompactHeader).toMatchObject({
      title: "EB · 3/15 · General Surgery",
      forceCompact: true,
    });
  });

  it("passes explicit running timer state for a just-created Anes-A task", () => {
    const context = buildContext();
    context.current_work_artifact!.opened_at = "2030-03-15T08:00:00Z";
    context.current_work_artifact!.started_at = "2030-03-15T08:00:00Z";
    context.current_work_artifact!.timer_state = "running";
    context.current_work_artifact!.raw_elapsed_seconds = 0;
    context.current_work_artifact!.system_active_seconds = 0;

    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={context}
      />,
    );

    expect(useTaskTimerMock).toHaveBeenCalledWith(
      "TASK-A-1",
      0,
      0,
      expect.objectContaining({
        timerState: "running",
      }),
    );
  });

  it("marks the active Anes-A correction timing step when entering a running correction view", async () => {
    routeState.search = { view: "chat_ehr_chart_review" };
    mockTaskTimerOnce({ isRunning: true });

    render(
      <CaseWorkflowCoordinator
        caseItem={buildNonSubsetCorrectionCaseItem()}
        context={buildNonSubsetCorrectionContext()}
      />,
    );

    await waitFor(() => {
      expect(timerMarkCurrentTimingStepMock).toHaveBeenCalledTimes(1);
    });
  });

  it("keeps subset Anes-A correction tabs editable and timed without normal step completion actions", async () => {
    routeState.search = { view: "manual_chart_review" };
    mockTaskTimerOnce({ isRunning: true });
    const context = buildSubsetCorrectionContext();

    const { rerender } = render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={context}
      />,
    );

    expect(screen.queryByTestId("manual-chart-review-complete")).not.toBeInTheDocument();
    expect(useTaskTimerMock).toHaveBeenCalledWith(
      "TASK-A-1",
      0,
      0,
      expect.objectContaining({
        timingStepKey: "manual_chart_review",
        trackingEnabled: true,
      }),
    );
    await waitFor(() => {
      expect(timerMarkCurrentTimingStepMock).toHaveBeenCalledTimes(1);
    });

    routeState.search = { view: "chat_ehr_chart_review" };
    rerender(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={context}
      />,
    );
    expect(screen.queryByRole("button", { name: "Complete ChatEHR" })).not.toBeInTheDocument();
    expect(screen.queryByTestId("chat-ehr-chart-review-complete")).not.toBeInTheDocument();

    routeState.search = { view: "updated_plan" };
    rerender(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={context}
      />,
    );
    expect(screen.queryByTestId("updated-plan-complete")).not.toBeInTheDocument();
  });

  it("keeps timer and workflow actions read-only while the server edit lease is pending", () => {
    mockLostEditAuthority();

    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={buildContext()}
      />,
    );

    expect(screen.getByTestId("workflow-edit-session-lock-notice")).toHaveTextContent(
      "Editing paused: Study App cannot confirm this browser owns the edit session. Study App has not confirmed local workflow changes on the server.",
    );
    expect(useTaskTimerMock).toHaveBeenCalledWith(
      "TASK-A-1",
      0,
      0,
      expect.objectContaining({
        interactionEnabled: false,
        leaseIdentity: null,
        trackingEnabled: false,
        wallClockEnabled: false,
      }),
    );
    expect(latestCaseWorkflowModalsProps().canEditActiveStep).toBe(false);
  });

  it("guards raw ChatEHR modal draft changes after edit authority is lost", () => {
    mockLostEditAuthority();

    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={buildContext()}
      />,
    );

    latestCaseWorkflowModalsProps().onChatRawTextChange("Raw text after lease loss");

    expect(clearValidationMock).not.toHaveBeenCalled();
    expect(queueWorkflowDraftMock).not.toHaveBeenCalled();
  });

  it("guards ChatEHR auto-parse after edit authority is lost", () => {
    mockLostEditAuthority();
    screenState.editor.chatRawText = "Raw ChatEHR text";

    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={buildContext()}
      />,
    );

    latestCaseWorkflowModalsProps().onApplyChatEhrParse();

    expect(setValidationMock).not.toHaveBeenCalled();
    expect(queueWorkflowDraftMock).not.toHaveBeenCalled();
  });

  it("passes paused timer state for an old started Anes-A task", () => {
    const context = buildContext();
    context.current_work_artifact!.opened_at = "2030-03-15T08:00:00Z";
    context.current_work_artifact!.started_at = "2030-03-15T08:00:00Z";
    context.current_work_artifact!.timer_state = "paused";
    context.current_work_artifact!.raw_elapsed_seconds = 45;
    context.current_work_artifact!.system_active_seconds = 12;

    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={context}
      />,
    );

    expect(useTaskTimerMock).toHaveBeenCalledWith(
      "TASK-A-1",
      45,
      12,
      expect.objectContaining({
        timerState: "paused",
      }),
    );
  });

  it("preserves drawer and header state across remounts for the same case and isolates different case ids", () => {
    const { rerender, unmount } = render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={buildContext()}
      />,
    );

    fireEvent.click(screen.getByTestId("case-plan-drawer-toggle"));
    const setWorkflowHeaderMode =
      pageLayoutPropsSpy.mock.calls.slice(-1)[0]?.[0]?.workflowHeaderControl?.onModeChange;
    expect(typeof setWorkflowHeaderMode).toBe("function");
    setWorkflowHeaderMode?.("expanded-by-user");

    routeState.search = { view: "chat_ehr_chart_review" };
    rerender(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={buildContext()}
      />,
    );
    expect(screen.queryByTestId("case-plan-drawer-toggle")).toBeNull();

    routeState.search = { view: "manual_chart_review" };
    rerender(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={buildContext()}
      />,
    );
    expect(screen.getByTestId("case-plan-drawer-toggle")).toHaveAttribute("aria-expanded", "true");
    expect(pageLayoutPropsSpy.mock.calls.slice(-1)[0]?.[0]?.workflowHeaderControl?.mode).toBe(
      "expanded-by-user",
    );

    unmount();
    const sameCaseRemount = render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={buildContext()}
      />,
    );
    expect(screen.getByTestId("case-plan-drawer-toggle")).toHaveAttribute("aria-expanded", "true");
    sameCaseRemount.unmount();

    routeState.caseId = "CASE-2";
    render(
      <CaseWorkflowCoordinator
        caseItem={{ ...buildCaseItem(), case_id: "CASE-2", id: "CASE-2" }}
        context={buildContext()}
      />,
    );
    expect(screen.getByTestId("case-plan-drawer-toggle")).toHaveAttribute("aria-expanded", "false");
    expect(pageLayoutPropsSpy.mock.calls.slice(-1)[0]?.[0]?.workflowHeaderControl?.mode).toBe(
      "expanded-by-user",
    );
  });

  it("renders the anesthetists header action as an icon button with the existing accessible name", () => {
    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={buildContext()}
      />,
    );

    const button = screen.getByRole("button", { name: "Anesthetists" });
    expect(button).toHaveAttribute("data-testid", "workflow-anesthetists-button");
    expect(button.querySelector("svg")).not.toBeNull();
    expect(button).not.toHaveTextContent("Anesthetists");
    expect(pageLayoutPropsSpy.mock.calls.slice(-1)[0]?.[0]?.headerActionsPlacement).toBe("corner");
  });

  it("uses shared ChatEHR validation feedback before attempting completion", () => {
    routeState.search = { view: "chat_ehr_chart_review" };
    screenState.editor.chatLookback = {
      option: null,
      custom_end_date: "",
      custom_start_date: "",
    };
    screenState.editor.chatRawText = "";
    screenState.editor.chatSections = [];
    validateChatEhrCompletionMock.mockReturnValue({
      controlKeys: ["chat_lookback_option"],
      items: ["Time Lookback Period"],
      message: "Choose the ChatEHR time lookback period.",
      sectionKeys: [],
    });

    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={buildContext()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Complete ChatEHR" }));

    expect(validateChatEhrCompletionMock).toHaveBeenCalledWith({
      chatLookback: screenState.editor.chatLookback,
      chatRawText: "",
      chatSections: [],
    });
    expect(setValidationMock).toHaveBeenCalledWith({
      controlKeys: ["chat_lookback_option"],
      items: ["Time Lookback Period"],
      message: "Choose the ChatEHR time lookback period.",
      sectionKeys: [],
    });
    expect(vi.mocked(runTerminalWorkflowCommand)).not.toHaveBeenCalled();
  });

  it("submits non-subset Anes-A rater correction from ChatEHR with an empty questionnaire", async () => {
    routeState.search = { view: "chat_ehr_chart_review" };
    screenState.editor.planText = "Corrected non-subset Anes-A plan";

    render(
      <CaseWorkflowCoordinator
        caseItem={buildNonSubsetCorrectionCaseItem()}
        context={buildNonSubsetCorrectionContext()}
      />,
    );

    fireEvent.click(screen.getByTestId("submit-anes-a-non-subset-correction"));

    await waitFor(() => {
      expect(vi.mocked(submitWorkflowQuestionnaire)).toHaveBeenCalledTimes(1);
    });
    expect(vi.mocked(submitWorkflowQuestionnaire)).toHaveBeenCalledWith(
      expect.objectContaining({
        planText: "Corrected non-subset Anes-A plan",
        prepareTimerForSubmit: timerMarkCurrentTimingStepMock,
        questionnaireJson: {},
      }),
    );
    expect(vi.mocked(runTerminalWorkflowCommand)).not.toHaveBeenCalled();
  });

  it("passes the correction timing checkpoint to Anes-A ChatEHR completion", async () => {
    routeState.search = { view: "chat_ehr_chart_review" };

    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={buildNonSubsetCorrectionContext()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Complete ChatEHR" }));

    await waitFor(() => {
      expect(vi.mocked(runTerminalWorkflowCommand)).toHaveBeenCalledWith(
        expect.objectContaining({
          commandType: "ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE",
          prepareTimerForTerminalAction: timerMarkCurrentTimingStepMock,
        }),
      );
    });
  });

  it("blocks non-subset Anes-A rater correction submit when manual review content is incomplete", async () => {
    routeState.search = { view: "chat_ehr_chart_review" };
    screenState.editor.manualSections = [
      {
        key: "pmh",
        label: "Past Medical History",
        entry: { explicit_blank: false, value: "" },
      },
    ];
    resolvedSectionLabelsMock.mockReturnValue(["Past Medical History"]);

    render(
      <CaseWorkflowCoordinator
        caseItem={buildNonSubsetCorrectionCaseItem()}
        context={buildNonSubsetCorrectionContext()}
      />,
    );

    fireEvent.click(screen.getByTestId("submit-anes-a-non-subset-correction"));

    await waitFor(() => {
      expect(setValidationMock).toHaveBeenCalledWith({
        controlKeys: [],
        items: ["Past Medical History"],
        message: "Complete or mark blank: Past Medical History",
        sectionKeys: ["pmh"],
      });
    });
    expect(vi.mocked(submitWorkflowQuestionnaire)).not.toHaveBeenCalled();
    expect(vi.mocked(runTerminalWorkflowCommand)).not.toHaveBeenCalled();
  });

  it("sends current ChatEHR payload through the terminal command without draft pre-flush", async () => {
    routeState.search = { view: "chat_ehr_chart_review" };
    screenState.draftSync.draftState = {
      ...screenState.draft,
      draftVersion: 4,
    };
    screenState.draftSync.flushDraft.mockResolvedValueOnce({
      status: "saved",
      draft: {
        ...screenState.draft,
        draftVersion: 5,
      },
    });
    const context = buildContext();
    context.current_work_artifact!.final_version = 3;
    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={context}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Complete ChatEHR" }));

    await waitFor(() => {
      expect(vi.mocked(runTerminalWorkflowCommand)).toHaveBeenCalledWith(
        expect.objectContaining({
          commandType: "ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE",
          expectedFinalVersion: 3,
          taskId: "TASK-A-1",
        }),
      );
    });
    expect(screenState.draftSync.flushDraft).not.toHaveBeenCalled();
  });

  it("keeps the updated-plan confirmation modal open across autosave draft-version refresh", async () => {
    routeState.search = { view: "updated_plan" };
    const context = buildContext();
    context.current_work_artifact!.task_step = "updated_plan";
    context.workflow.steps = [
      {
        can_edit: true,
        can_view: true,
        is_complete: true,
        is_current: false,
        key: "manual_chart_review",
        label: "Manual Chart Review & Plan",
        workflow_step_id: "manual_chart_review",
        workstream_id: "workflow",
      },
      {
        can_edit: true,
        can_view: true,
        is_complete: false,
        is_current: true,
        key: "updated_plan",
        label: "Updated Anesthetic Plan",
        workflow_step_id: "updated_plan",
        workstream_id: "workflow",
      },
    ];
    screenState.draft = {
      ...screenState.draft,
      draftVersion: 1,
      planText: "Updated plan text",
    };
    screenState.editor.planText = "Updated plan text";

    const { rerender } = render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={context}
      />,
    );

    fireEvent.click(screen.getByTestId("updated-plan-complete"));

    expect(await screen.findByTestId("plan-lock-confirmation-modal")).toHaveTextContent(
      "Submitting your Updated Anesthetic Plan is final",
    );

    screenState.draft = {
      ...screenState.draft,
      draftVersion: 2,
    };
    context.current_work_artifact!.draft_version = 2;

    rerender(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={context}
      />,
    );

    await waitFor(() => {
      expect(screen.getByTestId("plan-lock-confirmation-modal")).toBeInTheDocument();
    });
    expect(vi.mocked(runTerminalWorkflowCommand)).not.toHaveBeenCalled();
  });

  it("opens initial plan confirmation even when transient draft sync would fail", async () => {
    screenState.draftSync.flushDraft.mockResolvedValueOnce({
      status: "failed",
      draft: screenState.draft,
      error: new Error("draft sync failed"),
    });

    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={buildContext()}
      />,
    );

    fireEvent.click(screen.getByTestId("manual-chart-review-complete"));

    expect(await screen.findByTestId("plan-lock-confirmation-modal")).toBeInTheDocument();
    expect(
      screen.queryByRole("dialog", {
        name: "Resolve Local Sync Before Submitting Plan",
      }),
    ).not.toBeInTheDocument();
    expect(screenState.draftSync.flushDraft).not.toHaveBeenCalled();
    expect(vi.mocked(runTerminalWorkflowCommand)).not.toHaveBeenCalled();
  });

  it("opens updated-plan confirmation even when transient draft sync would fail", async () => {
    routeState.search = { view: "updated_plan" };
    const context = buildContext();
    context.current_work_artifact!.task_step = "updated_plan";
    context.workflow.steps = [
      {
        can_edit: true,
        can_view: true,
        is_complete: true,
        is_current: false,
        key: "manual_chart_review",
        label: "Manual Chart Review & Plan",
        workflow_step_id: "manual_chart_review",
        workstream_id: "workflow",
      },
      {
        can_edit: true,
        can_view: true,
        is_complete: false,
        is_current: true,
        key: "updated_plan",
        label: "Updated Anesthetic Plan",
        workflow_step_id: "updated_plan",
        workstream_id: "workflow",
      },
    ];
    screenState.draft = {
      ...screenState.draft,
      planText: "Updated plan text",
    };
    screenState.editor.planText = "Updated plan text";
    screenState.draftSync.flushDraft.mockResolvedValueOnce({
      status: "failed",
      draft: screenState.draft,
      error: new Error("draft sync failed"),
    });

    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={context}
      />,
    );

    fireEvent.click(screen.getByTestId("updated-plan-complete"));

    expect(await screen.findByTestId("plan-lock-confirmation-modal")).toBeInTheDocument();
    expect(
      screen.queryByRole("dialog", {
        name: "Resolve Local Sync Before Submitting Plan",
      }),
    ).not.toBeInTheDocument();
    expect(screenState.draftSync.flushDraft).not.toHaveBeenCalled();
    expect(vi.mocked(runTerminalWorkflowCommand)).not.toHaveBeenCalled();
  });

  it("keeps a case plan-lock confirmation valid when only the draft version changes", async () => {
    const context = buildContext();
    const { rerender } = render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={context}
      />,
    );

    fireEvent.click(screen.getByTestId("manual-chart-review-complete"));
    expect(await screen.findByTestId("plan-lock-confirmation-modal")).toBeInTheDocument();

    screenState.draft = {
      ...screenState.draft,
      draftVersion: 2,
    };
    context.current_work_artifact!.draft_version = 2;
    rerender(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={context}
      />,
    );

    fireEvent.click(screen.getByTestId("plan-lock-confirm-yes"));

    expect(screenState.draftSync.flushDraft).not.toHaveBeenCalled();
    expect(vi.mocked(runTerminalWorkflowCommand)).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Confirmation expired")).not.toBeInTheDocument();
  });

  it("routes transient pending timer sync during Anes-A questionnaire submit to local sync recovery", async () => {
    const submitError = new Error("timer pending");
    submitError.name = "WorkflowPendingTimerSyncBlockedError";
    vi.mocked(submitWorkflowQuestionnaire).mockRejectedValueOnce(submitError);
    routeState.search = { view: "utility_questionnaire" };
    const context = buildContext();
    context.current_work_artifact!.task_step = "utility_questionnaire";
    context.workflow.steps = [
      {
        can_edit: true,
        can_view: true,
        is_complete: true,
        is_current: false,
        key: "manual_chart_review",
        label: "Manual Chart Review & Plan",
        workflow_step_id: "manual_chart_review",
        workstream_id: "workflow",
      },
      {
        can_edit: true,
        can_view: true,
        is_complete: false,
        is_current: true,
        key: "utility_questionnaire",
        label: "Utility Questionnaire",
        workflow_step_id: "utility_questionnaire",
        workstream_id: "workflow",
      },
    ];

    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={context}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Update Questionnaire" }));
    fireEvent.click(screen.getByTestId("submit-anes-a-questionnaire"));

    await waitFor(() => {
      expect(vi.mocked(submitWorkflowQuestionnaire)).toHaveBeenCalledTimes(1);
    });
    expect(
      screen.getByRole("dialog", {
        name: "Submission paused",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText("Timer sync is still pending")).toBeInTheDocument();
    expect(invalidateCaseWorkflowGraphMock).not.toHaveBeenCalled();
    expect(navigateMock).not.toHaveBeenCalled();
  });

  it("blocks Anes-A questionnaire submit when edit lease identity is missing", async () => {
    useWorkflowEditAuthorityMock.mockReturnValue({
      buildTimerAuthority: vi.fn((options: Record<string, boolean> = {}) => ({
        interactionEnabled: options.interactionEnabled ?? true,
        leaseIdentity: null,
        trackingEnabled: options.trackingEnabled ?? true,
        wallClockEnabled: options.wallClockEnabled ?? true,
      })),
      canEdit: true,
      canSyncDraft: true,
      canTakeOver: false,
      editBlockReason: null,
      leaseIdentity: null,
      localLeaseStatus: "owned",
      serverLeaseError: null,
      serverLeaseStatus: "owned",
      takeOver: vi.fn(),
    });
    routeState.search = { view: "utility_questionnaire" };
    const context = buildContext();
    context.current_work_artifact!.task_step = "utility_questionnaire";
    context.workflow.steps = [
      {
        can_edit: true,
        can_view: true,
        is_complete: true,
        is_current: false,
        key: "manual_chart_review",
        label: "Manual Chart Review & Plan",
        workflow_step_id: "manual_chart_review",
        workstream_id: "workflow",
      },
      {
        can_edit: true,
        can_view: true,
        is_complete: false,
        is_current: true,
        key: "utility_questionnaire",
        label: "Utility Questionnaire",
        workflow_step_id: "utility_questionnaire",
        workstream_id: "workflow",
      },
    ];

    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={context}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Update Questionnaire" }));
    fireEvent.click(screen.getByTestId("submit-anes-a-questionnaire"));

    await waitFor(() => {
      expect(screen.getByText("Workflow action did not complete")).toBeInTheDocument();
    });
    expect(screen.getByText("Task edit lease is not available.")).toBeInTheDocument();
    expect(submitWorkflowQuestionnaire).not.toHaveBeenCalled();
    expect(invalidateCaseWorkflowGraphMock).not.toHaveBeenCalled();
    expect(navigateMock).not.toHaveBeenCalled();
  });

  it.each([
    {
      name: "initial plan step complete",
      buildTestContext: () => buildContext(),
      failCommand: () => {
        vi.mocked(runTerminalWorkflowCommand).mockRejectedValueOnce(terminalTimeoutError());
      },
      trigger: async () => {
        fireEvent.click(screen.getByTestId("manual-chart-review-complete"));
        fireEvent.click(await screen.findByTestId("plan-lock-confirm-yes"));
      },
    },
    {
      name: "ChatEHR chart review complete",
      buildTestContext: () => {
        routeState.search = { view: "chat_ehr_chart_review" };
        return buildContext();
      },
      failCommand: () => {
        vi.mocked(runTerminalWorkflowCommand).mockRejectedValueOnce(terminalTimeoutError());
      },
      trigger: async () => {
        fireEvent.click(screen.getByRole("button", { name: "Complete ChatEHR" }));
      },
    },
    {
      name: "updated plan step complete",
      buildTestContext: () => {
        routeState.search = { view: "updated_plan" };
        const context = buildContext();
        context.current_work_artifact!.task_step = "updated_plan";
        context.workflow.steps = [
          {
            can_edit: true,
            can_view: true,
            is_complete: true,
            is_current: false,
            key: "manual_chart_review",
            label: "Manual Chart Review & Plan",
            workflow_step_id: "manual_chart_review",
            workstream_id: "workflow",
          },
          {
            can_edit: true,
            can_view: true,
            is_complete: true,
            is_current: false,
            key: "chat_ehr_chart_review",
            label: "ChatEHR Chart Review",
            workflow_step_id: "chat_ehr_chart_review",
            workstream_id: "workflow",
          },
          {
            can_edit: true,
            can_view: true,
            is_complete: false,
            is_current: true,
            key: "updated_plan",
            label: "Updated Anesthetic Plan",
            workflow_step_id: "updated_plan",
            workstream_id: "workflow",
          },
        ];
        screenState.draft = {
          ...screenState.draft,
          planText: "Updated plan text",
        };
        screenState.editor.planText = "Updated plan text";
        return context;
      },
      failCommand: () => {
        vi.mocked(runTerminalWorkflowCommand).mockRejectedValueOnce(terminalTimeoutError());
      },
      trigger: async () => {
        fireEvent.click(screen.getByTestId("updated-plan-complete"));
        fireEvent.click(await screen.findByTestId("plan-lock-confirm-yes"));
      },
    },
    {
      name: "utility questionnaire submit",
      buildTestContext: () => {
        routeState.search = { view: "utility_questionnaire" };
        const context = buildContext();
        context.current_work_artifact!.task_step = "utility_questionnaire";
        context.workflow.steps = [
          {
            can_edit: true,
            can_view: true,
            is_complete: true,
            is_current: false,
            key: "manual_chart_review",
            label: "Manual Chart Review & Plan",
            workflow_step_id: "manual_chart_review",
            workstream_id: "workflow",
          },
          {
            can_edit: true,
            can_view: true,
            is_complete: false,
            is_current: true,
            key: "utility_questionnaire",
            label: "Utility Questionnaire",
            workflow_step_id: "utility_questionnaire",
            workstream_id: "workflow",
          },
        ];
        return context;
      },
      failCommand: () => {
        vi.mocked(submitWorkflowQuestionnaire).mockRejectedValueOnce(terminalTimeoutError());
      },
      trigger: async () => {
        fireEvent.click(screen.getByRole("button", { name: "Update Questionnaire" }));
        fireEvent.click(screen.getByTestId("submit-anes-a-questionnaire"));
      },
    },
  ])(
    "routes case terminal failure path matrix surface: $name",
    async ({ buildTestContext, failCommand, trigger }) => {
      failCommand();
      render(
        <CaseWorkflowCoordinator
          caseItem={buildCaseItem()}
          context={buildTestContext()}
        />,
      );

      await trigger();

      expect(await screen.findByText("Study App did not respond in time")).toBeInTheDocument();
      expect(
        screen.getByText(/Study App has not confirmed local workflow changes on the server/),
      ).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Refresh status" })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
      expect(invalidateCaseWorkflowGraphMock).not.toHaveBeenCalled();
      expect(navigateMock).not.toHaveBeenCalled();
    },
  );

  it("retries Anes-A ChatEHR terminal timeouts from the blocker action", async () => {
    routeState.search = { view: "chat_ehr_chart_review" };
    vi.mocked(runTerminalWorkflowCommand)
      .mockRejectedValueOnce(terminalTimeoutError())
      .mockResolvedValueOnce({
        draft_reset: false,
        next_view: "updated_plan",
        subset_selected: true,
      });

    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={buildContext()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Complete ChatEHR" }));

    expect(await screen.findByText("Study App did not respond in time")).toBeInTheDocument();
    expect(vi.mocked(runTerminalWorkflowCommand)).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));

    await waitFor(() => {
      expect(vi.mocked(runTerminalWorkflowCommand)).toHaveBeenCalledTimes(2);
    });
  });

  it("ignores double-clicks while ChatEHR completion is already pending", async () => {
    routeState.search = { view: "chat_ehr_chart_review" };
    vi.mocked(runTerminalWorkflowCommand).mockImplementation(
      () =>
        new Promise((resolve) => {
          setTimeout(
            () =>
              resolve({
                draft_reset: false,
                next_view: "updated_plan",
                subset_selected: true,
              }),
            20,
          );
        }),
    );

    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={buildContext()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Complete ChatEHR" }));
    fireEvent.click(screen.getByRole("button", { name: "Complete ChatEHR" }));

    await waitFor(() => {
      expect(vi.mocked(runTerminalWorkflowCommand)).toHaveBeenCalledTimes(1);
    });
    expect(screenState.draftSync.flushDraft).not.toHaveBeenCalled();
  });

  it("blocks ChatEHR completion when an explicit draft conflict exists", async () => {
    routeState.search = { view: "chat_ehr_chart_review" };
    (screenState.draftSync as unknown as { conflict: unknown }).conflict = {
      localDraft: screenState.draft,
      serverDraft: {
        ...screenState.draft,
        draftVersion: 2,
        planText: "Server plan",
      },
    };

    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={buildContext()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Complete ChatEHR" }));

    expect(screenState.draftSync.flushDraft).not.toHaveBeenCalled();
    expect(vi.mocked(runTerminalWorkflowCommand)).not.toHaveBeenCalled();
  });

  it("queues an empty questionnaire payload before the utility questionnaire step activates", async () => {
    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={buildContext()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Update Questionnaire" }));

    await waitFor(() =>
      expect(queueWorkflowDraftMock).toHaveBeenCalledWith(
        expect.objectContaining({
          questionnaireJson: {},
        }),
      ),
    );
  });

  it("does not release primary workflow tasks through the secondary release contract", async () => {
    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={buildContext()}
      />,
    );

    expect(screen.queryByRole("button", { name: "Release Case Task" })).not.toBeInTheDocument();
    expect(releaseTaskMock).not.toHaveBeenCalled();
    expect(timerStopTrackingMock).not.toHaveBeenCalled();
    expect(invalidateCaseWorkflowGraphMock).not.toHaveBeenCalled();
  });

  it("sends the current artifact final version when creating an admin correction", async () => {
    const context = buildContext();
    context.workflow.is_admin_view = true;
    context.current_work_artifact!.final_version = 7;
    context.latest_final = {
      id: "final-a-1",
      final_version: 7,
      form_json: { manual_chart_review: { sections: [] } },
      lock_reason: "submitted",
      plan_text: "Prior final plan",
      questionnaire_json: { sections: [] },
      submitted_at: "2030-03-15T12:00:00Z",
      submitted_by_user_id: "11111111-1111-4111-8111-111111111111",
      supersedes_final_id: null,
      task_id: "TASK-A-1",
      task_uuid: "00000000-0000-0000-0000-000000000002",
      task_work_artifact_id: "artifact-a-1",
    };

    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={context}
      />,
    );

    fireEvent.click(screen.getByTestId("case-admin-review-details-drawer"));

    await waitFor(() => {
      expect(vi.mocked(createCorrection)).toHaveBeenCalledWith(
        "TASK-A-1",
        expect.objectContaining({
          base_final_version: 7,
          plan_text: "Admin corrected plan",
          reason: "Admin correction reason",
          supersedes_final_id: "final-a-1",
        }),
      );
    });
  });

  it("does not enable admin release impact from raw case workflow task fields without lifecycle authority", () => {
    const context = buildContext();
    context.workflow.is_admin_view = true;
    Object.assign(context.task as Record<string, unknown>, {
      role: "B",
      current_assignment_decision_id: "raw-assignment",
      current_work_artifact_id: "raw-artifact",
      assignee_user_id: "22222222-2222-2222-2222-222222222222",
    });

    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={context}
      />,
    );

    expect(screen.queryByTestId("case-admin-release-impact")).not.toBeInTheDocument();
  });

  it("does not enable admin release impact from case workflow lifecycle authority", () => {
    const context = buildContext();
    context.workflow.is_admin_view = true;
    Object.assign(context.task as Record<string, unknown>, {
      role: "B",
      lifecycle: {
        release_action: {
          kind: "enabled",
          assignee_user_id: "22222222-2222-2222-2222-222222222222",
          assignment_decision_id: "lifecycle-assignment",
          authority_key: "lifecycle-authority",
          task_id: "TASK-B-1",
          task_uuid: "lifecycle-task-uuid",
          task_work_artifact_id: "lifecycle-artifact",
          role: "B",
          reason: null,
          reason_code: null,
        },
        findings: [],
        finding_summary: {
          categories: [],
          primary_code: null,
          status: "none",
        },
      },
    });

    render(
      <CaseWorkflowCoordinator
        caseItem={buildCaseItem()}
        context={context}
      />,
    );

    expect(screen.queryByTestId("case-admin-release-impact")).not.toBeInTheDocument();
  });
});
