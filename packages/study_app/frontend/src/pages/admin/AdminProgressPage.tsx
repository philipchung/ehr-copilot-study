import { useMemo, useState } from "react";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearch } from "@tanstack/react-router";

import { queryKeys } from "../../api/queryKeys";
import {
  type CompletedCasesByRaterRow,
  type PendingCasesByRaterRow,
  getCompletedCasesByRater,
  getPendingCasesByRater,
  getRuntimeSettings,
  getStudyProgressOverview,
  listUsers,
} from "../../api/admin";
import {
  AdminDrawerSection,
  AdminSideDrawer,
} from "../../components/admin/AdminChrome";
import {
  ActionButton,
  ErrorState,
  FieldLabel,
  LoadingState,
  PageLayout,
} from "../../components/common/PageScaffold";
import { SessionVerificationErrorState } from "../../components/common/SessionVerificationErrorState";
import { useToast } from "../../components/common/ToastProvider";
import { XCircleIcon } from "../../components/Icons";
import { ProgressPanelCard } from "../../components/progress/ProgressPanelCard";
import { StudyProgressPanels } from "../../components/progress/StudyProgressPanels";
import { useHydratedFormState } from "../../hooks/useHydratedFormState";
import { usePersistentLocalState } from "../../hooks/usePersistentLocalState";
import { useProtectedPage } from "../../hooks/useProtectedPage";
import { adminPageMetadata } from "../../pageMetadata";
import { retryQueries } from "../../retryQueries";
import {
  persistRuntimeSettings,
  runtimeSettingsValidationIssues,
} from "./runtimeSettingsHelpers";
import { buildAdminCasesLiveTaskSearch, type AdminProgressView } from "./workspace";

type StudyGoalField =
  | "component_1_goal_cases"
  | "component_2_goal_cases"
  | "component_3_goal_cases"
  | "component_4_goal_cases";
type PersonalGoalField =
  | "personal_goal_anes_a_cases"
  | "personal_goal_anes_b_cases"
  | "personal_goal_anes_c_cases"
  | "personal_goal_anes_d_cases";

type StudyGoalsDraft = Record<StudyGoalField, string>;
type PersonalGoalsDraft = Record<PersonalGoalField, string>;
type StudyGoalsPayload = Record<StudyGoalField, number>;
type PersonalGoalsPayload = Record<PersonalGoalField, number>;

const STUDY_GOAL_LABELS: Record<StudyGoalField, string> = {
  component_1_goal_cases: "Component 1 goal",
  component_2_goal_cases: "Component 2 goal",
  component_3_goal_cases: "Component 3 goal",
  component_4_goal_cases: "Component 4 goal",
};

const PERSONAL_GOAL_LABELS: Record<PersonalGoalField, string> = {
  personal_goal_anes_a_cases: "Anes-A goal",
  personal_goal_anes_b_cases: "Anes-B goal",
  personal_goal_anes_c_cases: "Anes-C goal",
  personal_goal_anes_d_cases: "Anes-D goal",
};

const DEFAULT_STUDY_COMPONENT_GOALS: StudyGoalsDraft = {
  component_1_goal_cases: "250",
  component_2_goal_cases: "60",
  component_3_goal_cases: "60",
  component_4_goal_cases: "60",
};

const DEFAULT_PERSONAL_GOALS: PersonalGoalsDraft = {
  personal_goal_anes_a_cases: "8",
  personal_goal_anes_b_cases: "8",
  personal_goal_anes_c_cases: "2",
  personal_goal_anes_d_cases: "2",
};

const ALL_ANESTHETIST_RATERS_OPTION = "__all_anesthetist_raters__";
const DRILLDOWN_ROLE_LABELS = {
  A: "Anes-A",
  B: "Anes-B",
  C: "Anes-C",
  D: "Anes-D",
} as const;

type TaskDrilldownRole = keyof typeof DRILLDOWN_ROLE_LABELS;
type TaskDrilldownCompletionState = "completed" | "pending";
type TaskDrilldownArgs = {
  userId: string;
  role?: TaskDrilldownRole;
  completionState: TaskDrilldownCompletionState;
};

function buildTaskDrilldownSearch(args: TaskDrilldownArgs) {
  return buildAdminCasesLiveTaskSearch({
    blockScope: { kind: "all" },
    rater_user_id: args.userId,
    role: args.role,
    completion_state: args.completionState,
    page: 1,
  });
}

function completedCasesRaterLabel(row: CompletedCasesByRaterRow) {
  return row.display_name || row.username || row.user_id;
}

function DrilldownButton(props: {
  label: string;
  ariaLabel: string;
  strong?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      className="rater-cases-drilldown-button"
      aria-label={props.ariaLabel}
      onClick={props.onClick}
    >
      {props.strong ? <strong>{props.label}</strong> : props.label}
    </button>
  );
}

function CompletedCasesByRaterTable(props: {
  rows: CompletedCasesByRaterRow[];
  onTaskDrilldown: (args: TaskDrilldownArgs) => void;
}) {
  if (!props.rows.length) {
    return (
      <ProgressPanelCard
        title="Completed Cases by Rater"
        subtitle="Completed tasks by rater and study role."
      >
        <div className="panel-empty-state">No rater completion rows available.</div>
      </ProgressPanelCard>
    );
  }
  return (
    <ProgressPanelCard
      title="Completed Cases by Rater"
      subtitle="Completed tasks by rater and study role."
    >
      <div className="table-scroll">
        <table className="admin-review-table rater-cases-by-rater-table">
          <thead>
            <tr>
              <th scope="col">Rater</th>
              <th scope="col">Username</th>
              <th scope="col">Anes-A</th>
              <th scope="col">Anes-B</th>
              <th scope="col">Anes-C</th>
              <th scope="col">Anes-D</th>
              <th scope="col">Total</th>
            </tr>
          </thead>
          <tbody>
            {props.rows.map((row) => {
              const raterLabel = completedCasesRaterLabel(row);
              const roleCounts: Record<TaskDrilldownRole, number> = {
                A: row.anes_a_completed_case_count,
                B: row.anes_b_completed_case_count,
                C: row.anes_c_completed_case_count,
                D: row.anes_d_completed_case_count,
              };
              return (
                <tr key={row.user_id}>
                  <td>
                    {row.total_completed_case_count > 0 ? (
                      <DrilldownButton
                        label={raterLabel}
                        strong
                        ariaLabel={`View all completed tasks for ${raterLabel}`}
                        onClick={() =>
                          props.onTaskDrilldown({
                            userId: row.user_id,
                            completionState: "completed",
                          })
                        }
                      />
                    ) : (
                      <strong>{raterLabel}</strong>
                    )}
                  </td>
                  <td>{row.username ?? ""}</td>
                  {(Object.keys(DRILLDOWN_ROLE_LABELS) as TaskDrilldownRole[]).map((role) => (
                    <td key={role}>
                      {roleCounts[role] > 0 ? (
                        <DrilldownButton
                          label={String(roleCounts[role])}
                          ariaLabel={`View completed ${DRILLDOWN_ROLE_LABELS[role]} tasks for ${raterLabel}`}
                          onClick={() =>
                            props.onTaskDrilldown({
                              userId: row.user_id,
                              role,
                              completionState: "completed",
                            })
                          }
                        />
                      ) : (
                        roleCounts[role]
                      )}
                    </td>
                  ))}
                  <td>
                    {row.total_completed_case_count > 0 ? (
                      <DrilldownButton
                        label={String(row.total_completed_case_count)}
                        strong
                        ariaLabel={`View all completed tasks for ${raterLabel}`}
                        onClick={() =>
                          props.onTaskDrilldown({
                            userId: row.user_id,
                            completionState: "completed",
                          })
                        }
                      />
                    ) : (
                      <strong>{row.total_completed_case_count}</strong>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </ProgressPanelCard>
  );
}

function pendingCasesRaterLabel(row: PendingCasesByRaterRow) {
  return row.display_name || row.username || row.user_id;
}

function PendingCasesByRaterTable(props: {
  rows: PendingCasesByRaterRow[];
  onTaskDrilldown: (args: TaskDrilldownArgs) => void;
}) {
  if (!props.rows.length) {
    return (
      <ProgressPanelCard
        title="Pending Cases by Rater"
        subtitle="Assigned tasks that are not yet completed."
      >
        <div className="panel-empty-state">No pending rater rows available.</div>
      </ProgressPanelCard>
    );
  }
  return (
    <ProgressPanelCard
      title="Pending Cases by Rater"
      subtitle="Assigned tasks that are not yet completed."
    >
      <div className="table-scroll">
        <table className="admin-review-table rater-cases-by-rater-table">
          <thead>
            <tr>
              <th scope="col">Rater</th>
              <th scope="col">Username</th>
              <th scope="col">Anes-A</th>
              <th scope="col">Anes-B</th>
              <th scope="col">Anes-C</th>
              <th scope="col">Anes-D</th>
              <th scope="col">Total</th>
            </tr>
          </thead>
          <tbody>
            {props.rows.map((row) => {
              const raterLabel = pendingCasesRaterLabel(row);
              const roleCounts: Record<TaskDrilldownRole, number> = {
                A: row.anes_a_pending_case_count,
                B: row.anes_b_pending_case_count,
                C: row.anes_c_pending_case_count,
                D: row.anes_d_pending_case_count,
              };
              return (
                <tr key={row.user_id}>
                  <td>
                    {row.total_pending_case_count > 0 ? (
                      <DrilldownButton
                        label={raterLabel}
                        strong
                        ariaLabel={`View all pending tasks for ${raterLabel}`}
                        onClick={() =>
                          props.onTaskDrilldown({
                            userId: row.user_id,
                            completionState: "pending",
                          })
                        }
                      />
                    ) : (
                      <strong>{raterLabel}</strong>
                    )}
                  </td>
                  <td>{row.username ?? ""}</td>
                  {(Object.keys(DRILLDOWN_ROLE_LABELS) as TaskDrilldownRole[]).map((role) => (
                    <td key={role}>
                      {roleCounts[role] > 0 ? (
                        <DrilldownButton
                          label={String(roleCounts[role])}
                          ariaLabel={`View pending ${DRILLDOWN_ROLE_LABELS[role]} tasks for ${raterLabel}`}
                          onClick={() =>
                            props.onTaskDrilldown({
                              userId: row.user_id,
                              role,
                              completionState: "pending",
                            })
                          }
                        />
                      ) : (
                        roleCounts[role]
                      )}
                    </td>
                  ))}
                  <td>
                    {row.total_pending_case_count > 0 ? (
                      <DrilldownButton
                        label={String(row.total_pending_case_count)}
                        strong
                        ariaLabel={`View all pending tasks for ${raterLabel}`}
                        onClick={() =>
                          props.onTaskDrilldown({
                            userId: row.user_id,
                            completionState: "pending",
                          })
                        }
                      />
                    ) : (
                      <strong>{row.total_pending_case_count}</strong>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </ProgressPanelCard>
  );
}

function buildStudyGoalsDraft(
  settings: Awaited<ReturnType<typeof getRuntimeSettings>>["settings"],
): StudyGoalsDraft {
  return {
    component_1_goal_cases: String(
      settings.component_1_goal_cases ?? DEFAULT_STUDY_COMPONENT_GOALS.component_1_goal_cases,
    ),
    component_2_goal_cases: String(
      settings.component_2_goal_cases ?? DEFAULT_STUDY_COMPONENT_GOALS.component_2_goal_cases,
    ),
    component_3_goal_cases: String(
      settings.component_3_goal_cases ?? DEFAULT_STUDY_COMPONENT_GOALS.component_3_goal_cases,
    ),
    component_4_goal_cases: String(
      settings.component_4_goal_cases ?? DEFAULT_STUDY_COMPONENT_GOALS.component_4_goal_cases,
    ),
  };
}

function buildPersonalGoalsDraft(
  settings: Awaited<ReturnType<typeof getRuntimeSettings>>["settings"],
): PersonalGoalsDraft {
  return {
    personal_goal_anes_a_cases: String(
      settings.personal_goal_anes_a_cases ?? DEFAULT_PERSONAL_GOALS.personal_goal_anes_a_cases,
    ),
    personal_goal_anes_b_cases: String(
      settings.personal_goal_anes_b_cases ?? DEFAULT_PERSONAL_GOALS.personal_goal_anes_b_cases,
    ),
    personal_goal_anes_c_cases: String(
      settings.personal_goal_anes_c_cases ?? DEFAULT_PERSONAL_GOALS.personal_goal_anes_c_cases,
    ),
    personal_goal_anes_d_cases: String(
      settings.personal_goal_anes_d_cases ?? DEFAULT_PERSONAL_GOALS.personal_goal_anes_d_cases,
    ),
  };
}

function parseGoalValue(rawValue: string, label: string, minimum: number) {
  const trimmed = rawValue.trim();
  if (!trimmed) {
    return { error: `${label} is required.` };
  }
  if (!/^\d+$/.test(trimmed)) {
    return { error: `${label} must be a whole number.` };
  }
  const parsed = Number(trimmed);
  if (!Number.isInteger(parsed) || parsed < minimum) {
    return {
      error: `${label} must be ${minimum === 0 ? "0 or greater" : "1 or greater"}.`,
    };
  }
  return { value: parsed };
}

function parseStudyGoalsDraft(draft: StudyGoalsDraft) {
  const errors: Partial<Record<StudyGoalField, string>> = {};
  const payload = {} as StudyGoalsPayload;
  for (const field of Object.keys(STUDY_GOAL_LABELS) as StudyGoalField[]) {
    const result = parseGoalValue(draft[field], STUDY_GOAL_LABELS[field], 1);
    if (result.error) {
      errors[field] = result.error;
      continue;
    }
    payload[field] = result.value as number;
  }
  return { errors, payload: Object.keys(errors).length ? null : payload };
}

function parsePersonalGoalsDraft(draft: PersonalGoalsDraft) {
  const errors: Partial<Record<PersonalGoalField, string>> = {};
  const payload = {} as PersonalGoalsPayload;
  for (const field of Object.keys(PERSONAL_GOAL_LABELS) as PersonalGoalField[]) {
    const result = parseGoalValue(draft[field], PERSONAL_GOAL_LABELS[field], 0);
    if (result.error) {
      errors[field] = result.error;
      continue;
    }
    payload[field] = result.value as number;
  }
  return { errors, payload: Object.keys(errors).length ? null : payload };
}

function applyFieldError<TField extends string>(
  issues: ReturnType<typeof runtimeSettingsValidationIssues>,
  labelMap: Record<TField, string>,
) {
  const fieldErrors: Partial<Record<TField, string>> = {};
  const otherMessages: string[] = [];
  for (const issue of issues) {
    if (issue.field && issue.field in labelMap) {
      const field = issue.field as TField;
      fieldErrors[field] = `${labelMap[field]} ${issue.message
        .replace(/^Input should be /, "must be ")
        .replace(/^Value error, /, "")
        .replace(/^Field required$/, "is required.")}`;
      continue;
    }
    otherMessages.push(issue.message);
  }
  return { fieldErrors, otherMessages };
}

export function AdminProgressPage() {
  const page = adminPageMetadata("Progress");
  const auth = useProtectedPage({ requiredRole: "admin" });
  const navigate = useNavigate();
  const routeSearch = useSearch({ from: "/admin/progress" });
  const activeProgressView: AdminProgressView = routeSearch.view ?? "overview";
  const queryClient = useQueryClient();
  const toast = useToast();
  const [isDrawerOpen, setIsDrawerOpen] = usePersistentLocalState(
    "study-app:drawer:admin-progress",
    () => false,
  );
  const [isSavingStudyGoals, setIsSavingStudyGoals] = useState(false);
  const [studyGoalSaveError, setStudyGoalSaveError] = useState<string | null>(null);
  const [showIntakeResumeNotice, setShowIntakeResumeNotice] = useState(false);
  const [studyGoalFieldErrors, setStudyGoalFieldErrors] = useState<
    Partial<Record<StudyGoalField, string>>
  >({});
  const [isSavingPersonalGoals, setIsSavingPersonalGoals] = useState(false);
  const [personalGoalSaveError, setPersonalGoalSaveError] = useState<string | null>(null);
  const [personalGoalFieldErrors, setPersonalGoalFieldErrors] = useState<
    Partial<Record<PersonalGoalField, string>>
  >({});
  const [viewAllCases, setViewAllCases] = useState(true);
  const [selectedOwnerIds, setSelectedOwnerIds] = useState<string[]>([]);
  const [ownerPickerValue, setOwnerPickerValue] = useState("");
  const sortedSelectedOwnerIds = useMemo(
    () => [...selectedOwnerIds].sort((left, right) => left.localeCompare(right)),
    [selectedOwnerIds],
  );
  const progressParams = useMemo(
    () =>
      viewAllCases
        ? { case_scope: "all" as const }
        : {
            case_scope: "selected" as const,
            owner_user_ids: sortedSelectedOwnerIds,
          },
    [sortedSelectedOwnerIds, viewAllCases],
  );
  const progressQuery = useQuery({
    queryKey: queryKeys.progress.overview({
      case_scope: progressParams.case_scope,
      owner_user_ids: progressParams.case_scope === "selected" ? sortedSelectedOwnerIds : undefined,
    }),
    queryFn: () => getStudyProgressOverview(progressParams),
    enabled: auth.isAuthenticated && auth.hasRequiredRole,
    placeholderData: (previousData) => previousData,
  });
  const completedCasesQuery = useQuery({
    queryKey: queryKeys.progress.completedByRater(),
    queryFn: getCompletedCasesByRater,
    enabled: auth.isAuthenticated && auth.hasRequiredRole,
  });
  const pendingCasesQuery = useQuery({
    queryKey: queryKeys.progress.pendingByRater(),
    queryFn: getPendingCasesByRater,
    enabled: auth.isAuthenticated && auth.hasRequiredRole,
  });
  const runtimeSettingsQuery = useQuery({
    queryKey: queryKeys.admin.runtimeSettings(),
    queryFn: getRuntimeSettings,
    enabled: auth.isAuthenticated && auth.hasRequiredRole,
  });
  const usersQuery = useQuery({
    queryKey: queryKeys.users.all(),
    queryFn: listUsers,
    enabled: auth.isAuthenticated && auth.hasRequiredRole,
  });
  const raterOptions = useMemo(
    () =>
      (usersQuery.data ?? [])
        .filter((user) => user.is_active && user.roles.includes("rater"))
        .sort(
          (left, right) =>
            left.display_name.localeCompare(right.display_name) ||
            left.username.localeCompare(right.username),
        ),
    [usersQuery.data],
  );
  const ratersById = useMemo(
    () => new Map(raterOptions.map((user) => [user.id, user])),
    [raterOptions],
  );
  const selectedOwners = useMemo(
    () =>
      sortedSelectedOwnerIds
        .map((ownerId) => ratersById.get(ownerId))
        .filter((user): user is NonNullable<typeof user> => Boolean(user)),
    [ratersById, sortedSelectedOwnerIds],
  );
  const availableRaters = useMemo(
    () => raterOptions.filter((user) => !selectedOwnerIds.includes(user.id)),
    [raterOptions, selectedOwnerIds],
  );
  const studyGoalSource = useMemo(
    () =>
      runtimeSettingsQuery.data?.settings
        ? buildStudyGoalsDraft(runtimeSettingsQuery.data.settings)
        : null,
    [runtimeSettingsQuery.data],
  );
  const personalGoalSource = useMemo(
    () =>
      runtimeSettingsQuery.data?.settings
        ? buildPersonalGoalsDraft(runtimeSettingsQuery.data.settings)
        : null,
    [runtimeSettingsQuery.data],
  );
  const {
    value: studyGoalsDraft,
    setValue: setStudyGoalsDraft,
    replaceFromSource: replaceStudyGoalsDraft,
  } = useHydratedFormState(studyGoalSource);
  const {
    value: personalGoalsDraft,
    setValue: setPersonalGoalsDraft,
    replaceFromSource: replacePersonalGoalsDraft,
  } = useHydratedFormState(personalGoalSource);

  if (
    auth.isLoading ||
    (!progressQuery.data && progressQuery.isLoading) ||
    (!completedCasesQuery.data && completedCasesQuery.isLoading) ||
    (!pendingCasesQuery.data && pendingCasesQuery.isLoading) ||
    runtimeSettingsQuery.isLoading ||
    usersQuery.isLoading
  ) {
    return <LoadingState label="progress" />;
  }
  if (auth.isError) {
    return <SessionVerificationErrorState onRetry={auth.refetch} />;
  }
  if (!auth.isAuthenticated || auth.isForbidden) {
    return null;
  }
  if (
    (progressQuery.isError && !progressQuery.data) ||
    (completedCasesQuery.isError && !completedCasesQuery.data) ||
    (pendingCasesQuery.isError && !pendingCasesQuery.data) ||
    (runtimeSettingsQuery.isError && !runtimeSettingsQuery.data) ||
    (usersQuery.isError && !usersQuery.data) ||
    !progressQuery.data ||
    !completedCasesQuery.data ||
    !pendingCasesQuery.data ||
    !studyGoalsDraft ||
    !personalGoalsDraft
  ) {
    return (
      <ErrorState
        message="Unable to load admin progress."
        onRetry={async () => {
          await retryQueries(
            progressQuery,
            completedCasesQuery,
            pendingCasesQuery,
            runtimeSettingsQuery,
            usersQuery,
          );
        }}
      />
    );
  }

  const toggleOwnerSelection = (userId: string) => {
    setViewAllCases(false);
    setSelectedOwnerIds((current) =>
      current.includes(userId)
        ? current.filter((candidate) => candidate !== userId)
        : [...current, userId],
    );
  };
  const addOwnerSelection = (userId: string) => {
    if (!userId) {
      return;
    }
    if (userId === ALL_ANESTHETIST_RATERS_OPTION) {
      setViewAllCases(true);
      setSelectedOwnerIds([]);
      setOwnerPickerValue("");
      return;
    }
    setViewAllCases(false);
    setSelectedOwnerIds((current) =>
      current.includes(userId) ? current : [...current, userId],
    );
    setOwnerPickerValue("");
  };

  const onSaveStudyGoals = async () => {
    const parsed = parseStudyGoalsDraft(studyGoalsDraft);
    setStudyGoalFieldErrors(parsed.errors);
    setStudyGoalSaveError(null);
    const expectedUpdatedAt = runtimeSettingsQuery.data?.settings.updated_at;
    if (!parsed.payload || !expectedUpdatedAt) {
      return;
    }
    setIsSavingStudyGoals(true);
    try {
      const previousComponent1Goal =
        runtimeSettingsQuery.data?.settings.component_1_goal_cases ??
        parsed.payload.component_1_goal_cases;
      const response = await persistRuntimeSettings(queryClient, {
        ...parsed.payload,
        expected_updated_at: expectedUpdatedAt,
        reason: "progress_study_component_goal_update",
      });
      replaceStudyGoalsDraft(buildStudyGoalsDraft(response.settings));
      setStudyGoalFieldErrors({});
      const responseSettings = response.settings as typeof response.settings & {
        anes_a_goal_pause_goal_cases?: number | null;
      };
      setShowIntakeResumeNotice(
        parsed.payload.component_1_goal_cases > previousComponent1Goal &&
          responseSettings.anes_a_goal_pause_goal_cases !== null &&
          responseSettings.anes_a_goal_pause_goal_cases !== undefined &&
          parsed.payload.component_1_goal_cases >
            responseSettings.anes_a_goal_pause_goal_cases,
      );
      await queryClient.invalidateQueries({
        queryKey: queryKeys.admin.anesAIntakeControl(),
      });
      toast.success("Study component goals saved.");
    } catch (error) {
      const { fieldErrors, otherMessages } = applyFieldError(error instanceof Error ? runtimeSettingsValidationIssues(error) : [], STUDY_GOAL_LABELS);
      setStudyGoalFieldErrors(fieldErrors);
      setStudyGoalSaveError(
        otherMessages[0] ??
          (error instanceof Error ? error.message : "Unable to save study component goals."),
      );
    } finally {
      setIsSavingStudyGoals(false);
    }
  };

  const onSavePersonalGoals = async () => {
    const parsed = parsePersonalGoalsDraft(personalGoalsDraft);
    setPersonalGoalFieldErrors(parsed.errors);
    setPersonalGoalSaveError(null);
    const expectedUpdatedAt = runtimeSettingsQuery.data?.settings.updated_at;
    if (!parsed.payload || !expectedUpdatedAt) {
      return;
    }
    setIsSavingPersonalGoals(true);
    try {
      const response = await persistRuntimeSettings(queryClient, {
        ...parsed.payload,
        expected_updated_at: expectedUpdatedAt,
        reason: "progress_personal_goal_update",
      });
      replacePersonalGoalsDraft(buildPersonalGoalsDraft(response.settings));
      setPersonalGoalFieldErrors({});
      toast.success("Personal goals saved.");
    } catch (error) {
      const { fieldErrors, otherMessages } = applyFieldError(
        error instanceof Error ? runtimeSettingsValidationIssues(error) : [],
        PERSONAL_GOAL_LABELS,
      );
      setPersonalGoalFieldErrors(fieldErrors);
      setPersonalGoalSaveError(
        otherMessages[0] ?? (error instanceof Error ? error.message : "Unable to save personal goals."),
      );
    } finally {
      setIsSavingPersonalGoals(false);
    }
  };

  const resetStudyComponentGoals = () =>
    setStudyGoalsDraft((current) => (current ? { ...DEFAULT_STUDY_COMPONENT_GOALS } : current));

  const resetPersonalGoals = () =>
    setPersonalGoalsDraft((current) => (current ? { ...DEFAULT_PERSONAL_GOALS } : current));

  const navigateToTaskDrilldown = (args: TaskDrilldownArgs) => {
    void navigate({
      to: "/admin/cases",
      search: buildTaskDrilldownSearch(args),
    });
  };

  const selectProgressView = (view: AdminProgressView) => {
    void navigate({
      to: "/admin/progress",
      search: view === "overview" ? {} : { view },
    });
  };

  return (
    <>
      <PageLayout
        title={page.title}
        breadcrumbs={page.breadcrumbs}
        wide
        drawerInset
      >
        <div className="field-stack">
          <div className="segmented-control" aria-label="Progress view">
            <button
              type="button"
              className={`segmented-control__item${activeProgressView === "overview" ? " is-active" : ""}`}
              onClick={() => selectProgressView("overview")}
            >
              Overview
            </button>
            <button
              type="button"
              className={`segmented-control__item${activeProgressView === "completed" ? " is-active" : ""}`}
              onClick={() => selectProgressView("completed")}
            >
              Completed
            </button>
            <button
              type="button"
              className={`segmented-control__item${activeProgressView === "pending" ? " is-active" : ""}`}
              onClick={() => selectProgressView("pending")}
            >
              Pending
            </button>
          </div>
          {activeProgressView === "overview" ? (
            <>
              <ProgressPanelCard
                title="Case Scope"
                className="progress-scope-panel"
              >
                {raterOptions.length ? (
                  <div className="field-stack">
                    <div className="field-stack">
                      <select
                        aria-label="Add anesthetist rater"
                        value={viewAllCases ? ALL_ANESTHETIST_RATERS_OPTION : ownerPickerValue}
                        onChange={(event) => addOwnerSelection(event.target.value)}
                      >
                        <option value={ALL_ANESTHETIST_RATERS_OPTION}>
                          All Anesthetist Raters
                        </option>
                        <option value="">
                          {availableRaters.length
                            ? "Add anesthetist rater"
                            : "All active raters already added"}
                        </option>
                        {availableRaters.map((user) => (
                          <option key={user.id} value={user.id}>
                            {user.display_name} ({user.username})
                          </option>
                        ))}
                      </select>
                    </div>
                    {viewAllCases ? (
                      <div className="panel-empty-state">All anesthetist raters selected.</div>
                    ) : selectedOwners.length ? (
                      <div
                        className="selected-rater-token-list"
                        role="group"
                        aria-label="Selected case-scope raters"
                      >
                        {selectedOwners.map((user) => (
                          <div key={user.id} className="selected-rater-token">
                            <div className="selected-rater-copy">
                              <strong>{user.display_name}</strong>
                              <span className="selected-rater-meta">@{user.username}</span>
                            </div>
                            <button
                              type="button"
                              className="danger-icon-button"
                              aria-label={`Remove ${user.username} from case scope`}
                              title={`Remove ${user.display_name}`}
                              onClick={() => toggleOwnerSelection(user.id)}
                            >
                              <XCircleIcon />
                            </button>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <div className="panel-empty-state">
                        No raters selected. Progress charts will show zero cases.
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="panel-empty-state">No active raters available.</div>
                )}
              </ProgressPanelCard>
              <StudyProgressPanels data={progressQuery.data} />
            </>
          ) : activeProgressView === "completed" ? (
            <CompletedCasesByRaterTable
              rows={completedCasesQuery.data.rows}
              onTaskDrilldown={navigateToTaskDrilldown}
            />
          ) : (
            <PendingCasesByRaterTable
              rows={pendingCasesQuery.data.rows}
              onTaskDrilldown={navigateToTaskDrilldown}
            />
          )}
        </div>
      </PageLayout>
      <AdminSideDrawer
        title="Progress Settings"
        handleLabel="Goals"
        open={isDrawerOpen}
        onToggle={() => setIsDrawerOpen((current) => !current)}
      >
        <div className="field-stack">
          <AdminDrawerSection
            title="Study Component Goals"
            description="Configure the study target denominators shown as X / Y on the progress page."
          >
            <div className="field-stack">
              <label className="field-stack">
                <FieldLabel label="Component 1 goal" />
                <input
                  type="number"
                  min={1}
                  value={studyGoalsDraft.component_1_goal_cases}
                  onChange={(event) => {
                    setStudyGoalFieldErrors((current) => ({
                      ...current,
                      component_1_goal_cases: undefined,
                    }));
                    setStudyGoalSaveError(null);
                    setStudyGoalsDraft((current) =>
                      current
                        ? { ...current, component_1_goal_cases: event.target.value }
                        : current,
                    );
                  }}
                />
                {studyGoalFieldErrors.component_1_goal_cases ? (
                  <div className="field-error">{studyGoalFieldErrors.component_1_goal_cases}</div>
                ) : null}
              </label>
              <label className="field-stack">
                <FieldLabel label="Component 2 goal" />
                <input
                  type="number"
                  min={1}
                  value={studyGoalsDraft.component_2_goal_cases}
                  onChange={(event) => {
                    setStudyGoalFieldErrors((current) => ({
                      ...current,
                      component_2_goal_cases: undefined,
                    }));
                    setStudyGoalSaveError(null);
                    setStudyGoalsDraft((current) =>
                      current
                        ? { ...current, component_2_goal_cases: event.target.value }
                        : current,
                    );
                  }}
                />
                {studyGoalFieldErrors.component_2_goal_cases ? (
                  <div className="field-error">{studyGoalFieldErrors.component_2_goal_cases}</div>
                ) : null}
              </label>
              <label className="field-stack">
                <FieldLabel label="Component 3 goal" />
                <input
                  type="number"
                  min={1}
                  value={studyGoalsDraft.component_3_goal_cases}
                  onChange={(event) => {
                    setStudyGoalFieldErrors((current) => ({
                      ...current,
                      component_3_goal_cases: undefined,
                    }));
                    setStudyGoalSaveError(null);
                    setStudyGoalsDraft((current) =>
                      current
                        ? { ...current, component_3_goal_cases: event.target.value }
                        : current,
                    );
                  }}
                />
                {studyGoalFieldErrors.component_3_goal_cases ? (
                  <div className="field-error">{studyGoalFieldErrors.component_3_goal_cases}</div>
                ) : null}
              </label>
              <label className="field-stack">
                <FieldLabel label="Component 4 goal" />
                <input
                  type="number"
                  min={1}
                  value={studyGoalsDraft.component_4_goal_cases}
                  onChange={(event) => {
                    setStudyGoalFieldErrors((current) => ({
                      ...current,
                      component_4_goal_cases: undefined,
                    }));
                    setStudyGoalSaveError(null);
                    setStudyGoalsDraft((current) =>
                      current
                        ? { ...current, component_4_goal_cases: event.target.value }
                        : current,
                    );
                  }}
                />
                {studyGoalFieldErrors.component_4_goal_cases ? (
                  <div className="field-error">{studyGoalFieldErrors.component_4_goal_cases}</div>
                ) : null}
              </label>
              {studyGoalSaveError ? <div className="field-error">{studyGoalSaveError}</div> : null}
              {showIntakeResumeNotice ? (
                <div className="workflow-inline-notice" role="status">
                  <span>
                    Anes-A intake remains paused after this goal increase and requires an
                    explicit admin resume.
                  </span>
                  <button
                    type="button"
                    className="ghost-button"
                    onClick={() => void navigate({ to: "/admin" })}
                  >
                    Open Admin Dashboard
                  </button>
                </div>
              ) : null}
              <div className="drawer-action-row">
                <ActionButton
                  label={isSavingStudyGoals ? "Saving..." : "Save study goals"}
                  onClick={onSaveStudyGoals}
                  disabled={isSavingStudyGoals}
                />
                <button
                  type="button"
                  className="ghost-button"
                  onClick={resetStudyComponentGoals}
                  disabled={isSavingStudyGoals}
                >
                  Reset defaults
                </button>
              </div>
            </div>
          </AdminDrawerSection>
          <AdminDrawerSection
            title="Personal Goal"
            description="Configure the Anes-A through Anes-D personal targets shown on the rater task dashboard. Overall updates automatically."
          >
            <div className="field-stack">
              <label className="field-stack">
                <FieldLabel label="Anes-A goal" />
                <input
                  type="number"
                  min={0}
                  value={personalGoalsDraft.personal_goal_anes_a_cases}
                  onChange={(event) => {
                    setPersonalGoalFieldErrors((current) => ({
                      ...current,
                      personal_goal_anes_a_cases: undefined,
                    }));
                    setPersonalGoalSaveError(null);
                    setPersonalGoalsDraft((current) =>
                      current
                        ? { ...current, personal_goal_anes_a_cases: event.target.value }
                        : current,
                    );
                  }}
                />
                {personalGoalFieldErrors.personal_goal_anes_a_cases ? (
                  <div className="field-error">{personalGoalFieldErrors.personal_goal_anes_a_cases}</div>
                ) : null}
              </label>
              <label className="field-stack">
                <FieldLabel label="Anes-B goal" />
                <input
                  type="number"
                  min={0}
                  value={personalGoalsDraft.personal_goal_anes_b_cases}
                  onChange={(event) => {
                    setPersonalGoalFieldErrors((current) => ({
                      ...current,
                      personal_goal_anes_b_cases: undefined,
                    }));
                    setPersonalGoalSaveError(null);
                    setPersonalGoalsDraft((current) =>
                      current
                        ? { ...current, personal_goal_anes_b_cases: event.target.value }
                        : current,
                    );
                  }}
                />
                {personalGoalFieldErrors.personal_goal_anes_b_cases ? (
                  <div className="field-error">{personalGoalFieldErrors.personal_goal_anes_b_cases}</div>
                ) : null}
              </label>
              <label className="field-stack">
                <FieldLabel label="Anes-C goal" />
                <input
                  type="number"
                  min={0}
                  value={personalGoalsDraft.personal_goal_anes_c_cases}
                  onChange={(event) => {
                    setPersonalGoalFieldErrors((current) => ({
                      ...current,
                      personal_goal_anes_c_cases: undefined,
                    }));
                    setPersonalGoalSaveError(null);
                    setPersonalGoalsDraft((current) =>
                      current
                        ? { ...current, personal_goal_anes_c_cases: event.target.value }
                        : current,
                    );
                  }}
                />
                {personalGoalFieldErrors.personal_goal_anes_c_cases ? (
                  <div className="field-error">{personalGoalFieldErrors.personal_goal_anes_c_cases}</div>
                ) : null}
              </label>
              <label className="field-stack">
                <FieldLabel label="Anes-D goal" />
                <input
                  type="number"
                  min={0}
                  value={personalGoalsDraft.personal_goal_anes_d_cases}
                  onChange={(event) => {
                    setPersonalGoalFieldErrors((current) => ({
                      ...current,
                      personal_goal_anes_d_cases: undefined,
                    }));
                    setPersonalGoalSaveError(null);
                    setPersonalGoalsDraft((current) =>
                      current
                        ? { ...current, personal_goal_anes_d_cases: event.target.value }
                        : current,
                    );
                  }}
                />
                {personalGoalFieldErrors.personal_goal_anes_d_cases ? (
                  <div className="field-error">{personalGoalFieldErrors.personal_goal_anes_d_cases}</div>
                ) : null}
              </label>
              {personalGoalSaveError ? (
                <div className="field-error">{personalGoalSaveError}</div>
              ) : null}
              <div className="drawer-action-row">
                <ActionButton
                  label={isSavingPersonalGoals ? "Saving..." : "Save personal goals"}
                  onClick={onSavePersonalGoals}
                  disabled={isSavingPersonalGoals}
                />
                <button
                  type="button"
                  className="ghost-button"
                  onClick={resetPersonalGoals}
                  disabled={isSavingPersonalGoals}
                >
                  Reset defaults
                </button>
              </div>
            </div>
          </AdminDrawerSection>
        </div>
      </AdminSideDrawer>
    </>
  );
}
