import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { useEffect, useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createCorrection } from "../../../../api/admin";
import type { TaskContextResponse } from "../../../../api/workflows";
import { TASK_TIMER_MOUNT_POLICIES } from "../../../../hooks/taskTimerPolicy";
import {
  runTerminalWorkflowCommand,
  submitWorkflowQuestionnaire,
} from "../shared/workflowCoordinatorShared";
import { TaskDetailCoordinator } from "./TaskDetailCoordinator";
import { RETROSPECTIVE_MANUAL_AND_CHAT_REVIEW_NOTE } from "./TaskSourceMaterialPanels";
import type { ReviewerTerminalCommandFailureRetryContext } from "./useReviewerDecisionFlow";

type ReviewerTerminalFailureReason =
  | "assignment_concern_response"
  | "reviewer_eligibility_decision";

type ReviewerTerminalFailureCallback = (
  error: unknown,
  fallbackMessage: string,
  reason: ReviewerTerminalFailureReason,
  retryContext?: ReviewerTerminalCommandFailureRetryContext,
) => void;

const {
  actionErrorFeedbackMock,
  adminSubmitCorrectionMock,
  clearValidationMock,
  invalidateTaskGraphMock,
  leaseIdentity,
  lockedScreenState,
  navigateMock,
  pageLayoutPropsSpy,
  releaseTaskMock,
  respondToAssignmentConcernMock,
  routeState,
  setValidationMock,
  submitReviewerEligibilityDecisionMock,
  timerFlushPendingEventsMock,
  timerStopTrackingMock,
  toastErrorMock,
  toastInfoMock,
  toastSuccessMock,
  useReviewerDecisionFlowMock,
  useTaskTimerMock,
  useWorkflowEditAuthorityMock,
  useWorkflowSyncStateMock,
  unlockedScreenState,
} = vi.hoisted(() => ({
  actionErrorFeedbackMock: vi.fn((_error: unknown, message: string) => ({
    controlKeys: [],
    items: [message],
    message,
    sectionKeys: [],
  })),
  adminSubmitCorrectionMock: vi.fn(
    async (submitter: (payload: { reason: string; planText: string }) => Promise<void>) =>
      submitter({
        reason: "Task admin correction reason",
        planText: "Task admin corrected plan",
      }),
  ),
  clearValidationMock: vi.fn(),
  invalidateTaskGraphMock: vi.fn(async () => undefined),
  leaseIdentity: {
    client_device_id: "device-test",
    client_session_id: "session-test",
    tab_instance_id: "tab-test",
    task_work_artifact_id: "artifact-b-1",
  },
  lockedScreenState: {
    draft: null,
    draftSync: {
      clearLocalDraft: vi.fn(async () => undefined),
      conflict: null,
      draftState: null,
      flushDraft: vi.fn<() => Promise<unknown>>(
        async () => ({ status: "clean" as const, draft: null }),
      ),
    },
    raw: {
      formJson: {},
      questionnaireJson: {},
    },
    display: {
      efficiencyQuestionnaire: {
        additional_manual_chart_review: null,
        reason: { explicit_blank: false, value: "" },
      },
      utilityQuestionnaire: {
        clinical_impact: null,
        clinical_impact_rationale: { explicit_blank: false, value: "" },
        near_miss: null,
        near_miss_rationale: { explicit_blank: false, value: "" },
        sections: [],
      },
    },
  },
  navigateMock: vi.fn().mockResolvedValue(undefined),
  pageLayoutPropsSpy: vi.fn(),
  releaseTaskMock: vi.fn(async () => undefined),
  respondToAssignmentConcernMock: vi.fn(async () => undefined),
  routeState: {
    search: { view: "plan" },
    taskId: "TASK-B-1",
  },
  setValidationMock: vi.fn(),
  submitReviewerEligibilityDecisionMock: vi.fn(
    async (
      _decision:
        | "attested_eligible"
        | "declined_prior_care"
        | "declined_insufficient_expertise",
      _reason?: string,
    ) => undefined,
  ),
  timerFlushPendingEventsMock: vi.fn(async () => undefined),
  timerStopTrackingMock: vi.fn(),
  toastErrorMock: vi.fn(),
  toastInfoMock: vi.fn(),
  toastSuccessMock: vi.fn(),
  useReviewerDecisionFlowMock: vi.fn(() => ({
    respondToAssignmentConcern: respondToAssignmentConcernMock,
    submitReviewerEligibilityDecision: submitReviewerEligibilityDecisionMock,
  })),
  useTaskTimerMock: vi.fn(() => ({
    flushPendingEvents: timerFlushPendingEventsMock,
    isRunning: false,
    isSuspended: false,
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
  useWorkflowEditAuthorityMock: vi.fn(),
  useWorkflowSyncStateMock: vi.fn(() => ({
    hasDraftConflict: false,
    pendingWork: null,
    pendingWorkScanComplete: true,
    syncBadge: null,
    syncStatus: "Server Synced",
    unsavedChangesGuard: { isBlocked: false },
  })),
  unlockedScreenState: {
    draft: {
      baseFinalVersion: 0,
      draftVersion: 1,
      formJson: {},
      planText: "Editable anesthetic plan",
      questionnaireJson: {},
    },
    draftSync: {
      clearLocalDraft: vi.fn(async () => undefined),
      conflict: null,
      draftState: null,
      flushDraft: vi.fn<() => Promise<unknown>>(
        async () => ({ status: "clean" as const, draft: null }),
      ),
    },
    raw: {
      formJson: {},
      questionnaireJson: {},
    },
    display: {
      efficiencyQuestionnaire: {
        additional_manual_chart_review: null,
        reason: { explicit_blank: false, value: "" },
      },
      utilityQuestionnaire: {
        clinical_impact: null,
        clinical_impact_rationale: { explicit_blank: false, value: "" },
        near_miss: null,
        near_miss_rationale: { explicit_blank: false, value: "" },
        sections: [],
      },
    },
  },
}));

let unlockContext: (() => void) | null = null;

vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => navigateMock,
  useParams: () => ({ taskId: routeState.taskId }),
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
  InlineHelpLabel: (props: { label: ReactNode }) => <span>{props.label}</span>,
  PageLayout: (props: {
    title?: string;
    badges?: Array<string | { label: string; tone?: string }>;
    children?: ReactNode;
    headerActions?: ReactNode;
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
  }) => (
    (() => {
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
    })()
  ),
  ValidationFeedback: () => null,
}));

vi.mock("../../../../components/common/Modal", () => ({
  Modal: (props: { title: string; children?: ReactNode }) => (
    <div aria-label={props.title} role="dialog">
      <h2>{props.title}</h2>
      {props.children}
    </div>
  ),
}));

vi.mock("../../../../components/common/ToastProvider", () => ({
  formatActionErrorToast: () => "action error",
  useToast: () => ({
    error: toastErrorMock,
    info: toastInfoMock,
    success: toastSuccessMock,
  }),
}));

vi.mock("../../../../components/help/HelpDrawer", () => ({
  HelpDrawer: () => null,
}));

vi.mock("../../../../components/workflows/PlanLockConfirmationModal", () => ({
  PlanLockConfirmationModal: (props: {
    confirmLabel?: string;
    onConfirm?: () => void | Promise<void>;
  }) => (
    <div>
      <button
        type="button"
        data-testid="confirm-task-plan-lock"
        onClick={() => void props.onConfirm?.()}
      >
        {props.confirmLabel ?? "Confirm plan lock"}
      </button>
    </div>
  ),
}));

vi.mock("../../../../components/workflows/UnsavedChangesModal", () => ({
  UnsavedChangesModal: () => null,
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
  taskPageMetadata: () => ({
    title: "Anes-B Task",
    description: "Reviewer workflow",
    breadcrumbs: [],
  }),
}));

vi.mock("../../../../pageUtils", async () => {
  const actual = await vi.importActual<object>("../../../../pageUtils");
  return {
    ...actual,
    formatDateTimeLabel: () => "2030-03-14 08:00",
    formatPatientName: (first: string, last: string) => `${first} ${last}`,
    humanizeCaseStatus: (value: string) => value,
    humanizeTaskStatus: (value: string) => value,
  };
});

vi.mock("../../../../workflowRouting", () => ({
  buildWorkflowViewSearch: (search: Record<string, unknown>) => search,
}));

vi.mock("../../../../workflowViews", () => ({
  normalizeWorkflowView: (view: string | undefined) => view ?? "plan",
}));

vi.mock("../../../../sidebarShellContext", () => ({
  useSidebarShell: () => ({
    mode: "full",
    setCompactRailPanels: vi.fn(),
  }),
}));

vi.mock("../../../../tutorialGuidance", () => ({
  sectionForTaskRole: () => "reviewer",
}));

vi.mock("../AdminReviewDetailsDrawer", () => ({
  AdminReviewDetailsDrawer: (props: {
    onCreateCorrection?: () => void | Promise<void>;
  }) => (
    <button
      type="button"
      data-testid="admin-review-details-drawer"
      onClick={() => void props.onCreateCorrection?.()}
    >
      Admin Review
    </button>
  ),
}));

vi.mock("../AnestheticPlanDrawer", () => ({
  AnestheticPlanDrawer: (props: {
    actionTestId?: string;
    editable?: boolean;
    expanded?: boolean;
    onAction?: () => void;
    onChange?: (value: string) => void;
    onToggle?: () => void;
    textareaTestId?: string;
    title: string;
    value?: string;
  }) => (
    <section>
      <h3>{props.title}</h3>
      <button
        type="button"
        data-testid="task-plan-drawer-toggle"
        aria-expanded={props.expanded ? "true" : "false"}
        onClick={props.onToggle}
      >
        Toggle task drawer
      </button>
      {props.editable ? (
        <>
          <textarea
            data-testid={props.textareaTestId}
            value={props.value ?? ""}
            onChange={(event) => props.onChange?.(event.target.value)}
          />
          <button
            type="button"
            data-testid={props.actionTestId}
            onClick={props.onAction}
          >
            Submit plan
          </button>
        </>
      ) : null}
    </section>
  ),
}));

vi.mock("../CaseInfoSummaryCard", () => ({
  CaseInfoSummaryCard: () => <div>Case Info</div>,
}));

vi.mock("../ConflictResolutionModal", () => ({
  ConflictResolutionModal: () => <div>Resolve the draft conflict first</div>,
}));

vi.mock("../ChartReviewComparisonTable", () => ({
  ChartReviewComparisonTable: () => null,
}));

vi.mock("../SectionEditor", () => ({
  SectionEditor: () => null,
}));

vi.mock("../TimerPanel", () => ({
  TimerPanel: () => null,
}));

vi.mock("../WorkflowStatusPanel", () => ({
  WorkflowStatusPanel: (props: { variant?: "full" | "compact" }) => (
    <div data-testid={`workflow-status-panel-${props.variant ?? "full"}`} />
  ),
}));

vi.mock("../useTaskScreenState", () => ({
  useTaskDetailScreenState: (context: TaskContextResponse) =>
    context.workflow.can_edit ? unlockedScreenState : lockedScreenState,
}));

vi.mock("../workflowValidation", () => ({
  actionErrorFeedback: actionErrorFeedbackMock,
  efficiencyValidationFeedback: () => ({ controlKeys: [], items: [], message: null, sectionKeys: [] }),
  resolvedSectionLabels: () => [],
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
  normalizeEfficiencyQuestionnaire: (value: unknown) =>
    value ?? { additional_manual_chart_review: null, reason: { explicit_blank: false, value: "" } },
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
  queueWorkflowDraft: vi.fn(async () => undefined),
  recoverCompletedTerminalWorkflowCommandsForTask: vi.fn(async () => []),
  selectedTerminalWorkflowCommandRecoveryDescriptor: vi.fn((options: {
    canRetry?: (record: { status: string }) => boolean;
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
    const retryAllowed = options.canRetry?.(record) ?? true;
    return {
      canRefresh: true,
      canRetrySavedCommand: retryAllowed,
      canSubmitCurrentVersion: false,
      commandId: "command-test",
      commandType: "TASK_PLAN_COMPLETE",
      projectionStatus: null,
      record,
      recoveryKind: options.classify(record),
      retry: retryAllowed ? () => options.retry(record) : undefined,
    };
  }),
  runTerminalWorkflowCommand: vi.fn(async (options: {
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
    return { status: "ok" };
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

vi.mock("./TaskDetailPanels", () => ({
  TaskDetailPanels: (props: {
    onSubmitEfficiencyQuestionnaire?: () => Promise<void>;
    onSubmitUtilityQuestionnaire?: () => Promise<void>;
  }) => (
    <>
      <button
        type="button"
        data-testid="submit-efficiency-questionnaire"
        onClick={() => void props.onSubmitEfficiencyQuestionnaire?.()}
      >
        Submit Efficiency
      </button>
      <button
        type="button"
        data-testid="submit-utility-questionnaire"
        onClick={() => void props.onSubmitUtilityQuestionnaire?.()}
      >
        Submit Utility
      </button>
    </>
  ),
}));

vi.mock("./TaskDetailModals", () => ({
  TaskDetailModals: (props: {
    onShowSkip?: () => void;
    onReturnHome?: () => void;
    reviewerActionAvailability?: { available: boolean };
    reviewerActionBlockerMessage?: string | null;
    onSkipReasonChange?: (value: string) => void;
    onSubmitEligibilityReview?: () => void;
    reviewerAttestationRequired?: boolean;
    skipDialogOpen?: boolean;
  }) => {
    const reviewerActionDisabled = props.reviewerActionAvailability?.available === false;
    return (
      <>
        {props.reviewerAttestationRequired && !props.skipDialogOpen ? (
          <div aria-label="Eligibility Review Required" role="dialog">
            {props.reviewerActionBlockerMessage ? (
              <div>{props.reviewerActionBlockerMessage}</div>
            ) : null}
            <button
              type="button"
              data-testid="review-attestation-skip"
              disabled={reviewerActionDisabled}
              onClick={() => props.onShowSkip?.()}
            >
              Skip Case
            </button>
            <button
              type="button"
              data-testid="review-attestation-continue"
              disabled={reviewerActionDisabled}
              onClick={() => props.onSubmitEligibilityReview?.()}
            >
              Continue
            </button>
            <button
              type="button"
              data-testid="review-attestation-dashboard"
              onClick={() => props.onReturnHome?.()}
            >
              Task Dashboard
            </button>
          </div>
        ) : null}
        {props.skipDialogOpen ? (
          <div aria-label="Skip Case" role="dialog">
            {props.reviewerActionBlockerMessage ? (
              <div>{props.reviewerActionBlockerMessage}</div>
            ) : null}
            <textarea
              data-testid="skip-case-reason"
              onChange={(event) => props.onSkipReasonChange?.(event.target.value)}
            />
            <button
              type="button"
              data-testid="confirm-skip-case"
              disabled={reviewerActionDisabled}
            >
              Confirm Skip
            </button>
          </div>
        ) : null}
      </>
    );
  },
}));

vi.mock("./useReviewerDecisionFlow", () => ({
  useReviewerDecisionFlow: useReviewerDecisionFlowMock,
}));

vi.mock("./useTaskDetailRefresh", () => ({
  useTaskDetailRefresh: () => ({
    invalidateTaskGraph: invalidateTaskGraphMock,
    invalidateTaskSummary: vi.fn(async () => undefined),
    refetchTaskContext: vi.fn(async () => undefined),
  }),
}));

function buildContext(overrides?: {
  assignmentConcern?: TaskContextResponse["assignment_concern"];
  canEdit?: boolean;
  questionnaireKind?: "efficiency" | "utility";
  reviewerAttestationRequired?: boolean;
  reviewerEligibilityStatus?: "pending" | "attested_eligible" | null;
  taskRole?: "B" | "C" | "D";
  taskStep?: string;
}): TaskContextResponse {
  const assignmentConcern = overrides?.assignmentConcern ?? null;
  const canEdit = overrides?.canEdit ?? false;
  const questionnaireKind = overrides?.questionnaireKind ?? "utility";
  const reviewerAttestationRequired = overrides?.reviewerAttestationRequired ?? false;
  const reviewerEligibilityStatus = overrides?.reviewerEligibilityStatus ?? null;
  const taskRole = overrides?.taskRole ?? "B";
  const taskId = `TASK-${taskRole}-1`;
  const taskStep = overrides?.taskStep ?? "task_started";
  const currentWorkflowView =
    taskStep === "efficiency_questionnaire" || taskStep === "utility_questionnaire"
      ? taskStep
      : "plan";

  return {
    case_artifact: {
      chat_ehr_chart_review_raw_text: "",
      chat_ehr_chart_review_structured: { sections: [] },
      manual_chart_review: { sections: [] },
      study_prompt_text: "",
    },
    assignment_history: [],
    case: {
      anes_a_workflow_task_id: null,
      anes_a_workflow_task_uuid: null,
      anes_a_user_id: "11111111-1111-1111-1111-111111111111",
      assignment_block_id: null,
      block_id: null,
      accrual_block_id: null,
      case_display_name: "Case 1",
      case_id: "CASE-1",
      case_uuid: "00000000-0000-0000-0000-000000000001",
      id: "CASE-1",
      index_accrued_at: "2030-03-14T08:00:00Z",
      patient_first_name: "Jane",
      patient_last_name: "Doe",
      patient_mrn: "MRN-1",
      procedure_date: "2030-03-15",
      procedure_name: "Appendectomy",
      rater_service: "OR",
      status: "subset_selected",
      subset_locked_at: null,
      subset_selected: true,
      surgical_specialty: "General Surgery",
    },
    current_work_artifact: {
      draft_version: canEdit ? 1 : 0,
      final_version: 0,
      id: "artifact-b-1",
      opened_at: null,
      questionnaire_started_at: null,
      raw_elapsed_seconds: 0,
      started_at: null,
      submitted_at: null,
      system_active_seconds: 0,
      task_step: taskStep,
      timer_state: "not_started",
      locked_at: null,
    },
    draft: null,
    final_history: [],
    assignment_concern: assignmentConcern,
    latest_final: null,
    task: {
      adjusted_active_seconds: 0,
      case_id: "CASE-1",
      case_uuid: "00000000-0000-0000-0000-000000000001",
      chat_ehr_chart_review_completed_at: null,
      current_assignment_decision_id: "33333333-3333-4333-8333-333333333333",
      current_work_artifact_id: "44444444-4444-4444-8444-444444444444",
      draft_version: canEdit ? 1 : 0,
      due_at: null,
      final_version: 0,
      id: taskId,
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
      role: taskRole,
      self_reported_inactive_seconds: 0,
      started_at: null,
      status: canEdit ? "task_in_progress" : "task_assigned",
      submitted_at: null,
      system_active_seconds: 0,
      timer_state: "not_started",
      task_id: taskId,
      task_step: taskStep,
      task_uuid: "00000000-0000-0000-0000-000000000002",
      updated_plan_completed_at: null,
      assignee_user_id: "22222222-2222-2222-2222-222222222222",
    },
    workflow: {
      can_edit: canEdit,
      is_admin_view: false,
      is_assignee: true,
      questionnaire_kind: questionnaireKind,
      reviewer_attestation_required: reviewerAttestationRequired,
      reviewer_eligibility_status: reviewerEligibilityStatus,
      source_panels: ["manual_chart_review", "chat_ehr_chart_review"],
      steps: [
        {
          can_edit: canEdit,
          can_view: true,
          is_complete: currentWorkflowView !== "plan",
          is_current: currentWorkflowView === "plan",
          key: "plan",
          label: "Anesthetic Plan",
          workflow_step_id: "plan",
          workstream_id: "review",
        },
        {
          can_edit: canEdit,
          can_view: true,
          is_complete: false,
          is_current: currentWorkflowView === `${questionnaireKind}_questionnaire`,
          key: `${questionnaireKind}_questionnaire`,
          label: questionnaireKind === "efficiency" ? "Efficiency Questionnaire" : "Utility Questionnaire",
          workflow_step_id: `${questionnaireKind}_questionnaire`,
          workstream_id: "review",
        },
      ],
    },
  } as unknown as TaskContextResponse;
}

function Harness() {
  const [context, setContext] = useState(
    buildContext({
      canEdit: false,
      reviewerAttestationRequired: true,
      reviewerEligibilityStatus: "pending",
    }),
  );

  useEffect(() => {
    unlockContext = () =>
      setContext(
        buildContext({
          canEdit: true,
          reviewerAttestationRequired: false,
          reviewerEligibilityStatus: "attested_eligible",
        }),
      );
    return () => {
      unlockContext = null;
    };
  }, []);

  return <TaskDetailCoordinator context={context} />;
}

function terminalTimeoutError() {
  return Object.assign(
    new Error("The workflow action did not finish within 30 seconds."),
    { name: "WorkflowTerminalActionTimeoutError" },
  );
}

describe("TaskDetailCoordinator", () => {
  beforeEach(() => {
    actionErrorFeedbackMock.mockClear();
    adminSubmitCorrectionMock.mockClear();
    adminSubmitCorrectionMock.mockImplementation(
      async (submitter: (payload: { reason: string; planText: string }) => Promise<void>) =>
        submitter({
          reason: "Task admin correction reason",
          planText: "Task admin corrected plan",
        }),
    );
    clearValidationMock.mockClear();
    vi.mocked(createCorrection).mockClear();
    vi.mocked(runTerminalWorkflowCommand).mockReset();
    vi.mocked(runTerminalWorkflowCommand).mockResolvedValue({ status: "ok" });
    vi.mocked(submitWorkflowQuestionnaire).mockReset();
    vi.mocked(submitWorkflowQuestionnaire).mockResolvedValue(undefined);
    navigateMock.mockClear();
    pageLayoutPropsSpy.mockClear();
    respondToAssignmentConcernMock.mockClear();
    setValidationMock.mockClear();
    routeState.taskId = "TASK-B-1";
    routeState.search = { view: "plan" };
    invalidateTaskGraphMock.mockClear();
    releaseTaskMock.mockClear();
    submitReviewerEligibilityDecisionMock.mockReset();
    timerFlushPendingEventsMock.mockClear();
    timerStopTrackingMock.mockReset();
    toastErrorMock.mockClear();
    toastInfoMock.mockClear();
    toastSuccessMock.mockClear();
    useWorkflowEditAuthorityMock.mockReset();
    useWorkflowSyncStateMock.mockClear();
    useWorkflowSyncStateMock.mockReturnValue({
      hasDraftConflict: false,
      pendingWork: null,
      pendingWorkScanComplete: true,
      syncBadge: null,
      syncStatus: "Server Synced",
      unsavedChangesGuard: { isBlocked: false },
    });
    useWorkflowEditAuthorityMock.mockImplementation(
      (options: { leaseRequired?: boolean; serverCanEdit: boolean; workflowCanEdit: boolean }) => {
        const canEdit = options.serverCanEdit && options.workflowCanEdit;
        const hasLease = canEdit || Boolean(options.leaseRequired);
        return {
          buildTimerAuthority: vi.fn((timerOptions: Record<string, boolean> = {}) => ({
            interactionEnabled:
              canEdit && (timerOptions.interactionEnabled ?? true),
            leaseIdentity: hasLease ? leaseIdentity : null,
            trackingEnabled: canEdit && (timerOptions.trackingEnabled ?? true),
            wallClockEnabled: canEdit && (timerOptions.wallClockEnabled ?? true),
          })),
          canEdit,
          canSyncDraft: canEdit,
          canTakeOver: false,
          editBlockReason: null,
          leaseIdentity: hasLease ? leaseIdentity : null,
          localLeaseStatus: canEdit ? "owned" : "idle",
          serverLeaseError: null,
          serverLeaseStatus: canEdit ? "owned" : "idle",
          takeOver: vi.fn(),
        };
      },
    );
    useReviewerDecisionFlowMock.mockClear();
    useReviewerDecisionFlowMock.mockImplementation(() => ({
      respondToAssignmentConcern: respondToAssignmentConcernMock,
      submitReviewerEligibilityDecision: submitReviewerEligibilityDecisionMock,
    }));
    useTaskTimerMock.mockClear();
    unlockedScreenState.draft = {
      baseFinalVersion: 0,
      draftVersion: 1,
      formJson: {},
      planText: "Editable anesthetic plan",
      questionnaireJson: {},
    };
    (unlockedScreenState.draftSync as unknown as { conflict: unknown }).conflict = null;
    unlockedScreenState.draftSync.draftState = null;
    unlockedScreenState.draftSync.flushDraft.mockReset();
    unlockedScreenState.draftSync.flushDraft.mockResolvedValue({
      status: "clean",
      draft: null,
    });
    lockedScreenState.draftSync.flushDraft.mockReset();
    lockedScreenState.draftSync.flushDraft.mockResolvedValue({
      status: "clean",
      draft: null,
    });
    submitReviewerEligibilityDecisionMock.mockImplementation(
      async (
        decision:
          | "attested_eligible"
          | "declined_prior_care"
          | "declined_insufficient_expertise",
      ) => {
      if (decision === "attested_eligible") {
        unlockContext?.();
      }
      },
    );
  });

  afterEach(() => {
    unlockContext = null;
  });

  it("omits the retrospective EHR note from the Anes-B utility questionnaire", () => {
    routeState.search = { view: "utility_questionnaire" };

    render(
      <TaskDetailCoordinator
        context={buildContext({
          canEdit: true,
          questionnaireKind: "utility",
          taskRole: "B",
          taskStep: "utility_questionnaire",
        })}
      />,
    );

    expect(
      screen.queryByText(RETROSPECTIVE_MANUAL_AND_CHAT_REVIEW_NOTE),
    ).not.toBeInTheDocument();
  });

  it("passes the active task and work artifact as the workflow sync scope", () => {
    render(<TaskDetailCoordinator context={buildContext({ canEdit: true })} />);

    expect(useWorkflowSyncStateMock).toHaveBeenCalledWith(
      expect.objectContaining({
        syncScope: {
          taskId: "TASK-B-1",
          taskWorkArtifactId: "artifact-b-1",
        },
      }),
    );
  });

  it("shows reviewer attestation from workflow metadata before editing unlocks", async () => {
    render(<Harness />);

    expect(screen.getByRole("dialog", { name: "Eligibility Review Required" })).toBeInTheDocument();
    expect(screen.queryByTestId("task-plan-textarea")).not.toBeInTheDocument();

    fireEvent.click(screen.getByTestId("review-attestation-continue"));

    await waitFor(() => {
      expect(submitReviewerEligibilityDecisionMock).toHaveBeenCalledWith("attested_eligible");
    });
    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: "Eligibility Review Required" })).not.toBeInTheDocument();
      expect(screen.getByTestId("task-plan-textarea")).toBeInTheDocument();
    });
  });

  it("keeps reviewer attestation actions disabled while lease identity is unavailable", () => {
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

    render(<Harness />);

    expect(screen.getByTestId("review-attestation-continue")).toBeDisabled();
    expect(screen.getByTestId("review-attestation-skip")).toBeDisabled();
    expect(screen.getByText(/does not currently own editing/i)).toBeInTheDocument();
    expect(useReviewerDecisionFlowMock).toHaveBeenCalledWith(
      expect.objectContaining({ leaseIdentity: null }),
    );
  });

  it("does not require a reviewer action lease for admin-escalated assignment concerns", () => {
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

    render(
      <TaskDetailCoordinator
        context={buildContext({
          assignmentConcern: {
            case_id: "CASE-1",
            case_uuid: "00000000-0000-0000-0000-000000000001",
            escalated_at: "2030-03-14T09:00:00Z",
            id: "concern-1",
            opened_at: "2030-03-14T08:00:00Z",
            opened_by_display_name: "Study Admin",
            opened_by_user_id: null,
            participant_display_name: "Reviewer B",
            participant_user_id: null,
            resolution_reason: null,
            resolved_at: null,
            resolved_by_display_name: null,
            resolved_by_user_id: null,
            response_due_at: null,
            reviewer_display_name: "Reviewer B",
            reviewer_user_id: "22222222-2222-2222-2222-222222222222",
            status: "escalated_to_admin",
            task_id: "TASK-B-1",
            task_uuid: "00000000-0000-0000-0000-000000000002",
          },
          canEdit: false,
        })}
      />,
    );

    expect(useWorkflowEditAuthorityMock).toHaveBeenCalledWith(
      expect.objectContaining({ leaseRequired: false }),
    );
    expect(screen.queryByText(/locked by another browser tab or session/i)).not.toBeInTheDocument();
  });

  it("opens post-attestation skip recovery UI while lease identity is unavailable", () => {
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

    render(
      <TaskDetailCoordinator
        context={buildContext({
          canEdit: true,
          reviewerAttestationRequired: false,
          reviewerEligibilityStatus: "attested_eligible",
        })}
      />,
    );

    const skipButton = screen.getByTestId("workflow-skip-case-button");
    expect(skipButton).not.toBeDisabled();
    fireEvent.click(skipButton);
    expect(screen.getByRole("dialog", { name: "Skip Case" })).toBeInTheDocument();
    expect(screen.getByText(/does not currently own editing/i)).toBeInTheDocument();
    expect(screen.getByTestId("confirm-skip-case")).toBeDisabled();
    expect(useWorkflowEditAuthorityMock).toHaveBeenCalledWith(
      expect.objectContaining({ leaseRequired: true }),
    );
  });

  it("opens the skip reason dialog from reviewer attestation", async () => {
    render(<Harness />);

    fireEvent.click(screen.getByTestId("review-attestation-skip"));

    expect(screen.getByRole("dialog", { name: "Skip Case" })).toBeInTheDocument();
    expect(screen.getByTestId("skip-case-reason")).toBeInTheDocument();
    expect(
      screen.queryByRole("dialog", { name: "Eligibility Review Required" }),
    ).not.toBeInTheDocument();
  });

  it("returns to the task dashboard from reviewer attestation without recording eligibility", () => {
    render(<Harness />);

    fireEvent.click(screen.getByTestId("review-attestation-dashboard"));

    expect(navigateMock).toHaveBeenCalledWith({ to: "/", replace: true });
    expect(submitReviewerEligibilityDecisionMock).not.toHaveBeenCalled();
  });

  it("maps reviewer-attestation gating into timer tracking and interaction options", async () => {
    render(<Harness />);

    expect(useTaskTimerMock).toHaveBeenCalledWith(
      "TASK-B-1",
      0,
      0,
      expect.objectContaining({
        interactionEnabled: false,
        mountPolicy: TASK_TIMER_MOUNT_POLICIES.START_OR_RESUME,
        trackingEnabled: false,
        wallClockEnabled: false,
      }),
    );

    fireEvent.click(screen.getByTestId("review-attestation-continue"));

    await waitFor(() => {
      expect(useTaskTimerMock).toHaveBeenLastCalledWith(
        "TASK-B-1",
        0,
        0,
        expect.objectContaining({
          interactionEnabled: true,
          mountPolicy: TASK_TIMER_MOUNT_POLICIES.START_OR_RESUME,
          trackingEnabled: true,
          wallClockEnabled: true,
        }),
      );
    });
  });

  it("keeps timer and workflow actions read-only while the server edit lease is pending", () => {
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

    render(<TaskDetailCoordinator context={buildContext({ canEdit: true })} />);

    expect(screen.getByTestId("workflow-edit-session-lock-notice")).toHaveTextContent(
      "Editing paused: Study App cannot confirm this browser owns the edit session. Study App has not confirmed local workflow changes on the server.",
    );
    expect(useTaskTimerMock).toHaveBeenCalledWith(
      "TASK-B-1",
      0,
      0,
      expect.objectContaining({
        interactionEnabled: false,
        leaseIdentity: null,
        trackingEnabled: false,
        wallClockEnabled: false,
      }),
    );
  });

  it("passes workflow progression guard and terminal command inputs into reviewer decisions", () => {
    render(<TaskDetailCoordinator context={buildContext({ canEdit: true })} />);

    const reviewerFlowArgs = (
      useReviewerDecisionFlowMock.mock.calls.at(-1) as
        | [
            {
              draftSync: unknown;
              expectedFinalVersion: number;
              getTimerSnapshot: () => {
                timer_snapshot: {
                  raw_elapsed_seconds: number;
                  system_active_seconds: number;
                };
              };
              guardWorkflowProgression: () => boolean;
              onTerminalCommandFailure: ReviewerTerminalFailureCallback;
              resumeTrackingAfterTerminalSubmitFailure: () => void;
              stopTracking: () => void;
              suspendTrackingForTerminalSubmit: () => void;
            },
          ]
        | undefined
    )?.[0];
    expect(reviewerFlowArgs).toMatchObject({
      draftSync: unlockedScreenState.draftSync,
      expectedFinalVersion: 0,
      getTimerSnapshot: expect.any(Function),
      onTerminalCommandFailure: expect.any(Function),
      resumeTrackingAfterTerminalSubmitFailure: expect.any(Function),
      stopTracking: expect.any(Function),
      suspendTrackingForTerminalSubmit: expect.any(Function),
    });
    expect(reviewerFlowArgs?.getTimerSnapshot()).toEqual({
      timer_snapshot: {
        raw_elapsed_seconds: 0,
        system_active_seconds: 0,
      },
    });
    expect(reviewerFlowArgs?.guardWorkflowProgression()).toBe(true);
  });

  it("routes reviewer terminal transport failures to the workflow action blocker", async () => {
    const retry = vi.fn(async () => undefined);
    render(<TaskDetailCoordinator context={buildContext({ canEdit: true })} />);

    const reviewerFlowArgs = (
      useReviewerDecisionFlowMock.mock.calls.at(-1) as
        | [
            {
              onTerminalCommandFailure: ReviewerTerminalFailureCallback;
            },
          ]
        | undefined
    )?.[0];
    expect(reviewerFlowArgs).toBeDefined();
    act(() => {
      reviewerFlowArgs!.onTerminalCommandFailure(
        terminalTimeoutError(),
        "Unable to update reviewer eligibility.",
        "reviewer_eligibility_decision",
        {
          decision: "attested_eligible",
          intent: "reviewer_eligibility_decision",
          retry,
          terminalCommandType: "ANES_D_REVIEWER_ELIGIBILITY_DECISION",
        },
      );
    });

    await waitFor(() => {
      expect(screen.getByText("Study App did not respond in time")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(submitReviewerEligibilityDecisionMock).toHaveBeenCalledWith(
      "attested_eligible",
      undefined,
      {
        allowTerminalCommandRecovery: true,
        terminalCommandType: "ANES_D_REVIEWER_ELIGIBILITY_DECISION",
      },
    );
    expect(retry).not.toHaveBeenCalled();
  });

  it("routes reviewer terminal local sync failures to local sync recovery", async () => {
    render(<TaskDetailCoordinator context={buildContext({ canEdit: true })} />);

    const syncError = new Error("timer pending");
    syncError.name = "WorkflowPendingTimerSyncBlockedError";
    const reviewerFlowArgs = (
      useReviewerDecisionFlowMock.mock.calls.at(-1) as
        | [
            {
              onTerminalCommandFailure: ReviewerTerminalFailureCallback;
            },
          ]
        | undefined
    )?.[0];
    expect(reviewerFlowArgs).toBeDefined();
    act(() => {
      reviewerFlowArgs!.onTerminalCommandFailure(
        syncError,
        "Unable to update reviewer eligibility.",
        "reviewer_eligibility_decision",
      );
    });

    await waitFor(() => {
      expect(screen.getByRole("dialog", { name: "Sync in progress" })).toBeInTheDocument();
    });
    expect(screen.getByText("Timer sync is still pending")).toBeInTheDocument();
  });

  const taskRoles = ["B", "C", "D"] as const;
  it.each([
    ...taskRoles.map((role) => ({
      name: `Anes-${role} plan complete`,
      role,
      surface: "plan" as const,
      buildTestContext: () => buildContext({ canEdit: true, taskRole: role }),
      failCommand: () => {
        vi.mocked(runTerminalWorkflowCommand).mockRejectedValueOnce(terminalTimeoutError());
      },
      trigger: async () => {
        fireEvent.click(screen.getByTestId("task-plan-complete"));
        fireEvent.click(await screen.findByTestId("confirm-task-plan-lock"));
      },
    })),
    ...taskRoles.flatMap((role) => [
      {
        name: `Anes-${role} utility TASK_SUBMIT`,
        role,
        surface: "task-submit" as const,
        buildTestContext: () =>
          buildContext({
            canEdit: true,
            questionnaireKind: "utility",
            taskRole: role,
            taskStep: "utility_questionnaire",
          }),
        failCommand: () => {
          vi.mocked(submitWorkflowQuestionnaire).mockRejectedValueOnce(terminalTimeoutError());
        },
        trigger: async () => {
          fireEvent.click(screen.getByTestId("submit-utility-questionnaire"));
        },
      },
      {
        name: `Anes-${role} efficiency TASK_SUBMIT`,
        role,
        surface: "task-submit" as const,
        buildTestContext: () =>
          buildContext({
            canEdit: true,
            questionnaireKind: "efficiency",
            taskRole: role,
            taskStep: "efficiency_questionnaire",
          }),
        failCommand: () => {
          vi.mocked(submitWorkflowQuestionnaire).mockRejectedValueOnce(terminalTimeoutError());
        },
        trigger: async () => {
          fireEvent.click(screen.getByTestId("submit-efficiency-questionnaire"));
        },
      },
    ]),
    ...taskRoles.flatMap((role) => [
      {
        name: `Anes-${role} reviewer eligibility decision`,
        role,
        surface: "reviewer-callback" as const,
        reason: "reviewer_eligibility_decision" as const,
        fallbackMessage: "Unable to update reviewer eligibility.",
        buildTestContext: () => buildContext({ canEdit: true, taskRole: role }),
        failCommand: (): void => {},
        trigger: async () => {
          const reviewerFlowArgs = (
            useReviewerDecisionFlowMock.mock.calls.at(-1) as
              | [
                  {
                    onTerminalCommandFailure: ReviewerTerminalFailureCallback;
                  },
                ]
              | undefined
          )?.[0];
          expect(reviewerFlowArgs).toBeDefined();
          act(() => {
            reviewerFlowArgs!.onTerminalCommandFailure(
              terminalTimeoutError(),
              "Unable to update reviewer eligibility.",
              "reviewer_eligibility_decision",
              {
                decision: "attested_eligible",
                intent: "reviewer_eligibility_decision",
                retry: vi.fn(async () => undefined),
                terminalCommandType: `ANES_${role}_REVIEWER_ELIGIBILITY_DECISION`,
              },
            );
          });
        },
      },
      {
        name: `Anes-${role} assignment concern response/release`,
        role,
        surface: "reviewer-callback" as const,
        reason: "assignment_concern_response" as const,
        fallbackMessage: "Unable to resolve the assignment concern.",
        buildTestContext: () => buildContext({ canEdit: true, taskRole: role }),
        failCommand: (): void => {},
        trigger: async () => {
          const reviewerFlowArgs = (
            useReviewerDecisionFlowMock.mock.calls.at(-1) as
              | [
                  {
                    onTerminalCommandFailure: ReviewerTerminalFailureCallback;
                  },
                ]
              | undefined
          )?.[0];
          expect(reviewerFlowArgs).toBeDefined();
          act(() => {
            reviewerFlowArgs!.onTerminalCommandFailure(
              terminalTimeoutError(),
              "Unable to resolve the assignment concern.",
              "assignment_concern_response",
              {
                decision: "confirm_concern",
                intent: "assignment_concern_response",
                reason: "Prior-care concern.",
                retry: vi.fn(async () => undefined),
                terminalCommandType: `ANES_${role}_ASSIGNMENT_CONCERN_RESPONSE`,
              },
            );
          });
        },
      },
    ]),
  ])(
    "routes task terminal failure path matrix surface: $name",
    async ({ buildTestContext, failCommand, role, surface, trigger }) => {
      failCommand();
      routeState.taskId = `TASK-${role}-1`;
      render(<TaskDetailCoordinator context={buildTestContext()} />);

      await trigger();

      expect(await screen.findByText("Study App did not respond in time")).toBeInTheDocument();
      expect(
        screen.getByText(/Study App has not confirmed local workflow changes on the server/),
      ).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Refresh status" })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
      if (surface === "plan") {
        expect(vi.mocked(runTerminalWorkflowCommand)).toHaveBeenCalledWith(
          expect.objectContaining({
            commandType: "TASK_PLAN_COMPLETE",
            taskId: `TASK-${role}-1`,
          }),
        );
      }
      if (surface === "task-submit") {
        expect(vi.mocked(submitWorkflowQuestionnaire)).toHaveBeenCalledWith(
          expect.objectContaining({ taskId: `TASK-${role}-1` }),
        );
      }
      expect(invalidateTaskGraphMock).not.toHaveBeenCalled();
      expect(navigateMock).not.toHaveBeenCalled();
    },
  );

  it("retries task plan terminal timeouts through the guarded confirmation flow", async () => {
    vi.mocked(runTerminalWorkflowCommand)
      .mockRejectedValueOnce(terminalTimeoutError())
      .mockResolvedValueOnce({ status: "ok" });

    render(<TaskDetailCoordinator context={buildContext({ canEdit: true })} />);

    fireEvent.click(screen.getByTestId("task-plan-complete"));
    fireEvent.click(await screen.findByTestId("confirm-task-plan-lock"));

    expect(await screen.findByText("Study App did not respond in time")).toBeInTheDocument();
    expect(vi.mocked(runTerminalWorkflowCommand)).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(vi.mocked(runTerminalWorkflowCommand)).toHaveBeenCalledTimes(1);

    fireEvent.click(await screen.findByTestId("confirm-task-plan-lock"));
    await waitFor(() => {
      expect(vi.mocked(runTerminalWorkflowCommand)).toHaveBeenCalledTimes(2);
    });
  });

  it("does not retry a task plan terminal timeout after editing becomes unavailable", async () => {
    vi.mocked(runTerminalWorkflowCommand).mockRejectedValueOnce(terminalTimeoutError());

    const { rerender } = render(
      <TaskDetailCoordinator context={buildContext({ canEdit: true })} />,
    );

    fireEvent.click(screen.getByTestId("task-plan-complete"));
    fireEvent.click(await screen.findByTestId("confirm-task-plan-lock"));

    expect(await screen.findByText("Study App did not respond in time")).toBeInTheDocument();
    expect(vi.mocked(runTerminalWorkflowCommand)).toHaveBeenCalledTimes(1);

    rerender(<TaskDetailCoordinator context={buildContext({ canEdit: false })} />);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));

    expect(vi.mocked(runTerminalWorkflowCommand)).toHaveBeenCalledTimes(1);
    expect(
      await screen.findByText("Workflow action no longer available"),
    ).toBeInTheDocument();
  });

  it("retries task questionnaire terminal timeouts from the blocker action", async () => {
    vi.mocked(submitWorkflowQuestionnaire)
      .mockRejectedValueOnce(terminalTimeoutError())
      .mockResolvedValueOnce(undefined);
    routeState.search = { view: "utility_questionnaire" };

    render(
      <TaskDetailCoordinator
        context={buildContext({
          canEdit: true,
          questionnaireKind: "utility",
          taskStep: "utility_questionnaire",
        })}
      />,
    );

    fireEvent.click(screen.getByTestId("submit-utility-questionnaire"));

    expect(await screen.findByText("Study App did not respond in time")).toBeInTheDocument();
    expect(vi.mocked(submitWorkflowQuestionnaire)).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));

    await waitFor(() => {
      expect(vi.mocked(submitWorkflowQuestionnaire)).toHaveBeenCalledTimes(2);
    });
  });

  it("starts reviewer workflow headers expanded and compacts after opening the plan drawer", () => {
    render(<TaskDetailCoordinator context={buildContext({ canEdit: true })} />);

    expect(pageLayoutPropsSpy.mock.calls.slice(-1)[0]?.[0]?.workflowCompactHeader).toMatchObject({
      title: "Case 1 · 3/15 · General Surgery",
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
    expect(screen.getByTestId("workflow-status-panel-compact")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("task-plan-drawer-toggle"));

    expect(pageLayoutPropsSpy.mock.calls.slice(-1)[0]?.[0]?.workflowCompactHeader).toMatchObject({
      title: "Case 1 · 3/15 · General Surgery",
      forceCompact: true,
    });
  });

  it("preserves drawer and header state across remounts for the same task and isolates different task ids", () => {
    const { rerender, unmount } = render(
      <TaskDetailCoordinator context={buildContext({ canEdit: true })} />,
    );

    fireEvent.click(screen.getByTestId("task-plan-drawer-toggle"));
    const setWorkflowHeaderMode =
      pageLayoutPropsSpy.mock.calls.slice(-1)[0]?.[0]?.workflowHeaderControl?.onModeChange;
    expect(typeof setWorkflowHeaderMode).toBe("function");
    setWorkflowHeaderMode?.("expanded-by-user");

    routeState.search = { view: "utility_questionnaire" };
    rerender(<TaskDetailCoordinator context={buildContext({ canEdit: true })} />);
    expect(screen.getByTestId("task-plan-drawer-toggle")).toHaveAttribute("aria-expanded", "false");

    routeState.search = { view: "plan" };
    rerender(<TaskDetailCoordinator context={buildContext({ canEdit: true })} />);
    expect(screen.getByTestId("task-plan-drawer-toggle")).toHaveAttribute("aria-expanded", "true");
    expect(pageLayoutPropsSpy.mock.calls.slice(-1)[0]?.[0]?.workflowHeaderControl?.mode).toBe(
      "expanded-by-user",
    );

    unmount();
    const sameTaskRemount = render(<TaskDetailCoordinator context={buildContext({ canEdit: true })} />);
    expect(screen.getByTestId("task-plan-drawer-toggle")).toHaveAttribute("aria-expanded", "true");
    sameTaskRemount.unmount();

    routeState.taskId = "TASK-B-2";
    render(<TaskDetailCoordinator context={buildContext({ canEdit: true })} />);
    expect(screen.getByTestId("task-plan-drawer-toggle")).toHaveAttribute("aria-expanded", "false");
    expect(pageLayoutPropsSpy.mock.calls.slice(-1)[0]?.[0]?.workflowHeaderControl?.mode).toBe(
      "expanded-by-user",
    );
  });

  it("sends current editor state when completing the plan command", async () => {
    const context = buildContext({ canEdit: true });
    context.current_work_artifact!.final_version = 4;

    render(<TaskDetailCoordinator context={context} />);

    fireEvent.click(screen.getByTestId("task-plan-complete"));
    fireEvent.click(await screen.findByTestId("confirm-task-plan-lock"));

    await waitFor(() => {
      expect(vi.mocked(runTerminalWorkflowCommand)).toHaveBeenCalledWith(
        expect.objectContaining({
          commandType: "TASK_PLAN_COMPLETE",
          expectedFinalVersion: 4,
          planText: "Editable anesthetic plan",
          taskId: "TASK-B-1",
        }),
      );
    });
    expect(unlockedScreenState.draftSync.flushDraft).not.toHaveBeenCalled();
  });

  it("keeps the plan lock confirmation open across draft refreshes", async () => {
    const { rerender } = render(<TaskDetailCoordinator context={buildContext({ canEdit: true })} />);

    fireEvent.click(screen.getByTestId("task-plan-complete"));
    expect(await screen.findByTestId("confirm-task-plan-lock")).toBeInTheDocument();

    unlockedScreenState.draft = {
      ...unlockedScreenState.draft,
      draftVersion: 2,
      planText: "Editable anesthetic plan autosaved",
    };
    rerender(<TaskDetailCoordinator context={buildContext({ canEdit: true })} />);

    await waitFor(() => {
      expect(screen.getByTestId("confirm-task-plan-lock")).toBeInTheDocument();
    });
  });

  it("opens plan confirmation even when a transient draft flush would fail", async () => {
    unlockedScreenState.draftSync.flushDraft.mockResolvedValueOnce({
      status: "failed",
      draft: unlockedScreenState.draft,
      error: new Error("sync failed"),
    });

    render(<TaskDetailCoordinator context={buildContext({ canEdit: true })} />);

    fireEvent.click(screen.getByTestId("task-plan-complete"));

    expect(await screen.findByTestId("confirm-task-plan-lock")).toBeInTheDocument();
    expect(
      screen.queryByRole("dialog", {
        name: "Resolve Local Sync Before Submitting Plan",
      }),
    ).not.toBeInTheDocument();
    expect(vi.mocked(runTerminalWorkflowCommand)).not.toHaveBeenCalled();
    expect(unlockedScreenState.draftSync.flushDraft).not.toHaveBeenCalled();
  });

  it("keeps a plan-lock confirmation valid when only the draft version changes", async () => {
    const { rerender } = render(<TaskDetailCoordinator context={buildContext({ canEdit: true })} />);

    fireEvent.click(screen.getByTestId("task-plan-complete"));
    expect(await screen.findByTestId("confirm-task-plan-lock")).toBeInTheDocument();

    unlockedScreenState.draft = {
      ...unlockedScreenState.draft,
      draftVersion: 2,
    };
    const nextContext = buildContext({ canEdit: true });
    nextContext.current_work_artifact!.draft_version = 2;
    rerender(<TaskDetailCoordinator context={nextContext} />);

    fireEvent.click(screen.getByTestId("confirm-task-plan-lock"));

    expect(unlockedScreenState.draftSync.flushDraft).not.toHaveBeenCalled();
    expect(vi.mocked(runTerminalWorkflowCommand)).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Confirmation expired")).not.toBeInTheDocument();
  });

  it("gives draft conflicts modal ownership over an open plan-lock confirmation", async () => {
    const { rerender } = render(<TaskDetailCoordinator context={buildContext({ canEdit: true })} />);

    fireEvent.click(screen.getByTestId("task-plan-complete"));
    expect(await screen.findByTestId("confirm-task-plan-lock")).toBeInTheDocument();

    (unlockedScreenState.draftSync as unknown as { conflict: unknown }).conflict = {
      localDraft: unlockedScreenState.draft,
      serverDraft: {
        ...unlockedScreenState.draft,
        draftVersion: 2,
        planText: "Server plan",
      },
    };
    rerender(<TaskDetailCoordinator context={buildContext({ canEdit: true })} />);

    expect(screen.queryByTestId("confirm-task-plan-lock")).not.toBeInTheDocument();
    expect(unlockedScreenState.draftSync.flushDraft).not.toHaveBeenCalled();
    expect(vi.mocked(runTerminalWorkflowCommand)).not.toHaveBeenCalled();
    expect(screen.getAllByText("Resolve the draft conflict first").length).toBeGreaterThan(0);
  });

  it("ignores double-clicks while task plan completion is already pending", async () => {
    vi.mocked(runTerminalWorkflowCommand).mockImplementation(
      () =>
        new Promise((resolve) => {
          setTimeout(() => resolve({ status: "ok" }), 20);
        }),
    );

    render(<TaskDetailCoordinator context={buildContext({ canEdit: true })} />);

    fireEvent.click(screen.getByTestId("task-plan-complete"));
    fireEvent.click(await screen.findByTestId("confirm-task-plan-lock"));
    fireEvent.click(screen.getByTestId("confirm-task-plan-lock"));

    await waitFor(() => {
      expect(vi.mocked(runTerminalWorkflowCommand)).toHaveBeenCalledTimes(1);
    });
    expect(unlockedScreenState.draftSync.flushDraft).not.toHaveBeenCalled();
  });

  it("routes transient pending timer sync during questionnaire submit to local sync recovery", async () => {
    const submitError = new Error("timer pending");
    submitError.name = "WorkflowPendingTimerSyncBlockedError";
    vi.mocked(submitWorkflowQuestionnaire).mockRejectedValueOnce(submitError);
    routeState.search = { view: "utility_questionnaire" };

    render(
      <TaskDetailCoordinator
        context={buildContext({
          canEdit: true,
          questionnaireKind: "utility",
          taskStep: "utility_questionnaire",
        })}
      />,
    );

    fireEvent.click(screen.getByTestId("submit-utility-questionnaire"));

    await waitFor(() => {
      expect(submitWorkflowQuestionnaire).toHaveBeenCalledTimes(1);
    });
    expect(
      screen.getByRole("dialog", {
        name: "Submission paused",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText("Timer sync is still pending")).toBeInTheDocument();
    expect(setValidationMock).not.toHaveBeenCalled();
    expect(actionErrorFeedbackMock).not.toHaveBeenCalled();
    expect(invalidateTaskGraphMock).not.toHaveBeenCalled();
    expect(navigateMock).not.toHaveBeenCalled();
    expect(toastSuccessMock).not.toHaveBeenCalled();
  });

  it.each([
    {
      buttonTestId: "submit-utility-questionnaire",
      questionnaireKind: "utility" as const,
      taskStep: "utility_questionnaire",
    },
    {
      buttonTestId: "submit-efficiency-questionnaire",
      questionnaireKind: "efficiency" as const,
      taskStep: "efficiency_questionnaire",
    },
  ])(
    "blocks $questionnaireKind questionnaire submit when edit lease identity is missing",
    async ({ buttonTestId, questionnaireKind, taskStep }) => {
      useWorkflowEditAuthorityMock.mockReturnValue({
        buildTimerAuthority: vi.fn((timerOptions: Record<string, boolean> = {}) => ({
          interactionEnabled: timerOptions.interactionEnabled ?? true,
          leaseIdentity: null,
          trackingEnabled: timerOptions.trackingEnabled ?? true,
          wallClockEnabled: timerOptions.wallClockEnabled ?? true,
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
      routeState.search = { view: taskStep };

      render(
        <TaskDetailCoordinator
          context={buildContext({
            canEdit: true,
            questionnaireKind,
            taskStep,
          })}
        />,
      );

      fireEvent.click(screen.getByTestId(buttonTestId));

      await waitFor(() => {
        expect(screen.getByText("Workflow action did not complete")).toBeInTheDocument();
      });
      expect(screen.getByText("Task edit lease is not available.")).toBeInTheDocument();
      expect(submitWorkflowQuestionnaire).not.toHaveBeenCalled();
      expect(invalidateTaskGraphMock).not.toHaveBeenCalled();
      expect(navigateMock).not.toHaveBeenCalled();
      expect(toastSuccessMock).not.toHaveBeenCalled();
    },
  );

  it("surfaces efficiency questionnaire submit failures as a workflow action blocker", async () => {
    const submitError = new Error("submit failed");
    vi.mocked(submitWorkflowQuestionnaire).mockRejectedValueOnce(submitError);
    routeState.search = { view: "efficiency_questionnaire" };

    render(
      <TaskDetailCoordinator
        context={buildContext({
          canEdit: true,
          questionnaireKind: "efficiency",
          taskStep: "efficiency_questionnaire",
        })}
      />,
    );

    fireEvent.click(screen.getByTestId("submit-efficiency-questionnaire"));

    await waitFor(() => {
      expect(screen.getByText("Workflow action did not complete")).toBeInTheDocument();
    });
    expect(setValidationMock).not.toHaveBeenCalled();
    expect(actionErrorFeedbackMock).not.toHaveBeenCalled();
    expect(invalidateTaskGraphMock).not.toHaveBeenCalled();
    expect(navigateMock).not.toHaveBeenCalled();
    expect(toastSuccessMock).not.toHaveBeenCalled();
  });

  it("ignores double-clicks while questionnaire submit is already pending", async () => {
    vi.mocked(submitWorkflowQuestionnaire).mockImplementation(
      () => new Promise((resolve) => setTimeout(resolve, 20)),
    );
    routeState.search = { view: "utility_questionnaire" };

    render(
      <TaskDetailCoordinator
        context={buildContext({
          canEdit: true,
          questionnaireKind: "utility",
          taskStep: "utility_questionnaire",
        })}
      />,
    );

    fireEvent.click(screen.getByTestId("submit-utility-questionnaire"));
    fireEvent.click(screen.getByTestId("submit-utility-questionnaire"));

    await waitFor(() => {
      expect(vi.mocked(submitWorkflowQuestionnaire)).toHaveBeenCalledTimes(1);
    });
  });

  it("does not execute secondary release from the workflow modal", async () => {
    render(<TaskDetailCoordinator context={buildContext({ canEdit: true })} />);

    expect(screen.queryByRole("button", { name: "Release Task" })).not.toBeInTheDocument();
    expect(releaseTaskMock).not.toHaveBeenCalled();
    expect(timerStopTrackingMock).not.toHaveBeenCalled();
    expect(invalidateTaskGraphMock).not.toHaveBeenCalled();
  });

  it("sends the current artifact final version when creating an admin correction", async () => {
    const context = buildContext({ canEdit: true });
    context.workflow.is_admin_view = true;
    context.current_work_artifact!.final_version = 5;
    context.latest_final = {
      id: "final-b-1",
      final_version: 5,
      form_json: { sections: [] },
      lock_reason: "submitted",
      plan_text: "Prior task final plan",
      questionnaire_json: { sections: [] },
      submitted_at: "2030-03-15T12:00:00Z",
      submitted_by_user_id: "11111111-1111-4111-8111-111111111111",
      supersedes_final_id: null,
      task_id: "TASK-B-1",
      task_uuid: "00000000-0000-0000-0000-000000000003",
      task_work_artifact_id: "artifact-b-1",
    };

    render(<TaskDetailCoordinator context={context} />);

    fireEvent.click(screen.getByTestId("admin-review-details-drawer"));

    await waitFor(() => {
      expect(vi.mocked(createCorrection)).toHaveBeenCalledWith(
        "TASK-B-1",
        expect.objectContaining({
          base_final_version: 5,
          plan_text: "Task admin corrected plan",
          reason: "Task admin correction reason",
          supersedes_final_id: "final-b-1",
        }),
      );
    });
  });

  it("does not enable admin release impact from raw task context fields without lifecycle authority", () => {
    const context = buildContext({ canEdit: true });
    context.workflow.is_admin_view = true;

    render(<TaskDetailCoordinator context={context} />);

    expect(screen.queryByTestId("admin-release-impact")).not.toBeInTheDocument();
  });

  it("does not enable admin release impact from task lifecycle authority", () => {
    const context = buildContext({ canEdit: true });
    context.workflow.is_admin_view = true;
    (context.task as TaskContextResponse["task"] & {
      lifecycle: NonNullable<import("../../../../api/admin").SecondaryWorkflowLifecyclePayload>;
    }).lifecycle = {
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
    };

    render(<TaskDetailCoordinator context={context} />);

    expect(screen.queryByTestId("admin-release-impact")).not.toBeInTheDocument();
  });
});
