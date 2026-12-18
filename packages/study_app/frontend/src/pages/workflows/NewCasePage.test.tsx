import { QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../../api/client";
import { queryKeys } from "../../api/queryKeys";
import { createTestQueryClient } from "../../test/queryClient";
import type { NewCaseContextResponse } from "../../api/workflows";
import { formatDateLabel } from "../../pageUtils";
import { NewCasePage } from "./NewCasePage";

const navigateMock = vi.fn();
const createCaseMock = vi.fn();
const getNewCaseContextMock = vi.fn();
const listActiveRatersMock = vi.fn();
const useProtectedPageMock = vi.fn();
const toastSuccessMock = vi.fn();
const toastErrorMock = vi.fn();
const toastInfoMock = vi.fn();
const loadDraftCacheMock = vi.fn();
const saveDraftCacheMock = vi.fn();
const clearDraftCacheMock = vi.fn();

vi.mock("@tanstack/react-router", () => ({
  Link: (props: { children?: ReactNode; className?: string }) => (
    <a className={props.className} href="/tutorial/anes_a">
      {props.children}
    </a>
  ),
  useLocation: () => ({
    href: "/cases/new",
    pathname: "/cases/new",
    state: {},
  }),
  useNavigate: () => navigateMock,
}));

vi.mock("../../api/workflows", async () => {
  const actual = await vi.importActual<typeof import("../../api/workflows")>(
    "../../api/workflows",
  );
  return {
    ...actual,
    createCase: (...args: unknown[]) => createCaseMock(...args),
    getNewCaseContext: (...args: unknown[]) => getNewCaseContextMock(...args),
    listActiveRaters: (...args: unknown[]) => listActiveRatersMock(...args),
  };
});

vi.mock("../../hooks/useProtectedPage", () => ({
  useProtectedPage: () => useProtectedPageMock(),
}));

vi.mock("../../hooks/useOnlineStatus", () => ({
  useOnlineStatus: () => true,
}));

vi.mock("../../components/common/ToastProvider", () => ({
  useToast: () => ({
    success: toastSuccessMock,
    error: toastErrorMock,
    info: toastInfoMock,
  }),
}));

vi.mock("../../stores/draftCache", () => ({
  loadDraftCache: (...args: unknown[]) => loadDraftCacheMock(...args),
  saveDraftCache: (...args: unknown[]) => saveDraftCacheMock(...args),
  clearDraftCache: (...args: unknown[]) => clearDraftCacheMock(...args),
}));

vi.mock("../../components/HelpTip", () => ({
  HelpTip: () => null,
}));

vi.mock("../../components/common/PageScaffold", () => ({
  PageLayout: (props: {
    title: string;
    description?: string;
    children?: ReactNode;
    headerActions?: ReactNode;
    badge?: string | null;
    badges?: Array<string | { label: string }>;
    badgePlacement?: string;
  }) => (
    <div>
      <div data-testid="page-layout-badge-placement">
        {props.badgePlacement ?? ""}
      </div>
      {props.badges?.length ? (
        <div>
          {props.badges.map((badge) => (
            <span key={typeof badge === "string" ? badge : badge.label}>
              {typeof badge === "string" ? badge : badge.label}
            </span>
          ))}
        </div>
      ) : props.badge ? (
        <span>{props.badge}</span>
      ) : null}
      <h1>{props.title}</h1>
      {props.description ? <p>{props.description}</p> : null}
      {props.headerActions}
      {props.children}
    </div>
  ),
  FieldLabel: (props: { label: string }) => <span>{props.label}</span>,
  ActionButton: (props: {
    label: string;
    onClick?: () => void | Promise<void>;
    disabled?: boolean;
  }) => (
    <button
      type="button"
      onClick={() => void props.onClick?.()}
      disabled={props.disabled}
    >
      {props.label}
    </button>
  ),
  LoadingState: (props: { label?: string }) => (
    <div>{props.label ?? "loading"}</div>
  ),
  ValidationSummary: (props: { message: string | null }) =>
    props.message ? <div>{props.message}</div> : null,
}));

function buildNewCaseContextResponse(
  overrides: Partial<NewCaseContextResponse> = {},
): NewCaseContextResponse {
  return {
    anes_a_intake: {
      completed_case_count: 0,
      is_open: true,
      current_block: null,
      goal_case_count: 250,
      goal_pause_goal_case_count: null,
      message: "Anes-A intake is open.",
      reason: "open",
      resume_allowed: true,
    },
    specialty_counts: {},
    last_anes_a_case_created_at: null,
    last_anes_a_case_created_at_local_display: null,
    show_repeat_anes_a_case_reminder: false,
    ...overrides,
  };
}

function buildBlockedNewCaseContextResponse(
  message = "New Anes-A case creation is currently paused.",
  overrides: Record<string, unknown> = {},
): NewCaseContextResponse {
  return {
    ...buildNewCaseContextResponse(),
    anes_a_intake: {
      is_open: false,
      reason: "admin_paused",
      completed_case_count: 120,
      goal_case_count: 250,
      goal_pause_goal_case_count: null,
      resume_allowed: true,
      message,
      current_block: {
        id: "block-12",
        block_id: "BLOCK-12",
        display_label: "Block 12",
        start_at: "2026-04-01T07:00:00Z",
        end_at: "2026-04-08T07:00:00Z",
        phase: "phase_1_active",
        intake_enabled: false,
      },
      ...overrides,
    },
  } as NewCaseContextResponse;
}

function buildQueryClient() {
  return createTestQueryClient();
}

function renderPage() {
  const queryClient = buildQueryClient();
  return {
    queryClient,
    ...render(
      <QueryClientProvider client={queryClient}>
        <NewCasePage />
      </QueryClientProvider>,
    ),
  };
}

async function fillRequiredFields(
  container: HTMLElement,
  options: {
    caseClassification?: "outpatient_elective" | "inpatient_urgent" | "";
  } = {},
) {
  const caseClassification =
    options.caseClassification ?? "outpatient_elective";
  const patientMrnInput = await screen.findByPlaceholderText("Patient MRN");
  if (caseClassification) {
    fireEvent.click(
      screen.getByTestId(`create-case-classification-${caseClassification}`),
    );
  }
  fireEvent.change(patientMrnInput, {
    target: { value: "MRN-0001" },
  });
  fireEvent.change(screen.getByPlaceholderText("Patient first name"), {
    target: { value: "Alex" },
  });
  fireEvent.change(screen.getByPlaceholderText("Patient last name"), {
    target: { value: "Patient" },
  });
  const dateInputs =
    container.querySelectorAll<HTMLInputElement>('input[type="date"]');
  fireEvent.change(dateInputs[0], { target: { value: "1980-01-01" } });
  fireEvent.change(dateInputs[1], { target: { value: "2026-04-02" } });
  fireEvent.click(screen.getByRole("radio", { name: /General Surgery/i }));
  fireEvent.change(screen.getByPlaceholderText("Procedure name"), {
    target: { value: "Appendectomy" },
  });
  await waitFor(() => {
    expect(screen.getByText("Required")).toBeInTheDocument();
  });
}

describe("NewCasePage", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    useProtectedPageMock.mockReturnValue({
      isLoading: false,
      isAuthenticated: true,
      data: { id: "user-1" },
    });
    navigateMock.mockResolvedValue(undefined);
    createCaseMock.mockResolvedValue({
      id: "CASE001",
      case_id: "CASE001",
    });
    getNewCaseContextMock.mockResolvedValue(buildNewCaseContextResponse());
    loadDraftCacheMock.mockResolvedValue(undefined);
    saveDraftCacheMock.mockResolvedValue(undefined);
    clearDraftCacheMock.mockResolvedValue(undefined);
    listActiveRatersMock.mockResolvedValue([
      { id: "user-1", username: "rater1", display_name: "Rater One" },
      { id: "user-2", username: "rater2", display_name: "Rater Two" },
    ]);
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("requests title-inline badge placement for draft status badges", async () => {
    renderPage();

    expect(
      await screen.findByPlaceholderText("Patient MRN"),
    ).toBeInTheDocument();
    expect(screen.getByTestId("page-layout-badge-placement")).toHaveTextContent(
      "title-inline",
    );
  });

  it("shows a non-blocking reminder when the server flags a repeat procedure-date Anes-A case", async () => {
    vi.setSystemTime(new Date("2026-04-02T03:00:00Z"));
    getNewCaseContextMock.mockResolvedValue(
      buildNewCaseContextResponse({
        last_anes_a_case_created_at: "2026-04-01T15:45:00Z",
        last_anes_a_case_created_at_local_display: "Apr 01, 2026 08:45 AM PDT",
        show_repeat_anes_a_case_reminder: true,
      }),
    );
    const { container } = renderPage();

    await fillRequiredFields(container);
    fireEvent.click(screen.getByTestId("create-case-submit"));

    expect(
      await screen.findByText(
        /You already entered an Anes-A case for procedure date 4\/2\/2026\./,
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(/Apr 01, 2026 08:45 AM PDT/)).toBeInTheDocument();
    expect(getNewCaseContextMock).toHaveBeenCalledWith(
      expect.anything(),
      "2026-04-02",
    );
    expect(createCaseMock).not.toHaveBeenCalled();

    fireEvent.click(
      screen.getByRole("button", { name: "Proceed with Case Creation" }),
    );

    await waitFor(() => {
      expect(createCaseMock).toHaveBeenCalledTimes(1);
    });
    expect(createCaseMock.mock.calls[0]?.[0]).toEqual(
      expect.objectContaining({
        patient_mrn: "MRN-0001",
        patient_first_name: "Alex",
        patient_last_name: "Patient",
        patient_dob: "1980-01-01",
        case_classification: "outpatient_elective",
        procedure_date: "2026-04-02",
        surgical_specialty: "General Surgery",
        procedure_name: "Appendectomy",
        participant_user_ids: ["user-1"],
      }),
    );
  });

  it("shows an intake-block warning on load and keeps the local draft editable", async () => {
    getNewCaseContextMock.mockResolvedValue(
      buildBlockedNewCaseContextResponse(
        "Block 12 is closed to new Anes-A case intake.",
      ),
    );
    const { container } = renderPage();

    await fillRequiredFields(container);

    expect(
      await screen.findByRole("dialog", { name: "New Cases Creation Blocked" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Block 12 is closed to new Anes-A case intake.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByTestId("create-case-submit")).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Keep Editing Draft" }));

    await waitFor(() => {
      expect(screen.queryByText("Keep Editing Draft")).not.toBeInTheDocument();
    });
    expect(screen.getByPlaceholderText("Patient MRN")).toHaveValue("MRN-0001");
    expect(screen.getByPlaceholderText("Procedure name")).toHaveValue(
      "Appendectomy",
    );
    expect(createCaseMock).not.toHaveBeenCalled();
  });

  it("shows an inline DOB blocker when a confirmed create is rejected for an underage patient", async () => {
    getNewCaseContextMock.mockResolvedValue(
      buildNewCaseContextResponse({
        last_anes_a_case_created_at: "2026-04-01T22:35:00Z",
        last_anes_a_case_created_at_local_display: "Apr 01, 2026 03:35 PM PDT",
        show_repeat_anes_a_case_reminder: true,
      }),
    );
    createCaseMock.mockRejectedValue(
      new ApiError(422, "Case creation blocked.", {
        code: "underage_case_blocked",
        detail:
          "Patients younger than 18 years old are not eligible for study entry.",
        age_years: 17,
      }),
    );
    const { container } = renderPage();

    await fillRequiredFields(container);
    const dateInputs =
      container.querySelectorAll<HTMLInputElement>('input[type="date"]');
    fireEvent.change(dateInputs[0], { target: { value: "2010-01-01" } });

    fireEvent.click(screen.getByTestId("create-case-submit"));

    expect(
      await screen.findByText(
        /You already entered an Anes-A case for procedure date 4\/2\/2026\./,
      ),
    ).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: "Proceed with Case Creation" }),
    );

    expect(
      await screen.findByText(
        /Patients younger than 18 years old are not eligible for study entry\./,
      ),
    ).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Patient MRN")).toBeInTheDocument();
    expect(
      screen.queryByText(
        /You already entered an Anes-A case for this procedure date\./,
      ),
    ).not.toBeInTheDocument();
    expect(screen.queryByText("Case Creation Blocked")).not.toBeInTheDocument();
    expect(
      screen.queryByText(/^Complete the required fields:/),
    ).not.toBeInTheDocument();
    expect(createCaseMock).toHaveBeenCalledTimes(1);
  });

  it("clears the inline underage DOB blocker after the user corrects the date of birth", async () => {
    createCaseMock.mockRejectedValue(
      new ApiError(422, "Case creation blocked.", {
        code: "underage_case_blocked",
        detail:
          "Patients younger than 18 years old are not eligible for study entry.",
        age_years: 17,
      }),
    );
    const { container } = renderPage();

    await fillRequiredFields(container);
    const dateInputs =
      container.querySelectorAll<HTMLInputElement>('input[type="date"]');
    fireEvent.change(dateInputs[0], { target: { value: "2010-01-01" } });

    fireEvent.click(screen.getByTestId("create-case-submit"));

    expect(
      await screen.findByText(
        /Patients younger than 18 years old are not eligible for study entry\./,
      ),
    ).toBeInTheDocument();

    fireEvent.change(dateInputs[0], { target: { value: "1980-01-01" } });

    await waitFor(() => {
      expect(
        screen.queryByText(
          /Patients younger than 18 years old are not eligible for study entry\./,
        ),
      ).not.toBeInTheDocument();
    });
  });

  it("creates the case immediately when the server says the reminder is not needed", async () => {
    vi.setSystemTime(new Date("2026-04-02T20:00:00Z"));
    getNewCaseContextMock.mockResolvedValue(
      buildNewCaseContextResponse({
        last_anes_a_case_created_at: "2026-04-01T15:44:59Z",
        show_repeat_anes_a_case_reminder: false,
      }),
    );
    const { container } = renderPage();

    await fillRequiredFields(container);
    fireEvent.click(screen.getByTestId("create-case-submit"));

    await waitFor(() => {
      expect(createCaseMock).toHaveBeenCalledTimes(1);
    });
    expect(
      screen.queryByText(
        /You already entered an Anes-A case for this procedure date\./,
      ),
    ).not.toBeInTheDocument();
  });

  it("redirects to login with a diagnostic message when case creation loses authentication", async () => {
    createCaseMock.mockRejectedValue(
      new ApiError(401, "Authentication required"),
    );
    const { container, queryClient } = renderPage();
    queryClient.setQueryData(queryKeys.auth.me(), { id: "user-1" });

    await fillRequiredFields(container);
    fireEvent.click(screen.getByTestId("create-case-submit"));

    await waitFor(() => {
      expect(navigateMock).toHaveBeenCalledWith({
        href: "/login?auth_issue=create_case_auth_required",
        replace: true,
      });
    });
    expect(queryClient.getQueryData(queryKeys.auth.me())).toBeNull();
    expect(saveDraftCacheMock).toHaveBeenCalledWith(
      "study_app:new_case:user-1",
      expect.objectContaining({
        participantUserIds: ["user-1"],
        values: expect.objectContaining({
          patient_mrn: "MRN-0001",
          patient_first_name: "Alex",
          patient_last_name: "Patient",
          procedure_name: "Appendectomy",
        }),
      }),
    );
    expect(
      screen.queryByText("Authentication required"),
    ).not.toBeInTheDocument();
  });

  it("blocks submit when case classification is blank", async () => {
    const { container } = renderPage();

    await fillRequiredFields(container, { caseClassification: "" });
    fireEvent.click(screen.getByTestId("create-case-submit"));

    expect(
      await screen.findByText(
        "Complete the required fields: Case classification",
      ),
    ).toBeInTheDocument();
    expect(screen.getByTestId("create-case-classification-group")).toHaveClass(
      "field-invalid",
    );
    expect(createCaseMock).not.toHaveBeenCalled();
  });

  it("blocks create when the procedure-date preflight reports closed intake", async () => {
    getNewCaseContextMock
      .mockResolvedValueOnce(buildNewCaseContextResponse())
      .mockResolvedValueOnce(
        buildBlockedNewCaseContextResponse(
          "Block 12 is closed to new Anes-A case intake.",
        ),
      );
    const { container } = renderPage();

    await fillRequiredFields(container);
    fireEvent.click(screen.getByTestId("create-case-submit"));

    expect(
      await screen.findByRole("dialog", { name: "New Cases Creation Blocked" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Block 12 is closed to new Anes-A case intake.",
      ),
    ).toBeInTheDocument();
    expect(createCaseMock).not.toHaveBeenCalled();
    expect(toastErrorMock).toHaveBeenCalledWith(
      "Block 12 is closed to new Anes-A case intake. Your form remains saved locally.",
    );
    expect(screen.getByTestId("create-case-submit")).toBeDisabled();
  });

  it("explains a goal-reached preflight with the server message and counts", async () => {
    getNewCaseContextMock
      .mockResolvedValueOnce(buildNewCaseContextResponse())
      .mockResolvedValueOnce(
        buildBlockedNewCaseContextResponse(
          "The Anes-A accrual goal has been reached.",
          {
            reason: "goal_reached",
            completed_case_count: 250,
            goal_case_count: 250,
            goal_pause_goal_case_count: 250,
            resume_allowed: false,
          },
        ),
      );
    const { container } = renderPage();

    await fillRequiredFields(container);
    fireEvent.click(screen.getByTestId("create-case-submit"));

    expect(
      await screen.findByRole("dialog", { name: "Anes-A Accrual Goal Reached" }),
    ).toBeInTheDocument();
    expect(screen.getByText("The Anes-A accrual goal has been reached.")).toBeInTheDocument();
    expect(screen.getByText("Completed Anes-A cases: 250 of 250 goal.")).toBeInTheDocument();
    expect(toastErrorMock).toHaveBeenCalledWith(
      "The Anes-A accrual goal has been reached. Your form remains saved locally.",
    );
    expect(createCaseMock).not.toHaveBeenCalled();
  });

  it("warns and continues to create when the procedure-date preflight fails", async () => {
    getNewCaseContextMock
      .mockResolvedValueOnce(buildNewCaseContextResponse())
      .mockRejectedValueOnce(new Error("Preflight unavailable"));
    const { container } = renderPage();

    await fillRequiredFields(container);
    fireEvent.click(screen.getByTestId("create-case-submit"));

    await waitFor(() => {
      expect(createCaseMock).toHaveBeenCalledTimes(1);
    });
    expect(toastInfoMock).toHaveBeenCalledWith(
      "Unable to verify latest Anes-A intake status. Continuing case creation.",
    );
    expect(createCaseMock.mock.calls[0]?.[0]).toEqual(
      expect.objectContaining({
        patient_mrn: "MRN-0001",
        procedure_date: "2026-04-02",
      }),
    );
  });

  it("restores a locally saved new case draft and clears it after create succeeds", async () => {
    loadDraftCacheMock.mockResolvedValue({
      values: {
        rater_service: "inpatient_preop_service",
        patient_mrn: "MRN-RESTORED",
        patient_first_name: "Taylor",
        patient_last_name: "Patient",
        patient_dob: "1980-01-01",
        case_classification: "inpatient_urgent",
        procedure_date: "2026-04-02",
        surgical_specialty: "General Surgery",
        procedure_name: "Appendectomy",
      },
      participantUserIds: ["user-2"],
    });
    renderPage();

    expect(await screen.findByDisplayValue("MRN-RESTORED")).toBeInTheDocument();
    expect(screen.getByDisplayValue("Taylor")).toBeInTheDocument();
    expect(
      (
        screen.getByRole("option", {
          name: "Inpatient Pre-op Service",
        }) as HTMLOptionElement
      ).selected,
    ).toBe(true);
    expect(
      screen.getByTestId("create-case-classification-inpatient_urgent"),
    ).toBeChecked();
    expect(await screen.findByText("Rater Two")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("create-case-submit"));

    await waitFor(() => {
      expect(createCaseMock).toHaveBeenCalledTimes(1);
    });
    expect(createCaseMock.mock.calls[0]?.[0]).toEqual(
      expect.objectContaining({
        patient_mrn: "MRN-RESTORED",
        patient_first_name: "Taylor",
        case_classification: "inpatient_urgent",
        participant_user_ids: ["user-1", "user-2"],
        rater_service: "inpatient_preop_service",
      }),
    );
    await waitFor(() => {
      expect(clearDraftCacheMock).toHaveBeenCalledWith(
        "study_app:new_case:user-1",
      );
    });
  });

  it("warns when a restored local draft procedure date differs from effective study date", async () => {
    useProtectedPageMock.mockReturnValue({
      isLoading: false,
      isAuthenticated: true,
      data: {
        id: "user-1",
        study_clock_active: true,
        study_clock_effective_now_utc: "2026-05-08T02:40:00Z",
        study_timezone: "America/Los_Angeles",
      },
    });
    loadDraftCacheMock.mockResolvedValue({
      values: {
        rater_service: "OR",
        patient_mrn: "MRN-RESTORED",
        patient_first_name: "Taylor",
        patient_last_name: "Patient",
        patient_dob: "1980-01-01",
        case_classification: "outpatient_elective",
        procedure_date: "2026-05-09",
        surgical_specialty: "General Surgery",
        procedure_name: "Appendectomy",
      },
      participantUserIds: ["user-1"],
    });
    const { container } = renderPage();

    const resetDateButton = await screen.findByRole("button", {
      name: "Use Effective Date",
    });
    expect(resetDateButton.parentElement).toHaveTextContent(
      "Restored local draft uses procedure date 5/9/2026. Current effective study date is 5/7/2026.",
    );

    fireEvent.click(resetDateButton);

    const dateInputs =
      container.querySelectorAll<HTMLInputElement>('input[type="date"]');
    expect(dateInputs[1]).toHaveValue("2026-05-07");
    await waitFor(() => {
      expect(
        screen.queryByText(/Restored local draft uses procedure date/),
      ).not.toBeInTheDocument();
    });
  });

  it("shows duplicate cases in a modal and saves the latest draft before opening the existing case", async () => {
    createCaseMock.mockRejectedValue(
      new ApiError(409, "Possible duplicate case.", {
        code: "duplicate_case",
        detail: "This case may already exist.",
        existing_case: {
          case_display_name: "CASE-123",
          case_id: "CASE-123",
          rater_service: "OR",
          procedure_date: "2026-04-02",
          surgical_specialty: "General Surgery",
          status: "case_in_progress",
          anes_a_display_name: "Rater One",
          can_open: true,
        },
      }),
    );
    const { container } = renderPage();

    await fillRequiredFields(container);
    fireEvent.click(screen.getByTestId("create-case-submit"));

    expect(
      await screen.findByText("Possible Duplicate Case"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("This case may already exist."),
    ).toBeInTheDocument();
    expect(screen.getByText(formatDateLabel("2026-04-02"))).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Open Existing Case" }));

    await waitFor(() => {
      expect(saveDraftCacheMock).toHaveBeenCalledWith(
        "study_app:new_case:user-1",
        expect.objectContaining({
          values: expect.objectContaining({
            patient_mrn: "MRN-0001",
            patient_first_name: "Alex",
          }),
        }),
      );
    });
    await waitFor(() => {
      expect(navigateMock).toHaveBeenCalledWith({
        to: "/cases/$caseId",
        params: { caseId: "CASE-123" },
      });
    });
  });

  it("clears all fields only when the user clicks Clear All Fields", async () => {
    const { container } = renderPage();

    await fillRequiredFields(container);
    expect(
      screen.getByRole("button", { name: "Clear All Fields" }),
    ).toBeEnabled();

    fireEvent.click(screen.getByRole("button", { name: "Clear All Fields" }));

    await waitFor(() => {
      expect(screen.getByPlaceholderText("Patient MRN")).toHaveValue("");
    });
    expect(screen.getByPlaceholderText("Patient first name")).toHaveValue("");
    expect(screen.getByPlaceholderText("Patient last name")).toHaveValue("");
    expect(screen.getByPlaceholderText("Procedure name")).toHaveValue("");
    expect(clearDraftCacheMock).toHaveBeenCalledWith(
      "study_app:new_case:user-1",
    );
    expect(
      screen.getByRole("button", { name: "Clear All Fields" }),
    ).toBeDisabled();
  });

  it("tells the user the case was not created when the server is unreachable", async () => {
    createCaseMock.mockRejectedValue(
      new ApiError(
        0,
        "Network request failed. Ensure the API server is running and reachable.",
      ),
    );
    const { container } = renderPage();

    await fillRequiredFields(container);
    const clearCallCountBeforeSubmit = clearDraftCacheMock.mock.calls.length;
    fireEvent.click(screen.getByTestId("create-case-submit"));

    expect(
      await screen.findByText(
        "Unable to reach the server. Case was not created.",
      ),
    ).toBeInTheDocument();
    expect(toastErrorMock).toHaveBeenCalledWith(
      "Unable to reach the server. Case was not created. Your form remains saved locally.",
    );
    expect(clearDraftCacheMock.mock.calls.length).toBe(
      clearCallCountBeforeSubmit,
    );
  });

  it("handles a stale intake 409 by disabling submission and preserving the draft", async () => {
    getNewCaseContextMock
      .mockResolvedValueOnce(buildNewCaseContextResponse())
      .mockResolvedValueOnce(buildNewCaseContextResponse())
      .mockResolvedValueOnce(
        buildBlockedNewCaseContextResponse(
          "Intake closed after this form was opened.",
        ),
      );
    createCaseMock.mockRejectedValue(
      new ApiError(409, "Anes-A intake is currently paused.", {
        code: "anes_a_intake_closed",
        detail: "Intake closed after this form was opened.",
        intake: {
          is_open: false,
          current_block: {
            id: "block-12",
            block_id: "BLOCK-12",
            display_label: "Block 12",
            start_at: "2026-04-01T07:00:00Z",
            end_at: "2026-04-08T07:00:00Z",
            phase: "phase_1_active",
            intake_enabled: false,
          },
        },
      }),
    );
    const { container } = renderPage();

    await fillRequiredFields(container);
    const clearCallCountBeforeSubmit = clearDraftCacheMock.mock.calls.length;

    fireEvent.click(screen.getByTestId("create-case-submit"));

    await waitFor(() => {
      expect(createCaseMock).toHaveBeenCalledTimes(1);
    });
    expect(
      await screen.findByText("Intake closed after this form was opened."),
    ).toBeInTheDocument();
    expect(screen.getByTestId("create-case-submit")).toBeDisabled();
    expect(toastErrorMock).toHaveBeenCalledWith(
      "Intake closed after this form was opened. Your form remains saved locally.",
    );
    expect(clearDraftCacheMock.mock.calls.length).toBe(
      clearCallCountBeforeSubmit,
    );
    expect(screen.getByPlaceholderText("Patient MRN")).toHaveValue("MRN-0001");
  });

  it("re-enables create after intake reopens across a gap refresh", async () => {
    getNewCaseContextMock
      .mockResolvedValueOnce(buildBlockedNewCaseContextResponse())
      .mockResolvedValueOnce(buildNewCaseContextResponse());
    const { container, queryClient } = renderPage();

    await fillRequiredFields(container);
    expect(
      await screen.findByRole("dialog", { name: "New Cases Creation Blocked" }),
    ).toBeInTheDocument();
    expect(screen.getByTestId("create-case-submit")).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Keep Editing Draft" }));

    await act(async () => {
      await queryClient.invalidateQueries({
        queryKey: queryKeys.auth.newCaseContextRoot(),
      });
    });

    await waitFor(() => {
      expect(getNewCaseContextMock).toHaveBeenCalledTimes(2);
    });
    await waitFor(() => {
      expect(screen.getByTestId("create-case-submit")).toBeEnabled();
    });

    fireEvent.click(screen.getByTestId("create-case-submit"));

    await waitFor(() => {
      expect(createCaseMock).toHaveBeenCalledTimes(1);
    });
    expect(createCaseMock.mock.calls[0]?.[0]).toEqual(
      expect.objectContaining({
        patient_mrn: "MRN-0001",
        procedure_name: "Appendectomy",
      }),
    );
  });
});
