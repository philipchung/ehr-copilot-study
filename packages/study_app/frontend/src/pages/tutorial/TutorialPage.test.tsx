import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TutorialPage } from "./TutorialPage";

const navigateMock = vi.fn().mockResolvedValue(undefined);
const useProtectedPageMock = vi.fn();
const scrollToMock = vi.fn();
const scrolledAnchorIds: string[] = [];
const scrollIntoViewMock = vi.fn(function (this: HTMLElement) {
  scrolledAnchorIds.push(this.dataset.tutorialAnchor ?? "");
});
const toastErrorMock = vi.fn();
const toastInfoMock = vi.fn();
const toastShowMock = vi.fn();
const toastSuccessMock = vi.fn();

let currentSectionId = "dashboard";
let currentSearch: { step?: string } = { step: "dashboard_overview" };
let currentLocationState: Record<string, unknown> | undefined;
let previewSurfaceRect = { left: 64, top: 112, width: 1120, height: 720 };

type RectSpec = { left: number; top: number; width: number; height: number };

function makeRect(spec: RectSpec): DOMRect {
  return {
    ...spec,
    right: spec.left + spec.width,
    bottom: spec.top + spec.height,
    x: spec.left,
    y: spec.top,
    toJSON: () => ({}),
  } as DOMRect;
}

function tutorialAnchorRect(anchorId: string): RectSpec {
  const explicitRects: Record<string, RectSpec> = {
    "dashboard-blocks-panel": { left: 108, top: 164, width: 460, height: 128 },
    "dashboard-create-case-link": { left: 132, top: 248, width: 208, height: 38 },
    "dashboard-task-lists": { left: 108, top: 340, width: 820, height: 300 },
    "tutorial-new-case-form": { left: 108, top: 204, width: 760, height: 520 },
    "anes-a-manual-sections-editor": { left: 108, top: 210, width: 780, height: 560 },
    "anes-a-manual-chart-review-value-column": { left: 372, top: 224, width: 240, height: 540 },
    "anes-a-chat-instructions-panel": { left: 108, top: 192, width: 320, height: 132 },
    "anes-a-chat-sections-editor": { left: 108, top: 360, width: 780, height: 420 },
    "anes-a-utility-questionnaire-panel": { left: 108, top: 232, width: 800, height: 420 },
    "anes-a-utility-questionnaire-editor": { left: 132, top: 262, width: 760, height: 360 },
    "anes-a-initial-plan-drawer": { left: 834, top: 182, width: 240, height: 190 },
    "anes-a-updated-plan-drawer": { left: 834, top: 182, width: 240, height: 190 },
    "reviewer-plan-drawer": { left: 834, top: 182, width: 240, height: 190 },
    "reviewer-utility-questionnaire-panel": { left: 108, top: 236, width: 800, height: 388 },
    "reviewer-efficiency-questionnaire-panel": { left: 108, top: 236, width: 800, height: 360 },
    "reviewer-efficiency-questionnaire-editor": { left: 132, top: 262, width: 760, height: 300 },
  };

  if (explicitRects[anchorId]) {
    return explicitRects[anchorId];
  }
  if (anchorId.includes("drawer")) {
    return { left: 834, top: 182, width: 240, height: 190 };
  }
  if (anchorId.includes("editor")) {
    return { left: 132, top: 240, width: 760, height: 360 };
  }
  if (anchorId.includes("panel")) {
    return { left: 108, top: 220, width: 800, height: 340 };
  }
  if (anchorId.includes("link") || anchorId.includes("action")) {
    return { left: 132, top: 240, width: 208, height: 38 };
  }
  return { left: 132, top: 220, width: 320, height: 72 };
}

function resolveNavigateState(state: unknown) {
  if (typeof state === "function") {
    return state({});
  }
  return state;
}

vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => navigateMock,
  useParams: () => ({ sectionId: currentSectionId }),
  useSearch: () => currentSearch,
  useLocation: () => ({
    pathname: `/tutorial/${currentSectionId}`,
    href: `http://localhost/tutorial/${currentSectionId}`,
    state: currentLocationState,
  }),
}));

vi.mock("../../hooks/useProtectedPage", () => ({
  useProtectedPage: () => useProtectedPageMock(),
}));

vi.mock("../../api/workflows", () => ({
  getStudyPromptTemplate: vi.fn().mockResolvedValue({
    prompt_template: "- Procedure: [PROCEDURE]\n- Procedure Date: [DATE]",
  }),
}));

vi.mock("../../hooks/useTaskTimer", () => ({
  useTaskTimer: () => ({
    rawElapsedSeconds: 420,
    systemActiveSeconds: 210,
    isRunning: false,
    pause: vi.fn(),
    resume: vi.fn(),
  }),
}));

vi.mock("../../components/common/PageScaffold", () => ({
  PageLayout: (props: {
    title: string;
    description?: string;
    headerActions?: ReactNode;
    stickyHeaderContent?: ReactNode;
    footerContent?: ReactNode;
    boundedScroll?: boolean;
    children?: ReactNode;
  }) => (
    <section data-testid={`page-layout-${props.title}`}>
      <h1>{props.title}</h1>
      {props.description ? <p>{props.description}</p> : null}
      {props.headerActions}
      {props.stickyHeaderContent}
      {props.boundedScroll ? (
        <div className="page-layout-body">{props.children}</div>
      ) : (
        props.children
      )}
      {props.footerContent}
    </section>
  ),
  ActionButton: (props: {
    label: string;
    onClick?: () => void | Promise<void>;
  }) => (
    <button type="button" onClick={() => void props.onClick?.()}>
      {props.label}
    </button>
  ),
  FieldLabel: (props: { label: string }) => <span>{props.label}</span>,
  ValidationSummary: (props: {
    message?: string | null;
    feedback?: { message?: string | null };
  }) => {
    const message = props.feedback?.message ?? props.message ?? null;
    return message ? <div>{message}</div> : null;
  },
}));

vi.mock("../../components/common/Modal", () => ({
  Modal: (props: {
    title: string;
    children?: ReactNode;
    actionLabel?: string;
    onAction?: () => void;
  }) => (
    <div>
      <h2>{props.title}</h2>
      {props.children}
      {props.actionLabel ? (
        <button type="button" onClick={() => props.onAction?.()}>
          {props.actionLabel}
        </button>
      ) : null}
    </div>
  ),
}));

vi.mock("../../components/progress/PersonalGoalsPanel", () => ({
  PersonalGoalsPanel: () => <div>Goals</div>,
}));

vi.mock("../../components/admin/AdminLifecycleChip", () => ({
  AdminLifecycleChip: (props: { label: string }) => <span>{props.label}</span>,
}));

vi.mock("../../components/common/ToastProvider", () => ({
  useToast: () => ({
    error: toastErrorMock,
    info: toastInfoMock,
    show: toastShowMock,
    success: toastSuccessMock,
  }),
}));

vi.mock("../workflows/components/CaseInfoSummaryCard", () => ({
  CaseInfoSummaryCard: (props: { tutorialAnchorId?: string }) => (
    <div data-tutorial-anchor={props.tutorialAnchorId}>Case info</div>
  ),
}));

vi.mock("../workflows/components/AnestheticPlanDrawer", () => ({
  AnestheticPlanDrawer: (props: {
    title: string;
    tutorialAnchorId?: string;
    expanded?: boolean;
    value?: string;
    editable?: boolean;
    help?: string;
    actionLabel?: string;
    onChange?: (value: string) => void;
    onAction?: () => void | Promise<void>;
    validation?: { message?: string | null };
  }) => (
    <div
      data-tutorial-anchor={props.tutorialAnchorId}
      data-expanded={props.expanded ? "true" : "false"}
    >
      {props.title}
      {props.help ? <div>{props.help}</div> : null}
      {props.editable ? (
        <textarea
          aria-label={props.title}
          value={props.value}
          onChange={(event) => props.onChange?.(event.target.value)}
        />
      ) : (
        <div>{props.value}</div>
      )}
      {props.actionLabel ? (
        <button type="button" onClick={() => void props.onAction?.()}>
          {props.actionLabel}
        </button>
      ) : null}
      {props.validation?.message ? <div>{props.validation.message}</div> : null}
    </div>
  ),
}));

vi.mock("../workflows/components/TimerPanel", () => ({
  TimerPanel: (props: { tutorialAnchorId?: string }) => (
    <div data-tutorial-anchor={props.tutorialAnchorId}>Timer</div>
  ),
}));

vi.mock("../workflows/components/WorkflowStatusPanel", () => ({
  WorkflowStatusPanel: (props: {
    tutorialAnchorId?: string;
    steps?: Array<{ key: string; label: string }>;
  }) => (
    <div data-tutorial-anchor={props.tutorialAnchorId}>
      <span>Workflow status</span>
      {props.steps?.map((step) => <span key={step.key}>{step.label}</span>)}
    </div>
  ),
}));

vi.mock("../workflows/components/ChartReviewComparisonTable", () => ({
  ChartReviewComparisonTable: (props: { tutorialAnchorId?: string }) => (
    <div data-tutorial-anchor={props.tutorialAnchorId}>Comparison Table</div>
  ),
}));

vi.mock("../workflows/components/SectionEditor", () => ({
  SectionEditor: (props: { title: string; tutorialAnchorId?: string }) => (
    <div data-tutorial-anchor={props.tutorialAnchorId}>{props.title}</div>
  ),
}));

vi.mock("../workflows/components/caseWorkflow/CaseWorkflowPanels", () => ({
  CaseWorkflowPanels: (props: {
    activeView: string;
    validation: { message?: string | null };
    manualSections: Array<{ key: string; label: string; entry: { value: string; explicit_blank: boolean } }>;
    onManualSectionsChange: (value: Array<{ key: string; label: string; entry: { value: string; explicit_blank: boolean } }>) => void;
    onManualChartReviewComplete: () => void | Promise<void>;
    chatSections: Array<{ key: string; label: string; entry: { value: string; explicit_blank: boolean } }>;
    chatLookback: { option: string | null; custom_start_date: string; custom_end_date: string };
    onChatSectionsChange: (value: Array<{ key: string; label: string; entry: { value: string; explicit_blank: boolean } }>) => void;
    onChatLookbackChange: (value: { option: string | null; custom_start_date: string; custom_end_date: string }) => void;
    onChatComplete: () => void | Promise<void>;
    onChatRawOpen: () => void;
    utilityQuestionnaire: {
      sections: Array<{ key: string; rating: string | null; rationale: { value: string } }>;
      near_miss: boolean | null;
      near_miss_rationale: { value: string };
      clinical_impact: string | null;
      clinical_impact_rationale: { value: string };
    };
    onUtilityQuestionnaireChange: (value: unknown) => void;
    onSubmitQuestionnaire: () => void | Promise<void>;
    manualChartReviewValueColumnTutorialAnchorId?: string;
  }) => {
    if (props.activeView === "manual_chart_review") {
      const invalidManualSections = props.manualSections.map((section, index) =>
        index === 0
          ? {
              ...section,
              entry: { ...section.entry, value: "", explicit_blank: false },
            }
          : section,
      );
      return (
        <div data-tutorial-anchor="anes-a-manual-sections-editor">
          <div
            className="section-table-column-highlight-anchor"
            data-tutorial-anchor="anes-a-manual-chart-review-value-column"
          >
            Case workflow manual_chart_review
          </div>
          <button
            type="button"
            onClick={() => props.onManualSectionsChange(invalidManualSections)}
          >
            Invalidate Manual Chart Review
          </button>
          {props.validation.message ? <div>{props.validation.message}</div> : null}
        </div>
      );
    }
    if (props.activeView === "chat_ehr_chart_review") {
      const invalidChatSections = props.chatSections.map((section, index) =>
        index === 0
          ? {
              ...section,
              entry: { ...section.entry, value: "", explicit_blank: false },
            }
          : section,
      );
      return (
        <div>
          <div data-tutorial-anchor="anes-a-chat-instructions-panel">Chat Instructions</div>
          <div data-tutorial-anchor="anes-a-chat-sections-editor">Case workflow chat_ehr_chart_review</div>
          <button type="button" onClick={props.onChatRawOpen}>
            Input ChatEHR Response
          </button>
          <button
            type="button"
            onClick={() =>
              props.onChatLookbackChange({
                ...props.chatLookback,
                option: null,
              })
            }
          >
            Clear Lookback
          </button>
          <button
            type="button"
            onClick={() =>
              props.onChatLookbackChange({
                option: "custom",
                custom_start_date: "2030-03-05",
                custom_end_date: "2030-03-01",
              })
            }
          >
            Set Invalid Custom Lookback
          </button>
          <button
            type="button"
            onClick={() => props.onChatSectionsChange(invalidChatSections)}
          >
            Invalidate Chat Section
          </button>
          <button type="button" onClick={() => void props.onChatComplete()}>
            Complete ChatEHR Chart Review
          </button>
          {props.validation.message ? <div>{props.validation.message}</div> : null}
        </div>
      );
    }
    if (props.activeView === "utility_questionnaire") {
      return (
        <div data-tutorial-anchor="anes-a-utility-questionnaire-panel">
          <div data-tutorial-anchor="anes-a-utility-questionnaire-editor">
            Case workflow utility_questionnaire
            <button
              type="button"
              onClick={() =>
                props.onUtilityQuestionnaireChange({
                  ...props.utilityQuestionnaire,
                  near_miss: null,
                })
              }
            >
              Invalidate Anes-A Questionnaire
            </button>
            <button type="button" onClick={() => void props.onSubmitQuestionnaire()}>
              Submit Questionnaire
            </button>
            {props.validation.message ? <div>{props.validation.message}</div> : null}
          </div>
        </div>
      );
    }
    const anchorId =
      props.activeView === "updated_plan"
        ? "anes-a-updated-plan-panel"
        : "anes-a-initial-plan-panel";
    return <div data-tutorial-anchor={anchorId}>Case workflow {props.activeView}</div>;
  },
}));

vi.mock("../workflows/components/taskDetail/TaskDetailPanels", () => ({
  TaskDetailPanels: (props: {
    activeView: string;
    canEditActiveStep?: boolean;
    validation: { message?: string | null };
    displayedUtilityQuestionnaire: {
      sections: Array<{ key: string; rating: string | null; rationale: { value: string } }>;
      near_miss: boolean | null;
      near_miss_rationale: { value: string };
      clinical_impact: string | null;
      clinical_impact_rationale: { value: string };
    };
    displayedEfficiencyQuestionnaire: {
      additional_manual_chart_review: boolean | null;
      reason: { value: string };
    };
    onUtilityQuestionnaireChange: (value: unknown) => void;
    onEfficiencyQuestionnaireChange: (value: unknown) => void;
    onSubmitUtilityQuestionnaire: () => void | Promise<void>;
    onSubmitEfficiencyQuestionnaire: () => void | Promise<void>;
  }) => {
    if (props.activeView === "efficiency_questionnaire") {
      return (
        <div data-tutorial-anchor="reviewer-efficiency-questionnaire-panel">
          <div data-tutorial-anchor="reviewer-efficiency-questionnaire-editor">
            Efficiency Questionnaire
            <button
              type="button"
              onClick={() =>
                props.onEfficiencyQuestionnaireChange({
                  ...props.displayedEfficiencyQuestionnaire,
                  additional_manual_chart_review: null,
                })
              }
            >
              Invalidate Efficiency Questionnaire
            </button>
            {props.canEditActiveStep ? (
              <button type="button" onClick={() => void props.onSubmitEfficiencyQuestionnaire()}>
                Submit Questionnaire
              </button>
            ) : null}
            {props.validation.message ? <div>{props.validation.message}</div> : null}
          </div>
        </div>
      );
    }
    if (props.activeView === "utility_questionnaire") {
      return (
        <div data-tutorial-anchor="reviewer-utility-questionnaire-panel">
          Utility Questionnaire
          <button
            type="button"
            onClick={() =>
              props.onUtilityQuestionnaireChange({
                ...props.displayedUtilityQuestionnaire,
                near_miss: null,
              })
            }
          >
            Invalidate Reviewer Utility Questionnaire
          </button>
          {props.canEditActiveStep ? (
            <button type="button" onClick={() => void props.onSubmitUtilityQuestionnaire()}>
              Submit Utility Questionnaire
            </button>
          ) : null}
          {props.validation.message ? <div>{props.validation.message}</div> : null}
        </div>
      );
    }
    return <div data-tutorial-anchor="reviewer-plan-drawer">Reviewer Plan</div>;
  },
}));

describe("TutorialPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    scrolledAnchorIds.length = 0;
    currentSectionId = "dashboard";
    currentSearch = { step: "dashboard_overview" };
    currentLocationState = undefined;
    previewSurfaceRect = { left: 64, top: 112, width: 1120, height: 720 };
    useProtectedPageMock.mockReturnValue({
      isLoading: false,
      isAuthenticated: true,
      data: { id: "user-1" },
    });
    Object.defineProperty(window, "innerWidth", {
      configurable: true,
      writable: true,
      value: 1400,
    });
    Object.defineProperty(window, "innerHeight", {
      configurable: true,
      writable: true,
      value: 960,
    });
    Object.defineProperty(globalThis, "ResizeObserver", {
      configurable: true,
      writable: true,
      value: class ResizeObserver {
        observe() {}
        disconnect() {}
        unobserve() {}
      },
    });
    Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {
      configurable: true,
      value: scrollIntoViewMock,
    });
    Object.defineProperty(HTMLElement.prototype, "scrollTo", {
      configurable: true,
      value: scrollToMock,
    });
    Object.defineProperty(HTMLElement.prototype, "getBoundingClientRect", {
      configurable: true,
      value: function getBoundingClientRect(this: HTMLElement) {
        if (this.getAttribute("data-testid") === "tutorial-preview-surface") {
          return makeRect(previewSurfaceRect);
        }
        if (this.classList.contains("tutorial-annotation-card")) {
          const left = Number.parseFloat(this.style.left || "912");
          const top = Number.parseFloat(this.style.top || "176");
          const width = Number.parseFloat(this.style.width || "320");
          return makeRect({ left, top, width, height: 220 });
        }
        const anchorId = this.dataset.tutorialAnchor;
        if (anchorId) {
          return makeRect(tutorialAnchorRect(anchorId));
        }
        return makeRect({ left: 0, top: 0, width: 160, height: 40 });
      },
    });
  });

  it("navigates between sections and exits using URL-driven tutorial state", () => {
    currentSectionId = "anes_c";
    currentSearch = { step: "reviewer_utility_questionnaire" };
    currentLocationState = { tutorialReturnHref: "/cases/CASE-1001?persona=rater" };

    render(<TutorialPage />);

    fireEvent.change(screen.getByLabelText("Tutorial Step"), {
      target: { value: "anes_d:reviewer_eligibility" },
    });
    expect(navigateMock).toHaveBeenCalledWith(
      expect.objectContaining({
        to: "/tutorial/$sectionId",
        params: { sectionId: "anes_d" },
        search: { step: "reviewer_eligibility" },
      }),
    );
    expect(resolveNavigateState(navigateMock.mock.calls[0]?.[0]?.state)).toEqual({
      tutorialReturnHref: "/cases/CASE-1001?persona=rater",
    });

    navigateMock.mockClear();
    fireEvent.click(screen.getByRole("button", { name: "Start from beginning" }));
    expect(navigateMock).toHaveBeenCalledWith(
      expect.objectContaining({
        to: "/tutorial/$sectionId",
        params: { sectionId: "dashboard" },
        search: { step: "dashboard_overview" },
      }),
    );
    expect(resolveNavigateState(navigateMock.mock.calls[0]?.[0]?.state)).toEqual({
      tutorialReturnHref: "/cases/CASE-1001?persona=rater",
    });

    navigateMock.mockClear();
    fireEvent.click(screen.getByRole("button", { name: "Exit Tutorial" }));
    expect(navigateMock).toHaveBeenCalledWith({
      href: "/cases/CASE-1001?persona=rater",
    });
  });

  it("advances through the ordered tutorial sequence", () => {
    currentLocationState = { tutorialReturnHref: "/" };
    render(<TutorialPage />);

    expect(screen.getByRole("button", { name: "Back" })).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(navigateMock).toHaveBeenCalledWith(
      expect.objectContaining({
        to: "/tutorial/$sectionId",
        params: { sectionId: "dashboard" },
        search: { step: "dashboard_task_lists" },
      }),
    );
    expect(resolveNavigateState(navigateMock.mock.calls[0]?.[0]?.state)).toEqual({
      tutorialReturnHref: "/",
    });
  });

  it("redirects invalid tutorial sections to the dashboard section", async () => {
    currentSectionId = "not-a-real-section";
    currentSearch = { step: "reviewer_plan" };

    render(<TutorialPage />);

    await waitFor(() => {
      expect(navigateMock).toHaveBeenCalledWith({
        to: "/tutorial/$sectionId",
        params: { sectionId: "dashboard" },
        search: { step: "dashboard_overview" },
        replace: true,
      });
    });
  });

  it("matches the dashboard overview without a subtitle and with current task identity labels", () => {
    render(<TutorialPage />);

    const topRail = screen.getByTestId("tutorial-top-rail");
    expect(topRail).toBeInTheDocument();
    const stepPicker = screen.getByLabelText("Tutorial Step") as HTMLSelectElement;
    expect(stepPicker.options.length).toBe(17);
    expect(stepPicker.options[0]?.text).toBe("Task Dashboard");
    expect(stepPicker.value).toBe("dashboard:dashboard_overview");
    expect(screen.getAllByText("MT · 2030-03-07 · General Surgery").length).toBeGreaterThan(0);
    expect(screen.getByText("AR · 2030-02-28 · General Surgery")).toBeInTheDocument();
    expect(screen.getAllByText("Case ID CASE-1001").length).toBeGreaterThan(0);
    expect(screen.getByText("Task ID TASK-A-1001")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Anes-A, 1 pending task" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("button", { name: "Anes-A, 1 completed task" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.queryByText("Task ID TASK-B-1001")).not.toBeInTheDocument();

    const pendingTask = screen.getByTestId("tutorial-task-A-TASK-A-1001");
    expect(pendingTask).toHaveAttribute("data-dashboard-nav-item", "task");
    expect(pendingTask).toHaveAttribute("data-dashboard-nav-section", "pending");
    expect(pendingTask).toHaveAttribute("data-dashboard-nav-role", "A");
    expect(pendingTask).toHaveAttribute("data-dashboard-nav-index", "0");
    expect(pendingTask).toHaveAccessibleName(
      "MT · 2030-03-07 · General Surgery · CASE-1001 · In Progress · Manual Chart Review & Plan",
    );

    const expectPendingReviewerTaskNavigation = (
      role: "B" | "C" | "D",
      sectionId: "anes_b" | "anes_c" | "anes_d",
      taskId: string,
    ) => {
      navigateMock.mockClear();
      fireEvent.click(screen.getByRole("button", { name: `Anes-${role}, 1 pending task` }));
      fireEvent.click(screen.getByTestId(`tutorial-task-${role}-${taskId}`));
      expect(navigateMock).toHaveBeenCalledWith(
        expect.objectContaining({
          params: { sectionId },
          search: { step: "reviewer_eligibility" },
        }),
      );
    };

    expectPendingReviewerTaskNavigation("B", "anes_b", "TASK-B-1001");
    expectPendingReviewerTaskNavigation("C", "anes_c", "TASK-C-1001");
    expectPendingReviewerTaskNavigation("D", "anes_d", "TASK-D-1001");
  });

  it("collapses and expands the tutorial instruction card", () => {
    render(<TutorialPage />);

    const annotation = screen.getByTestId("tutorial-annotation-card");
    const instruction =
      "Select a row to focus a block. Pending Tasks and Completed Tasks update to that block only.";

    expect(within(annotation).getByText(instruction)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Collapse tutorial instructions" }));
    expect(screen.getByRole("button", { name: "Expand tutorial instructions" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    expect(annotation).toHaveClass("is-collapsed");
    expect(within(annotation).queryByText(instruction)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Expand tutorial instructions" }));
    expect(screen.getByRole("button", { name: "Collapse tutorial instructions" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(annotation).not.toHaveClass("is-collapsed");
    expect(within(annotation).getByText(instruction)).toBeInTheDocument();
  });

  it("reopens the tutorial instruction card when the tutorial section changes with the same step id", () => {
    currentSectionId = "anes_b";
    currentSearch = { step: "reviewer_plan" };
    const { rerender } = render(<TutorialPage />);

    const annotation = screen.getByTestId("tutorial-annotation-card");
    fireEvent.click(screen.getByRole("button", { name: "Collapse tutorial instructions" }));
    expect(annotation).toHaveClass("is-collapsed");

    currentSectionId = "anes_c";
    currentSearch = { step: "reviewer_plan" };
    rerender(<TutorialPage />);

    expect(screen.getByRole("button", { name: "Collapse tutorial instructions" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(annotation).not.toHaveClass("is-collapsed");
  });

  it("changes the tutorial task panels when a different dashboard block is selected", () => {
    render(<TutorialPage />);

    expect(screen.getAllByText("MT · 2030-03-07 · General Surgery").length).toBeGreaterThan(0);
    expect(screen.getAllByText("AR · 2030-02-28 · General Surgery").length).toBeGreaterThan(0);

    const block2Row = screen
      .getAllByText("Block 2")
      .map((element) => element.closest("tr"))
      .find((element): element is HTMLTableRowElement => element instanceof HTMLTableRowElement);

    expect(block2Row).toBeDefined();
    if (!block2Row) {
      throw new Error("Expected Block 2 row");
    }
    fireEvent.click(block2Row);

    expect(screen.getAllByText("Block 2").length).toBeGreaterThan(0);
    expect(screen.getByText("JL · 2030-03-14 · Urology")).toBeInTheDocument();
    expect(screen.queryByText("NK · 2030-03-14 · Vascular Surgery")).not.toBeInTheDocument();
    expect(screen.queryByText("PM · 2030-03-15 · Thoracic Surgery")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Anes-A, 1 pending task" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    fireEvent.click(screen.getByRole("button", { name: "Anes-B, 1 pending task" }));
    expect(screen.getByText("NK · 2030-03-14 · Vascular Surgery")).toBeInTheDocument();
    expect(screen.queryByText("JL · 2030-03-14 · Urology")).not.toBeInTheDocument();
    expect(screen.queryByText("PM · 2030-03-15 · Thoracic Surgery")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Anes-D, 1 pending task" }));
    expect(screen.getByText("PM · 2030-03-15 · Thoracic Surgery")).toBeInTheDocument();
    expect(screen.queryByText("NK · 2030-03-14 · Vascular Surgery")).not.toBeInTheDocument();

    expect(screen.getByText("DW · 2030-03-11 · ENT")).toBeInTheDocument();
    expect(screen.queryAllByText("MT · 2030-03-07 · General Surgery")).toHaveLength(0);
    expect(screen.queryAllByText("AR · 2030-02-28 · General Surgery")).toHaveLength(0);
  });

  it("activates the create-case button spotlight on the dashboard tutorial step", async () => {
    currentSearch = { step: "dashboard_create_case" };

    render(<TutorialPage />);

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Create new Anes-A case" })).toHaveAttribute(
        "data-tutorial-active",
        "true",
      );
    });
  });

  it("shows role rails and role-specific completed empty states on the tutorial dashboard", () => {
    currentSectionId = "dashboard";
    currentSearch = { step: "dashboard_task_lists" };

    render(<TutorialPage />);

    expect(screen.getByRole("button", { name: "Anes-A, 1 pending task" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Anes-B, 1 pending task" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Anes-C, 1 pending task" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Anes-D, 1 pending task" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Anes-A, 1 completed task" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.queryByText("No completed Anes-C tasks yet.")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Anes-C, 0 completed tasks" }));
    expect(screen.getByText("No completed Anes-C tasks yet.")).toBeInTheDocument();
    expect(screen.queryByText("No completed Anes-D tasks yet.")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Anes-D, 0 completed tasks" }));
    expect(screen.getByText("No completed Anes-D tasks yet.")).toBeInTheDocument();
    expect(screen.queryByText("No completed Anes-C tasks yet.")).not.toBeInTheDocument();
  });

  it("validates required new-case fields before continuing the tutorial workflow", () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_new_case" };

    render(<TutorialPage />);

    fireEvent.change(screen.getByPlaceholderText("Patient MRN"), {
      target: { value: "" },
    });
    fireEvent.change(screen.getByPlaceholderText("Procedure name"), {
      target: { value: "" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create case" }));

    expect(
      screen.getByText(
        "Complete the required fields: Patient MRN, Procedure name",
      ),
    ).toBeInTheDocument();
    expect(navigateMock).not.toHaveBeenCalled();
  });

  it("blocks underage tutorial case creation based on patient DOB", () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_new_case" };

    render(<TutorialPage />);

    fireEvent.change(document.querySelector('input[name="patient_dob"]') as HTMLElement, {
      target: { value: "2015-08-14" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create case" }));

    expect(
      screen.getByText(
        "Patients under age 18 are excluded from the study and cannot be entered.",
      ),
    ).toBeInTheDocument();
    expect(toastSuccessMock).not.toHaveBeenCalled();
  });

  it("shows the duplicate-case modal after the seeded tutorial case already exists in-session", () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_new_case" };

    render(<TutorialPage />);

    fireEvent.click(screen.getByRole("button", { name: "Create case" }));
    expect(toastSuccessMock).toHaveBeenCalledWith("Created case CASE-1001.");

    fireEvent.click(screen.getByRole("button", { name: "Create case" }));

    expect(screen.getByText("Possible Duplicate Case")).toBeInTheDocument();
    expect(screen.getByText("Open Existing Case")).toBeInTheDocument();
  });

  it("shows the repeat Anes-A reminder on a second non-duplicate tutorial case creation", () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_new_case" };

    render(<TutorialPage />);

    fireEvent.click(screen.getByRole("button", { name: "Create case" }));
    fireEvent.change(screen.getByPlaceholderText("Patient MRN"), {
      target: { value: "MRN-100201" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create case" }));

    expect(screen.getByText("Anes-A Case Entry Reminder")).toBeInTheDocument();
    expect(screen.getByText("Proceed with Case Creation")).toBeInTheDocument();
  });

  it("blocks Manual Chart Review completion until unresolved sections are fixed", () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_manual_chart_review" };

    render(<TutorialPage />);

    fireEvent.click(screen.getByRole("button", { name: "Invalidate Manual Chart Review" }));
    fireEvent.click(
      within(screen.getByTestId("page-layout-MT · 2030-03-07 · General Surgery")).getByRole(
        "button",
        { name: "Submit Manual Chart Review & Plan" },
      ),
    );

    expect(
      screen.getAllByText(/Complete or mark blank: Patient Info/).length,
    ).toBeGreaterThan(0);
    expect(navigateMock).not.toHaveBeenCalled();
  });

  it("requires a non-empty anesthetic plan and then shows the real lock confirmation modal", () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_manual_chart_review" };

    render(<TutorialPage />);

    fireEvent.change(screen.getByLabelText("Anesthetic Plan"), {
      target: { value: "" },
    });
    fireEvent.click(
      within(screen.getByTestId("page-layout-MT · 2030-03-07 · General Surgery")).getByRole(
        "button",
        { name: "Submit Manual Chart Review & Plan" },
      ),
    );
    expect(screen.queryByTestId("plan-lock-confirmation-modal")).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Anesthetic Plan"), {
      target: { value: "Updated initial plan text" },
    });
    fireEvent.click(
      within(screen.getByTestId("page-layout-MT · 2030-03-07 · General Surgery")).getByRole(
        "button",
        { name: "Submit Manual Chart Review & Plan" },
      ),
    );
    expect(screen.getByTestId("plan-lock-confirmation-modal")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Yes" }));

    expect(navigateMock).toHaveBeenCalledWith(
      expect.objectContaining({
        params: { sectionId: "anes_a" },
        search: { step: "anes_a_chat_ehr_chart_review" },
      }),
    );
  });

  it("shows the updated-plan confirmation modal before advancing", () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_updated_plan" };

    render(<TutorialPage />);

    fireEvent.click(
      screen.getByRole("button", { name: "Submit Updated Anesthetic Plan" }),
    );
    expect(screen.getByText("Submit Anesthetic Plan")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Yes" }));

    expect(navigateMock).toHaveBeenCalledWith(
      expect.objectContaining({
        params: { sectionId: "anes_a" },
        search: { step: "anes_a_utility_questionnaire" },
      }),
    );
  });

  it("blocks ChatEHR completion when raw text is missing", () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_chat_ehr_chart_review" };

    render(<TutorialPage />);

    fireEvent.click(screen.getByRole("button", { name: "Input ChatEHR Response" }));
    fireEvent.change(screen.getByTestId("chat-ehr-raw-text"), {
      target: { value: "" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Complete ChatEHR Chart Review" }));

    expect(
      screen.getByText(/Open ChatEHR Raw Data and paste the raw output\./),
    ).toBeInTheDocument();
  });

  it("blocks ChatEHR completion when lookback selection is missing or invalid", () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_chat_ehr_chart_review" };

    const view = render(<TutorialPage />);

    fireEvent.click(screen.getByRole("button", { name: "Clear Lookback" }));
    fireEvent.click(screen.getByRole("button", { name: "Complete ChatEHR Chart Review" }));
    expect(
      screen.getByText(/Choose the ChatEHR time lookback period\./),
    ).toBeInTheDocument();

    view.unmount();
    render(<TutorialPage />);

    fireEvent.click(screen.getByRole("button", { name: "Set Invalid Custom Lookback" }));
    fireEvent.click(screen.getByRole("button", { name: "Complete ChatEHR Chart Review" }));
    expect(
      screen.getByText(/Custom lookback start date must be on or before the end date\./),
    ).toBeInTheDocument();
  });

  it("blocks ChatEHR completion when parsed sections are unresolved", () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_chat_ehr_chart_review" };

    render(<TutorialPage />);

    fireEvent.click(screen.getByRole("button", { name: "Invalidate Chat Section" }));
    fireEvent.click(screen.getByRole("button", { name: "Complete ChatEHR Chart Review" }));

    expect(screen.getByText(/Complete or mark blank: Patient Info/)).toBeInTheDocument();
  });

  it("validates the Anes-A utility questionnaire and then hands off to the reviewer tutorial", () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_utility_questionnaire" };

    const view = render(<TutorialPage />);

    fireEvent.click(
      screen.getByRole("button", { name: "Invalidate Anes-A Questionnaire" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Submit Questionnaire" }));
    expect(screen.getByText(/Choose a Near Miss response\./)).toBeInTheDocument();

    view.unmount();
    render(<TutorialPage />);

    fireEvent.click(screen.getByRole("button", { name: "Submit Questionnaire" }));
    expect(toastSuccessMock).toHaveBeenCalledWith("Case submitted.");
    expect(navigateMock).toHaveBeenCalledWith(
      expect.objectContaining({
        params: { sectionId: "anes_b" },
        search: { step: "reviewer_eligibility" },
      }),
    );
  });

  it("returns from the reviewer eligibility gate to the tutorial dashboard", () => {
    currentSectionId = "anes_b";
    currentSearch = { step: "reviewer_eligibility" };

    render(<TutorialPage />);

    fireEvent.click(screen.getByTestId("review-attestation-dashboard"));

    expect(navigateMock).toHaveBeenCalledWith(
      expect.objectContaining({
        to: "/tutorial/$sectionId",
        params: { sectionId: "dashboard" },
        search: { step: "dashboard_overview" },
      }),
    );
  });

  it("shows the reviewer eligibility gate first, then keeps Skip Case linear inside the tutorial", () => {
    currentSectionId = "anes_b";
    currentSearch = { step: "reviewer_eligibility" };

    render(<TutorialPage />);

    expect(screen.getByText("Eligibility Review Required")).toBeInTheDocument();
    expect(screen.getByTestId("review-attestation-dashboard")).toHaveTextContent("Task Dashboard");
    expect(screen.getByTestId("review-attestation-skip")).toHaveTextContent("Skip Case");
    expect(screen.getByTestId("review-attestation-continue")).toHaveTextContent("Continue");
    expect(screen.getByText(/adequate clinical expertise for this case/i)).toBeInTheDocument();
    expect(screen.getByText("Case info")).toBeInTheDocument();
    expect(screen.getByRole("note", { name: "Tutorial note" })).toHaveTextContent(
      /In Tutorial, Continue advances to the plan workspace\./i,
    );

    fireEvent.click(screen.getByTestId("review-attestation-skip"));
    expect(screen.getByText("Explain why you need to skip this case.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByText("Eligibility Review Required")).toBeInTheDocument();
    expect(screen.getByTestId("review-attestation-continue")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("review-attestation-continue"));

    expect(screen.getByRole("button", { name: "Skip Case" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Skip Case" }));
    const confirmSkipButton = screen.getByTestId("confirm-skip-case");
    const priorCareReason = screen.getByLabelText(
      /Cannot provide unbiased assessment because I have previously taken care of this patient/i,
    );
    const insufficientExpertiseReason = screen.getByLabelText(
      /Cannot accurately assess because case is out of my scope of practice/i,
    );
    const justification = screen.getByTestId("skip-case-reason");

    expect(confirmSkipButton).toBeDisabled();
    expect(priorCareReason).toBeChecked();
    expect(insufficientExpertiseReason).not.toBeChecked();
    expect(screen.getByText("Case info")).toBeInTheDocument();
    expect(screen.getByRole("note", { name: "Tutorial note" })).toHaveTextContent(
      /In Tutorial, Skip Case continues the tutorial\./i,
    );

    fireEvent.click(insufficientExpertiseReason);
    expect(insufficientExpertiseReason).toBeChecked();

    fireEvent.change(justification, { target: { value: "   " } });
    expect(confirmSkipButton).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByText("Explain why you need to skip this case.")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Skip Case" }));
    expect(screen.getByTestId("confirm-skip-case")).toBeDisabled();
    fireEvent.change(screen.getByTestId("skip-case-reason"), {
      target: { value: "Outside my scope for this case." },
    });
    expect(screen.getByTestId("confirm-skip-case")).toBeEnabled();

    fireEvent.click(screen.getByRole("button", { name: "Skip Case and Request Reassignment" }));

    expect(toastInfoMock).not.toHaveBeenCalled();
    expect(navigateMock).toHaveBeenCalledWith(
      expect.objectContaining({
        params: { sectionId: "anes_b" },
        search: { step: "reviewer_plan" },
      }),
    );
    expect(screen.getByText("Reviewer Plan")).toBeInTheDocument();
  });

  it("shows the reviewer plan lock confirmation modal before advancing", () => {
    currentSectionId = "anes_b";
    currentSearch = { step: "reviewer_plan" };

    render(<TutorialPage />);

    fireEvent.click(screen.getByRole("button", { name: "Submit Anesthetic Plan" }));
    expect(screen.getByTestId("plan-lock-confirmation-modal")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Yes" }));

    expect(navigateMock).toHaveBeenCalledWith(
      expect.objectContaining({
        params: { sectionId: "anes_b" },
        search: { step: "reviewer_utility_questionnaire" },
      }),
    );
  });

  it("validates and submits the reviewer utility questionnaire", () => {
    currentSectionId = "anes_b";
    currentSearch = { step: "reviewer_utility_questionnaire" };

    const view = render(<TutorialPage />);

    fireEvent.click(
      screen.getByRole("button", { name: "Invalidate Reviewer Utility Questionnaire" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Submit Utility Questionnaire" }));
    expect(screen.getByText(/Choose a Near Miss response\./)).toBeInTheDocument();

    view.unmount();
    render(<TutorialPage />);

    fireEvent.click(screen.getByRole("button", { name: "Submit Utility Questionnaire" }));
    expect(toastSuccessMock).toHaveBeenCalledWith("Task submitted.");
    expect(navigateMock).toHaveBeenCalledWith(
      expect.objectContaining({
        params: { sectionId: "anes_c" },
        search: { step: "reviewer_eligibility" },
      }),
    );
  });

  it("validates and submits the reviewer efficiency questionnaire without leaving the tutorial", () => {
    currentSectionId = "anes_d";
    currentSearch = { step: "reviewer_efficiency_questionnaire" };

    const view = render(<TutorialPage />);

    fireEvent.click(
      screen.getByRole("button", { name: "Invalidate Efficiency Questionnaire" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Submit Questionnaire" }));
    expect(
      screen.getByText(/Choose whether additional manual chart review was required\./),
    ).toBeInTheDocument();

    view.unmount();
    render(<TutorialPage />);

    navigateMock.mockClear();
    fireEvent.click(screen.getByRole("button", { name: "Submit Questionnaire" }));
    expect(toastSuccessMock).toHaveBeenCalledWith("Task submitted.");
    expect(navigateMock).not.toHaveBeenCalled();
    expect(
      screen.queryByRole("button", { name: "Submit Questionnaire" }),
    ).not.toBeInTheDocument();
  });

  it("renders Anes-D efficiency guidance without reviewer utility content", () => {
    currentSectionId = "anes_d";
    currentSearch = { step: "reviewer_efficiency_questionnaire" };

    render(<TutorialPage />);

    const stepPicker = screen.getByLabelText("Tutorial Step") as HTMLSelectElement;
    expect(stepPicker.value).toBe("anes_d:reviewer_efficiency_questionnaire");
    expect(stepPicker.options[stepPicker.selectedIndex]?.text).toBe("Anes-D: Efficiency Questionnaire");
    expect(screen.getByText("ChatEHR Chart Review")).toBeInTheDocument();
    expect(screen.getAllByText("Efficiency Questionnaire").length).toBeGreaterThan(0);
    expect(screen.queryByText(/^Utility Questionnaire$/)).not.toBeInTheDocument();
    expect(screen.queryByText("Comparison Table")).not.toBeInTheDocument();
  });

  it("highlights the Step 17 efficiency questionnaire editor as the cutout target", async () => {
    currentSectionId = "anes_d";
    currentSearch = { step: "reviewer_efficiency_questionnaire" };

    render(<TutorialPage />);

    await waitFor(() => {
      expect(
        document.querySelector(
          '[data-tutorial-anchor="reviewer-efficiency-questionnaire-editor"][data-tutorial-cutout-target="true"]',
        ),
      ).not.toBeNull();
    });
    expect(
      document.querySelector(
        '[data-tutorial-anchor="reviewer-efficiency-questionnaire-panel"][data-tutorial-cutout-target="true"]',
      ),
    ).toBeNull();
  });

  it("keeps the tutorial rail visible while rendering the native Anes-A workflow header", () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_manual_chart_review" };

    render(<TutorialPage />);

    const stepPicker = screen.getByLabelText("Tutorial Step") as HTMLSelectElement;
    expect(stepPicker.value).toBe("anes_a:anes_a_manual_chart_review");
    expect(stepPicker.options[stepPicker.selectedIndex]?.text).toBe("Anes-A: Manual Chart Review & Plan");
    expect(
      screen.getByRole("heading", { name: "MT · 2030-03-07 · General Surgery" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Workflow status")).toBeInTheDocument();
    expect(screen.getByText("Submitted")).toBeInTheDocument();
  });

  it("matches the live Anes-A manual chart review view by omitting the top context panels", () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_manual_chart_review" };

    render(<TutorialPage />);

    expect(screen.queryByText("Case info")).not.toBeInTheDocument();
    expect(screen.queryByText(/^Timer$/)).not.toBeInTheDocument();
    expect(screen.getByText("Case workflow manual_chart_review")).toBeInTheDocument();
  });

  it("uses the live Anes-A drawer help copy on the tutorial manual review step", () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_manual_chart_review" };

    render(<TutorialPage />);

    expect(
      screen.getByText(
        "Use the Manual Chart Review to draft your Anesthetic Plan. Drag the drawer's top edge to resize it, or use the upper-right max/restore button for a quick height change. Both are submitted together from this workspace.",
      ),
    ).toBeInTheDocument();
  });

  it("matches the live reviewer workflow preview by omitting inline context panels", () => {
    currentSectionId = "anes_d";
    currentSearch = { step: "reviewer_plan" };

    render(<TutorialPage />);

    expect(screen.queryByText("Case info")).not.toBeInTheDocument();
    expect(screen.queryByText(/^Timer$/)).not.toBeInTheDocument();
    expect(screen.getByText("Submitted")).toBeInTheDocument();
    expect(screen.getByText("ChatEHR Chart Review")).toBeInTheDocument();
    expect(screen.queryByText("Comparison Table")).not.toBeInTheDocument();
  });

  it("renders Anes-B tutorial-specific titles and collapses the plan drawer on the utility questionnaire", () => {
    currentSectionId = "anes_b";
    currentSearch = { step: "reviewer_plan" };

    const view = render(<TutorialPage />);

    const stepPicker = screen.getByLabelText("Tutorial Step") as HTMLSelectElement;
    expect(stepPicker.value).toBe("anes_b:reviewer_plan");
    expect(stepPicker.options[stepPicker.selectedIndex]?.text).toBe("Anes-B: Anesthetic Plan");
    expect(screen.getByText("Comparison Table")).toBeInTheDocument();
    expect(
      document.querySelector('[data-tutorial-anchor="reviewer-plan-drawer"][data-expanded]'),
    ).toHaveAttribute("data-expanded", "true");

    currentSearch = { step: "reviewer_utility_questionnaire" };
    view.rerender(<TutorialPage />);

    const utilityStepPicker = screen.getByLabelText("Tutorial Step") as HTMLSelectElement;
    expect(utilityStepPicker.value).toBe("anes_b:reviewer_utility_questionnaire");
    expect(utilityStepPicker.options[utilityStepPicker.selectedIndex]?.text).toBe(
      "Anes-B: Utility Questionnaire",
    );
    expect(screen.queryByText("Comparison Table")).not.toBeInTheDocument();
    expect(screen.queryByText("ChatEHR Chart Review")).not.toBeInTheDocument();
    expect(
      document.querySelector('[data-tutorial-anchor="reviewer-plan-drawer"][data-expanded]'),
    ).toHaveAttribute("data-expanded", "false");
  });

  it("starts the reviewer plan drawer closed on Anes-C and Anes-D questionnaire steps", () => {
    currentSectionId = "anes_c";
    currentSearch = { step: "reviewer_utility_questionnaire" };

    const view = render(<TutorialPage />);

    expect(
      document.querySelector('[data-tutorial-anchor="reviewer-plan-drawer"][data-expanded]'),
    ).toHaveAttribute("data-expanded", "false");

    currentSectionId = "anes_d";
    currentSearch = { step: "reviewer_efficiency_questionnaire" };
    view.rerender(<TutorialPage />);

    expect(
      document.querySelector('[data-tutorial-anchor="reviewer-plan-drawer"][data-expanded]'),
    ).toHaveAttribute("data-expanded", "false");
  });

  it("keeps full rail button labels accessible while using icon controls", () => {
    currentSectionId = "anes_c";
    currentSearch = { step: "reviewer_plan" };

    render(<TutorialPage />);

    const restartButton = screen.getByRole("button", { name: "Start from beginning" });
    expect(restartButton).toBeInTheDocument();
    expect(restartButton).toHaveAttribute("title", "Start from beginning");

    const exitButton = screen.getByRole("button", { name: "Exit Tutorial" });
    expect(exitButton).toBeInTheDocument();
    expect(exitButton).toHaveAttribute("title", "Exit Tutorial");

    expect(screen.queryByText("Start over")).toBeNull();
    expect(screen.queryByText(/^Exit$/)).toBeNull();
  });

  it("anchors the Anes-A updated plan tutorial step to the drawer and collapses it on the questionnaire step", () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_updated_plan" };

    const view = render(<TutorialPage />);

    const updatedPlanDrawer = document.querySelector(
      '[data-tutorial-anchor="anes-a-updated-plan-drawer"]',
    );
    expect(updatedPlanDrawer).not.toBeNull();
    expect(updatedPlanDrawer).toHaveAttribute("data-expanded", "true");

    currentSearch = { step: "anes_a_utility_questionnaire" };
    view.rerender(<TutorialPage />);

    const questionnaireDrawer = document.querySelector(
      '[data-tutorial-anchor="anes-a-updated-plan-drawer"]',
    );
    expect(questionnaireDrawer).not.toBeNull();
    expect(questionnaireDrawer).toHaveAttribute("data-expanded", "false");
    expect(screen.getByText("Case workflow utility_questionnaire")).toBeInTheDocument();
  });

  it("renders the subset workflow note in a separate note card instead of the main popover", () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_updated_plan" };

    render(<TutorialPage />);

    const note = screen.getByRole("note", { name: "Tutorial note" });
    expect(note).toHaveTextContent(
      "This step is only performed for a subset of Anes-A cases. Most Anes-A cases end after the ChatEHR Chart Review step.",
    );
    expect(document.querySelector(".tutorial-annotation-card")?.textContent ?? "").not.toContain(
      "NOTE:",
    );
  });

  it("renders the dashboard note in the separate tutorial note card on step 1", () => {
    currentSectionId = "dashboard";
    currentSearch = { step: "dashboard_overview" };

    render(<TutorialPage />);

    expect(screen.getByRole("note", { name: "Tutorial note" })).toHaveTextContent(
      "Use the top rail to move between tutorial steps.",
    );
  });

  it("renders the tutorial annotation inline between the rail and preview", async () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_manual_chart_review" };

    render(<TutorialPage />);

    const routeShell = document.querySelector(".tutorial-route-shell");
    const topRail = screen.getByTestId("tutorial-top-rail");
    const card = await screen.findByTestId("tutorial-annotation-card");
    const previewSurface = screen.getByTestId("tutorial-preview-surface");

    expect(routeShell?.children[0]).toBe(topRail);
    expect(routeShell?.children[1]).toBe(card);
    expect(routeShell?.children[2]).toBe(previewSurface);
  });

  it("uses the dedicated manual chart review highlight anchor and cutout", async () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_manual_chart_review" };

    render(<TutorialPage />);

    await waitFor(() => {
      expect(
        document.querySelector('[data-tutorial-anchor="anes-a-manual-chart-review-value-column"]'),
      ).toHaveAttribute("data-tutorial-active", "true");
    });

    const manualEditor = document.querySelector(
      '[data-tutorial-anchor="anes-a-manual-sections-editor"]',
    );
    const valueColumn = document.querySelector(
      '[data-tutorial-anchor="anes-a-manual-chart-review-value-column"]',
    );
    const previewSurface = screen.getByTestId("tutorial-preview-surface");

    expect(manualEditor).not.toHaveAttribute("data-tutorial-active");
    expect(valueColumn).toHaveAttribute("data-tutorial-active", "true");
    expect(valueColumn).toHaveAttribute("data-tutorial-cutout-target", "true");
    expect(previewSurface).toHaveAttribute("data-tutorial-cutout-active", "true");
  });

  it("does not auto-scroll custom tutorial anchors on initial render", async () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_chat_ehr_chart_review" };

    render(<TutorialPage />);

    await waitFor(() => {
      expect(screen.getByTestId("tutorial-annotation-card")).toBeInTheDocument();
    });

    expect(scrollIntoViewMock).not.toHaveBeenCalled();
    expect(scrolledAnchorIds).not.toContain("anes-a-chat-instructions-panel");
    expect(scrolledAnchorIds).not.toContain("anes-a-chat-sections-editor");
  });

  it("resets preview scroll position when the tutorial step changes", () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_manual_chart_review" };

    const view = render(<TutorialPage />);
    scrollToMock.mockClear();

    currentSearch = { step: "anes_a_updated_plan" };
    view.rerender(<TutorialPage />);

    expect(scrollToMock).toHaveBeenCalled();
  });

  it("keeps Step 7 at the top instead of auto-scrolling to the ChatEHR Instructions panel", async () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_chat_ehr_chart_review" };

    render(<TutorialPage />);

    await waitFor(() => {
      expect(scrollToMock).toHaveBeenCalled();
    });
    expect(scrollIntoViewMock).not.toHaveBeenCalled();
    expect(scrolledAnchorIds).not.toContain("anes-a-chat-instructions-panel");
  });

  it("keeps Step 5 at the top instead of auto-scrolling to the Manual Chart Review table", async () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_manual_chart_review" };

    render(<TutorialPage />);

    await waitFor(() => {
      expect(scrollToMock).toHaveBeenCalled();
    });
    expect(scrollIntoViewMock).not.toHaveBeenCalled();
    expect(scrolledAnchorIds).not.toContain("anes-a-manual-sections-editor");
  });

  it("scrolls Step 4 to the top of the new case form by default", async () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_new_case" };

    render(<TutorialPage />);

    await waitFor(() => {
      expect(scrollToMock).toHaveBeenCalled();
    });
    expect(scrollIntoViewMock).not.toHaveBeenCalled();
    expect(scrolledAnchorIds).not.toContain("tutorial-new-case-form");
  });

  it("keeps Step 9 at the top instead of auto-scrolling to the utility questionnaire panel", async () => {
    currentSectionId = "anes_a";
    currentSearch = { step: "anes_a_utility_questionnaire" };

    render(<TutorialPage />);

    await waitFor(() => {
      expect(scrollToMock).toHaveBeenCalled();
    });
    expect(scrollIntoViewMock).not.toHaveBeenCalled();
    expect(scrolledAnchorIds).not.toContain("anes-a-utility-questionnaire-panel");
    expect(scrolledAnchorIds).not.toContain("anes-a-utility-questionnaire-editor");
  });

  it("keeps Step 14 at the top instead of auto-scrolling to the Anes-C utility questionnaire panel", async () => {
    currentSectionId = "anes_c";
    currentSearch = { step: "reviewer_utility_questionnaire" };

    render(<TutorialPage />);

    await waitFor(() => {
      expect(scrollToMock).toHaveBeenCalled();
    });
    expect(scrollIntoViewMock).not.toHaveBeenCalled();
    expect(scrolledAnchorIds).not.toContain("reviewer-utility-questionnaire-panel");
  });
});
