import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useEffect, useMemo, useRef, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";

import { ApiError } from "../../api/client";
import { queryKeys } from "../../api/queryKeys";
import type { CreateCasePayload } from "../../api/requestTypes";
import {
  buildLoginAuthIssueHref,
  CREATE_CASE_AUTH_REQUIRED_ISSUE,
} from "../../authRedirects";
import {
  createCase,
  extractIntakeGateStateFromError,
  getNewCaseContext,
  intakeGateStateFromStatus,
  type IntakeGateState,
  listActiveRaters,
  type DuplicateCaseConflictResponse,
  type UnderageCaseBlockedResponse,
} from "../../api/workflows";
import {
  ActionButton,
  LoadingState,
  PageLayout,
} from "../../components/common/PageScaffold";
import { SessionVerificationErrorState } from "../../components/common/SessionVerificationErrorState";
import { Modal } from "../../components/common/Modal";
import { StudyAppTabScopeProvider } from "../../components/focus/StudyAppTabScope";
import { HelpDrawer } from "../../components/help/HelpDrawer";
import { useOnlineStatus } from "../../hooks/useOnlineStatus";
import { useProtectedPage } from "../../hooks/useProtectedPage";
import { newCasePageMetadata } from "../../pageMetadata";
import {
  CREATE_CASE_FIELD_LABELS,
  DEFAULT_CREATE_CASE_VALUES,
  NewCaseForm,
  type CreateCaseFormValues,
} from "./components/NewCaseForm";
import {
  NewCaseDuplicateConflictModal,
  type NewCaseDuplicateConflictDisplay,
} from "./components/NewCaseDuplicateConflictModal";
import { NewCaseRepeatReminderModal } from "./components/NewCaseRepeatReminderModal";
import { detectBrowserTimeZone, formatDateLabel } from "../../pageUtils";
import {
  clearDraftCache,
  loadDraftCache,
  saveDraftCache,
} from "../../stores/draftCache";
import { useToast } from "../../components/common/ToastProvider";

const createCaseSchema = z.object({
  rater_service: z.enum(["OR", "inpatient_preop_service"]),
  case_classification: z
    .enum(["", "outpatient_elective", "inpatient_urgent"])
    .refine((value) => value !== "", {
      message: "Required",
    }),
  patient_mrn: z.string().min(1),
  patient_first_name: z.string().min(1),
  patient_last_name: z.string().min(1),
  patient_dob: z.string().min(1),
  procedure_date: z.string().min(1),
  surgical_specialty: z.string().min(1),
  procedure_name: z.string().min(1),
});

const NEW_CASE_DRAFT_PERSIST_DEBOUNCE_MS = 250;

type CaseClassification = CreateCasePayload["case_classification"];

function isCaseClassification(
  value: CreateCaseFormValues["case_classification"],
): value is CaseClassification {
  return value === "outpatient_elective" || value === "inpatient_urgent";
}

function isDuplicateCaseConflictPayload(
  value: unknown,
): value is DuplicateCaseConflictResponse {
  if (!value || typeof value !== "object") {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  const existingCase = candidate.existing_case;
  return (
    candidate.code === "duplicate_case" &&
    typeof candidate.detail === "string" &&
    !!existingCase &&
    typeof existingCase === "object"
  );
}

function isUnderageCaseBlockedPayload(
  value: unknown,
): value is UnderageCaseBlockedResponse {
  if (!value || typeof value !== "object") {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  return (
    candidate.code === "underage_case_blocked" &&
    typeof candidate.detail === "string" &&
    typeof candidate.age_years === "number"
  );
}

function buildCreateCasePayload(
  values: CreateCaseFormValues,
  participantUserIds: string[],
): CreateCasePayload {
  const { case_classification, ...caseValues } = values;
  if (!isCaseClassification(case_classification)) {
    throw new Error("Case classification is required.");
  }
  return {
    ...caseValues,
    case_classification,
    participant_user_ids: participantUserIds,
  };
}

type RepeatAnesAReminderState = {
  procedureDateDisplay: string;
  lastCaseEnteredAtDisplay: string;
  pendingPayload: CreateCasePayload;
};

type NewCaseDraftState = {
  values: CreateCaseFormValues;
  participantUserIds: string[];
};

function normalizeCreateCaseValues(
  values: Partial<CreateCaseFormValues> | null | undefined,
): CreateCaseFormValues {
  return {
    ...DEFAULT_CREATE_CASE_VALUES,
    ...values,
  };
}

function ensureSelectedParticipants(
  participantUserIds: string[],
  currentUserId: string | undefined,
) {
  const uniqueParticipantIds = [...new Set(participantUserIds.filter(Boolean))];
  if (!currentUserId) {
    return uniqueParticipantIds;
  }
  return uniqueParticipantIds.includes(currentUserId)
    ? uniqueParticipantIds
    : [currentUserId, ...uniqueParticipantIds];
}

function hasPersistableNewCaseDraft(
  draft: NewCaseDraftState,
  currentUserId: string | undefined,
) {
  const hasNonDefaultValue = (
    Object.keys(DEFAULT_CREATE_CASE_VALUES) as Array<keyof CreateCaseFormValues>
  ).some((key) => draft.values[key] !== DEFAULT_CREATE_CASE_VALUES[key]);
  const hasAdditionalParticipants = draft.participantUserIds.some(
    (participantId) => participantId !== currentUserId,
  );
  return hasNonDefaultValue || hasAdditionalParticipants;
}

function buildNewCaseDraftStorageKey(userId: string) {
  return `study_app:new_case:${userId}`;
}

function isNetworkUnavailableError(error: unknown): error is ApiError {
  return error instanceof ApiError && error.status === 0;
}

function isAuthenticationRequiredError(error: unknown): error is ApiError {
  return error instanceof ApiError && error.status === 401;
}

function formatReminderDateTime(value: string) {
  const timeZone = detectBrowserTimeZone();
  return new Intl.DateTimeFormat(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
    ...(timeZone ? { timeZone } : {}),
  }).format(new Date(value));
}

function formatDateInputValueInTimeZone(
  value: string | null | undefined,
  timeZone: string | null | undefined,
) {
  if (!value || !timeZone) {
    return "";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "";
  }

  try {
    const parts = new Intl.DateTimeFormat("en-CA", {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      timeZone,
    }).formatToParts(date);
    const year = parts.find((part) => part.type === "year")?.value;
    const month = parts.find((part) => part.type === "month")?.value;
    const day = parts.find((part) => part.type === "day")?.value;

    return year && month && day ? `${year}-${month}-${day}` : "";
  } catch {
    return "";
  }
}

function intakeGateSignature(value: IntakeGateState | null) {
  if (!value) {
    return null;
  }
  return [
    value.code,
    value.title,
    value.detail,
    value.reason,
    value.completedCaseCount,
    value.goalCaseCount,
    value.goalPauseGoalCaseCount,
    value.resumeAllowed,
    value.blockLabel,
    value.startAt,
    value.endAt,
    value.updatedAt,
  ]
    .filter(Boolean)
    .join("::");
}

function intakeGateDraftToast(gate: IntakeGateState) {
  const message = gate.detail.trim().replace(/[.!?]+$/, "");
  return `${message}. Your form remains saved locally.`;
}

export function NewCasePage() {
  const page = newCasePageMetadata();
  const auth = useProtectedPage();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const isOnline = useOnlineStatus();
  const toast = useToast();
  const clientTimeZone = useMemo(() => detectBrowserTimeZone(), []);
  const [participantPickerValue, setParticipantPickerValue] = useState("");
  const [selectedParticipantIds, setSelectedParticipantIds] = useState<
    string[]
  >([]);
  const [isDraftHydrated, setIsDraftHydrated] = useState(false);
  const [didRestorePersistableDraft, setDidRestorePersistableDraft] =
    useState(false);
  const [duplicateCaseConflictState, setDuplicateCaseConflictState] =
    useState<DuplicateCaseConflictResponse | null>(null);
  const [underageBlockedDob, setUnderageBlockedDob] = useState<string | null>(
    null,
  );
  const [repeatAnesAReminder, setRepeatAnesAReminder] =
    useState<RepeatAnesAReminderState | null>(null);
  const [helpOpen, setHelpOpen] = useState(false);
  const [staleIntakeGateState, setStaleIntakeGateState] =
    useState<IntakeGateState | null>(null);
  const [isIntakeGateModalOpen, setIsIntakeGateModalOpen] = useState(false);
  const [dismissedIntakeGateSignature, setDismissedIntakeGateSignature] =
    useState<string | null>(null);
  const previousOnlineStateRef = useRef<boolean | null>(null);
  const form = useForm<CreateCaseFormValues>({
    resolver: zodResolver(createCaseSchema),
    defaultValues: DEFAULT_CREATE_CASE_VALUES,
  });
  const watchedValues = useWatch({ control: form.control });
  const mutation = useMutation({
    mutationFn: createCase,
  });
  const newCaseContextQuery = useQuery({
    queryKey: queryKeys.auth.newCaseContext(clientTimeZone),
    queryFn: () => getNewCaseContext(clientTimeZone),
    enabled: auth.isAuthenticated,
  });
  const ratersQuery = useQuery({
    queryKey: queryKeys.tasks.activeRaters(),
    queryFn: listActiveRaters,
    enabled: auth.isAuthenticated,
  });
  const draftStorageKey = useMemo(
    () => (auth.data?.id ? buildNewCaseDraftStorageKey(auth.data.id) : null),
    [auth.data?.id],
  );
  const currentDraftState = useMemo<NewCaseDraftState>(
    () => ({
      values: normalizeCreateCaseValues(watchedValues),
      participantUserIds: ensureSelectedParticipants(
        selectedParticipantIds,
        auth.data?.id,
      ),
    }),
    [auth.data?.id, selectedParticipantIds, watchedValues],
  );
  const effectiveStudyDate = useMemo(
    () =>
      auth.data?.study_clock_active
        ? formatDateInputValueInTimeZone(
            auth.data.study_clock_effective_now_utc,
            auth.data.study_timezone,
          )
        : "",
    [
      auth.data?.study_clock_active,
      auth.data?.study_clock_effective_now_utc,
      auth.data?.study_timezone,
    ],
  );
  const latestDraftStateRef = useRef<NewCaseDraftState>(currentDraftState);
  const hasLocalDraft = useMemo(
    () =>
      isDraftHydrated &&
      hasPersistableNewCaseDraft(currentDraftState, auth.data?.id),
    [auth.data?.id, currentDraftState, isDraftHydrated],
  );
  const contextIntakeGate = useMemo(
    () => intakeGateStateFromStatus(newCaseContextQuery.data?.anes_a_intake),
    [newCaseContextQuery.data?.anes_a_intake],
  );
  const activeIntakeGate = contextIntakeGate ?? staleIntakeGateState;
  const activeIntakeGateSignature = useMemo(
    () => intakeGateSignature(activeIntakeGate),
    [activeIntakeGate],
  );
  const pageBadges = useMemo(() => {
    const badges: string[] = [];
    if (activeIntakeGate) {
      badges.push("Anes-A Intake Paused");
    }
    if (!isOnline) {
      badges.push(
        hasLocalDraft
          ? "Offline; Form Saved Locally"
          : "Offline; Case Creation Requires Internet",
      );
      return badges;
    }
    if (hasLocalDraft) {
      badges.push("Draft Saved Locally");
    }
    return badges;
  }, [activeIntakeGate, hasLocalDraft, isOnline]);

  useEffect(() => {
    const currentUserId = auth.data?.id;
    if (!currentUserId || !isDraftHydrated) {
      return;
    }
    setSelectedParticipantIds((current) =>
      ensureSelectedParticipants(current, currentUserId),
    );
  }, [auth.data?.id, isDraftHydrated]);

  useEffect(() => {
    if (!auth.isAuthenticated || !draftStorageKey) {
      setDidRestorePersistableDraft(false);
      setIsDraftHydrated(true);
      return;
    }
    let cancelled = false;
    setIsDraftHydrated(false);
    void loadDraftCache<NewCaseDraftState>(draftStorageKey)
      .then((cachedDraft) => {
        if (cancelled) {
          return;
        }
        const normalizedValues = normalizeCreateCaseValues(cachedDraft?.values);
        const normalizedParticipantIds = ensureSelectedParticipants(
          cachedDraft?.participantUserIds ?? [],
          auth.data?.id,
        );
        form.reset(normalizedValues);
        setSelectedParticipantIds(normalizedParticipantIds);
        setParticipantPickerValue("");
        setDidRestorePersistableDraft(
          hasPersistableNewCaseDraft(
            {
              values: normalizedValues,
              participantUserIds: normalizedParticipantIds,
            },
            auth.data?.id,
          ),
        );
        setIsDraftHydrated(true);
      })
      .catch(() => {
        if (cancelled) {
          return;
        }
        form.reset(DEFAULT_CREATE_CASE_VALUES);
        setSelectedParticipantIds(
          ensureSelectedParticipants([], auth.data?.id),
        );
        setParticipantPickerValue("");
        setDidRestorePersistableDraft(false);
        setIsDraftHydrated(true);
      });
    return () => {
      cancelled = true;
    };
  }, [auth.data?.id, auth.isAuthenticated, draftStorageKey, form]);

  useEffect(() => {
    latestDraftStateRef.current = currentDraftState;
  }, [currentDraftState]);

  useEffect(() => {
    if (!draftStorageKey || !isDraftHydrated) {
      return;
    }
    const timeoutId = window.setTimeout(() => {
      void (hasPersistableNewCaseDraft(currentDraftState, auth.data?.id)
        ? saveDraftCache(draftStorageKey, currentDraftState)
        : clearDraftCache(draftStorageKey));
    }, NEW_CASE_DRAFT_PERSIST_DEBOUNCE_MS);
    return () => {
      window.clearTimeout(timeoutId);
    };
  }, [auth.data?.id, currentDraftState, draftStorageKey, isDraftHydrated]);

  useEffect(() => {
    return () => {
      if (!draftStorageKey || !isDraftHydrated) {
        return;
      }
      const latestDraftState = latestDraftStateRef.current;
      void (hasPersistableNewCaseDraft(latestDraftState, auth.data?.id)
        ? saveDraftCache(draftStorageKey, latestDraftState)
        : clearDraftCache(draftStorageKey));
    };
  }, [auth.data?.id, draftStorageKey, isDraftHydrated]);

  const ratersById = useMemo(
    () => new Map((ratersQuery.data ?? []).map((rater) => [rater.id, rater])),
    [ratersQuery.data],
  );
  const selectedRaters = useMemo(
    () =>
      selectedParticipantIds
        .map((participantId) => ratersById.get(participantId))
        .filter((rater): rater is NonNullable<typeof rater> => Boolean(rater))
        .sort((left, right) => {
          if (left.id === auth.data?.id) {
            return -1;
          }
          if (right.id === auth.data?.id) {
            return 1;
          }
          return left.display_name.localeCompare(right.display_name);
        }),
    [auth.data?.id, ratersById, selectedParticipantIds],
  );
  const availableRaters = useMemo(
    () =>
      [...(ratersQuery.data ?? [])]
        .filter((rater) => !selectedParticipantIds.includes(rater.id))
        .sort((left, right) =>
          left.display_name.localeCompare(right.display_name),
        ),
    [ratersQuery.data, selectedParticipantIds],
  );
  const specialtyCounts = newCaseContextQuery.data?.specialty_counts ?? null;
  const duplicateConflict = useMemo(
    () =>
      mutation.error instanceof ApiError &&
      isDuplicateCaseConflictPayload(mutation.error.body)
        ? mutation.error.body
        : null,
    [mutation.error],
  );
  const duplicateCaseConflictDisplay =
    useMemo<NewCaseDuplicateConflictDisplay | null>(() => {
      if (!duplicateCaseConflictState) {
        return null;
      }
      return {
        detail: duplicateCaseConflictState.detail,
        existingCase: {
          caseDisplayName:
            duplicateCaseConflictState.existing_case.case_display_name,
          caseId: duplicateCaseConflictState.existing_case.case_id,
          raterService: duplicateCaseConflictState.existing_case.rater_service,
          procedureDate: formatDateLabel(
            duplicateCaseConflictState.existing_case.procedure_date,
          ),
          surgicalSpecialty:
            duplicateCaseConflictState.existing_case.surgical_specialty,
          status: duplicateCaseConflictState.existing_case.status,
          anesADisplayName:
            duplicateCaseConflictState.existing_case.anes_a_display_name ??
            "Unavailable",
        },
      };
    }, [duplicateCaseConflictState]);
  const restoredDraftDateWarning = useMemo(() => {
    const draftProcedureDate = currentDraftState.values.procedure_date;
    if (
      !didRestorePersistableDraft ||
      !draftProcedureDate ||
      !effectiveStudyDate ||
      draftProcedureDate === effectiveStudyDate
    ) {
      return null;
    }

    return {
      draftProcedureDate,
      effectiveStudyDate,
      draftProcedureDateDisplay: formatDateLabel(draftProcedureDate),
      effectiveStudyDateDisplay: formatDateLabel(effectiveStudyDate),
    };
  }, [
    currentDraftState.values.procedure_date,
    didRestorePersistableDraft,
    effectiveStudyDate,
  ]);
  const addParticipant = (participantId: string) => {
    if (!participantId) {
      return;
    }
    setSelectedParticipantIds((current) =>
      current.includes(participantId) ? current : [...current, participantId],
    );
    setParticipantPickerValue("");
  };
  const removeParticipant = (participantId: string) => {
    if (!participantId || participantId === auth.data?.id) {
      return;
    }
    setSelectedParticipantIds((current) =>
      current.filter((currentId) => currentId !== participantId),
    );
  };
  const underageCaseConflict = useMemo(
    () =>
      mutation.error instanceof ApiError &&
      isUnderageCaseBlockedPayload(mutation.error.body)
        ? mutation.error.body
        : null,
    [mutation.error],
  );
  const intakeGateConflict = useMemo(
    () => extractIntakeGateStateFromError(mutation.error),
    [mutation.error],
  );
  const genericCreateError =
    mutation.isError &&
    !duplicateConflict &&
    !underageCaseConflict &&
    !intakeGateConflict &&
    !isAuthenticationRequiredError(mutation.error)
      ? isNetworkUnavailableError(mutation.error)
        ? "Unable to reach the server. Case was not created."
        : mutation.error instanceof Error
          ? mutation.error.message
          : "Unable to create case."
      : null;
  const invalidFieldKeys = Object.entries(form.formState.errors)
    .filter(([, error]) => error?.type !== "server")
    .map(([key]) => key as keyof CreateCaseFormValues);
  const createCaseValidationMessage =
    form.formState.submitCount > 0 && invalidFieldKeys.length > 0
      ? `Complete the required fields: ${invalidFieldKeys
          .map((key) => CREATE_CASE_FIELD_LABELS[key] ?? key)
          .join(", ")}`
      : null;
  const invalidFields = {
    rater_service: Boolean(form.formState.errors.rater_service),
    case_classification: Boolean(form.formState.errors.case_classification),
    patient_mrn: Boolean(form.formState.errors.patient_mrn),
    patient_first_name: Boolean(form.formState.errors.patient_first_name),
    patient_last_name: Boolean(form.formState.errors.patient_last_name),
    patient_dob: Boolean(form.formState.errors.patient_dob),
    procedure_date: Boolean(form.formState.errors.procedure_date),
    surgical_specialty: Boolean(form.formState.errors.surgical_specialty),
    procedure_name: Boolean(form.formState.errors.procedure_name),
  };

  useEffect(() => {
    if (!duplicateConflict) {
      return;
    }
    setDuplicateCaseConflictState(duplicateConflict);
  }, [duplicateConflict]);

  useEffect(() => {
    if (!underageCaseConflict) {
      return;
    }
    const blockedDob = form.getValues("patient_dob");
    setUnderageBlockedDob(blockedDob);
    form.setError(
      "patient_dob",
      {
        type: "server",
        message: underageCaseConflict.detail,
      },
      { shouldFocus: true },
    );
  }, [form, underageCaseConflict]);

  useEffect(() => {
    if (
      !underageBlockedDob ||
      watchedValues.patient_dob === underageBlockedDob
    ) {
      return;
    }
    setUnderageBlockedDob(null);
    if (form.formState.errors.patient_dob?.type === "server") {
      form.clearErrors("patient_dob");
    }
  }, [form, underageBlockedDob, watchedValues.patient_dob]);

  useEffect(() => {
    if (newCaseContextQuery.data && !contextIntakeGate) {
      setStaleIntakeGateState(null);
    }
  }, [contextIntakeGate, newCaseContextQuery.data]);

  useEffect(() => {
    if (!activeIntakeGateSignature) {
      setIsIntakeGateModalOpen(false);
      return;
    }
    if (dismissedIntakeGateSignature === activeIntakeGateSignature) {
      return;
    }
    setRepeatAnesAReminder(null);
    setIsIntakeGateModalOpen(true);
  }, [activeIntakeGateSignature, dismissedIntakeGateSignature]);

  useEffect(() => {
    if (!isDraftHydrated) {
      return;
    }
    const previousOnlineState = previousOnlineStateRef.current;
    previousOnlineStateRef.current = isOnline;
    if (previousOnlineState === null || previousOnlineState === isOnline) {
      return;
    }
    if (!isOnline) {
      toast.error(
        hasLocalDraft
          ? "Offline. Your New Case fields remain saved locally, but case creation requires internet connectivity."
          : "Offline. Case creation requires internet connectivity.",
      );
    }
  }, [hasLocalDraft, isDraftHydrated, isOnline, toast]);

  const persistCurrentDraft = async (
    draftState = latestDraftStateRef.current,
  ) => {
    if (!draftStorageKey || !isDraftHydrated) {
      return;
    }
    if (hasPersistableNewCaseDraft(draftState, auth.data?.id)) {
      await saveDraftCache(draftStorageKey, draftState);
      return;
    }
    await clearDraftCache(draftStorageKey);
  };

  const redirectToLoginForAuthenticationIssue = async () => {
    await persistCurrentDraft();
    await queryClient.cancelQueries({ queryKey: queryKeys.auth.me() });
    queryClient.setQueryData(queryKeys.auth.me(), null);
    await navigate({
      href: buildLoginAuthIssueHref(CREATE_CASE_AUTH_REQUIRED_ISSUE),
      replace: true,
    });
  };

  const resetNewCaseForm = async () => {
    mutation.reset();
    setDuplicateCaseConflictState(null);
    setUnderageBlockedDob(null);
    setRepeatAnesAReminder(null);
    setStaleIntakeGateState(null);
    setIsIntakeGateModalOpen(false);
    setDidRestorePersistableDraft(false);
    form.clearErrors("patient_dob");
    form.reset(DEFAULT_CREATE_CASE_VALUES);
    setSelectedParticipantIds(ensureSelectedParticipants([], auth.data?.id));
    setParticipantPickerValue("");
    if (draftStorageKey) {
      await clearDraftCache(draftStorageKey);
    }
  };

  const submitCase = async (payload: CreateCasePayload) => {
    try {
      setUnderageBlockedDob(null);
      if (form.formState.errors.patient_dob?.type === "server") {
        form.clearErrors("patient_dob");
      }
      setRepeatAnesAReminder(null);
      const caseItem = await mutation.mutateAsync(payload);
      await resetNewCaseForm();
      void queryClient.invalidateQueries({
        queryKey: queryKeys.auth.newCaseContextRoot(),
      });
      toast.success(`Created case ${caseItem.case_id}.`);
      await navigate({ to: "/cases/$caseId", params: { caseId: caseItem.id } });
    } catch (error) {
      if (isAuthenticationRequiredError(error)) {
        await redirectToLoginForAuthenticationIssue();
        return;
      }
      if (isNetworkUnavailableError(error)) {
        toast.error(
          "Unable to reach the server. Case was not created. Your form remains saved locally.",
        );
        return;
      }
      const blockedIntake = extractIntakeGateStateFromError(error);
      if (blockedIntake) {
        mutation.reset();
        setRepeatAnesAReminder(null);
        setStaleIntakeGateState(blockedIntake);
        void queryClient.invalidateQueries({
          queryKey: queryKeys.auth.newCaseContextRoot(),
        });
        try {
          const refreshedContext = await newCaseContextQuery.refetch();
          const refreshedGate = intakeGateStateFromStatus(
            refreshedContext.data?.anes_a_intake,
          );
          if (refreshedGate) {
            setStaleIntakeGateState(refreshedGate);
          }
        } catch {
          // Keep the stale gate message visible if the refresh fails.
        }
        toast.error(
          intakeGateDraftToast(blockedIntake),
        );
      }
      return;
    }
  };

  if (auth.isLoading) {
    return <LoadingState label="new case" />;
  }
  if (auth.isError) {
    return <SessionVerificationErrorState onRetry={auth.refetch} />;
  }
  if (!auth.isAuthenticated) {
    return null;
  }
  if (!isDraftHydrated) {
    return <LoadingState label="new case" />;
  }

  return (
    <StudyAppTabScopeProvider
      scopeId={`new-case:${auth.data?.id ?? "unknown"}`}
    >
      <PageLayout
        title={page.title}
        description={page.description}
        badges={pageBadges}
        badgePlacement="title-inline"
        breadcrumbs={page.breadcrumbs}
        headerActions={
          <ActionButton
            label="Clear All Fields"
            variant="outline"
            onClick={resetNewCaseForm}
            disabled={!hasLocalDraft}
            help="Reset the New Case form and clear the locally saved draft."
          />
        }
        wide
      >
        {restoredDraftDateWarning ? (
          <div className="workflow-inline-notice new-case-draft-date-warning">
            <span>
              Restored local draft uses procedure date{" "}
              <strong>
                {restoredDraftDateWarning.draftProcedureDateDisplay}
              </strong>
              . Current effective study date is{" "}
              <strong>
                {restoredDraftDateWarning.effectiveStudyDateDisplay}
              </strong>
              .
            </span>
            <button
              type="button"
              className="ghost-button"
              onClick={() => {
                form.setValue(
                  "procedure_date",
                  restoredDraftDateWarning.effectiveStudyDate,
                  {
                    shouldDirty: true,
                    shouldTouch: true,
                    shouldValidate: form.formState.submitCount > 0,
                  },
                );
              }}
            >
              Use Effective Date
            </button>
          </div>
        ) : null}
        {activeIntakeGate && isIntakeGateModalOpen ? (
          <Modal
            title={activeIntakeGate.title}
            headerAside={
              activeIntakeGate.blockLabel ? (
                <span className="panel-context-label">
                  {activeIntakeGate.blockLabel}
                </span>
              ) : null
            }
            onClose={() => {
              if (activeIntakeGateSignature) {
                setDismissedIntakeGateSignature(activeIntakeGateSignature);
              }
              setIsIntakeGateModalOpen(false);
            }}
            panelClassName="modal-panel-compact"
          >
            <div className="field-stack">
              <p>{activeIntakeGate.detail}</p>
              {activeIntakeGate.completedCaseCount !== null &&
              activeIntakeGate.goalCaseCount !== null ? (
                <p className="panel-context-label">
                  Completed Anes-A cases: {activeIntakeGate.completedCaseCount} of{" "}
                  {activeIntakeGate.goalCaseCount} goal.
                </p>
              ) : null}
              <div className="modal-actions">
                <button
                  type="button"
                  className="primary-button"
                  onClick={() => {
                    if (activeIntakeGateSignature) {
                      setDismissedIntakeGateSignature(
                        activeIntakeGateSignature,
                      );
                    }
                    setIsIntakeGateModalOpen(false);
                  }}
                >
                  Keep Editing Draft
                </button>
              </div>
            </div>
          </Modal>
        ) : null}
        {duplicateCaseConflictDisplay ? (
          <NewCaseDuplicateConflictModal
            conflict={duplicateCaseConflictDisplay}
            onClose={() => setDuplicateCaseConflictState(null)}
            onOpenExistingCase={
              duplicateCaseConflictState?.existing_case.can_open
                ? async () => {
                    await persistCurrentDraft();
                    await navigate({
                      to: "/cases/$caseId",
                      params: {
                        caseId:
                          duplicateCaseConflictState.existing_case.case_id,
                      },
                    });
                  }
                : undefined
            }
          />
        ) : null}
        {repeatAnesAReminder ? (
          <NewCaseRepeatReminderModal
            message={`You already entered an Anes-A case for procedure date ${repeatAnesAReminder.procedureDateDisplay}. That prior case was entered at ${repeatAnesAReminder.lastCaseEnteredAtDisplay}. The study recommendation is no more than 1 new Anes-A case per date of surgery/procedure. If this case is an approved exception, you can still proceed.`}
            onCancel={() => setRepeatAnesAReminder(null)}
            onConfirm={() => void submitCase(repeatAnesAReminder.pendingPayload)}
            pending={mutation.isPending}
            pendingConfirmLabel="Creating..."
          />
        ) : null}
        <NewCaseForm
          values={currentDraftState.values}
          invalidFields={invalidFields}
          patientDobErrorMessage={
            form.formState.errors.patient_dob?.type === "server"
              ? form.formState.errors.patient_dob.message
              : null
          }
          specialtyCounts={specialtyCounts}
          participantPickerValue={participantPickerValue}
          availableRaters={availableRaters}
          selectedRaters={selectedRaters}
          currentUserId={auth.data?.id}
          participantsLoading={ratersQuery.isLoading}
          participantsErrorMessage={
            ratersQuery.isError ? "Unable to load active study raters." : null
          }
          genericErrorMessage={genericCreateError}
          validationMessage={createCaseValidationMessage}
          submitLabel={
            activeIntakeGate
              ? "Anes-A intake paused"
              : mutation.isPending
                ? "Creating..."
                : "Create case"
          }
          submitDisabled={
            mutation.isPending || !isOnline || Boolean(activeIntakeGate)
          }
          submitTestId="create-case-submit"
          submitHelpText={
            activeIntakeGate
              ? "New Anes-A case creation is currently paused. Your draft remains saved locally until intake reopens."
              : undefined
          }
          onFieldChange={(key, value) => {
            form.setValue(key, value as never, {
              shouldDirty: true,
              shouldTouch: true,
              shouldValidate: form.formState.submitCount > 0,
            });
          }}
          onAddParticipant={addParticipant}
          onRemoveParticipant={removeParticipant}
          onSubmit={(event) => {
            event.preventDefault();
            if (activeIntakeGate) {
              setIsIntakeGateModalOpen(true);
              return;
            }
            if (!isOnline) {
              return;
            }
            void form.handleSubmit(async (values) => {
              const payload = buildCreateCasePayload(
                values,
                selectedParticipantIds,
              );
              mutation.reset();
              let newCaseContextResult: Awaited<
                ReturnType<typeof getNewCaseContext>
              >;
              try {
                newCaseContextResult = await getNewCaseContext(
                  clientTimeZone,
                  payload.procedure_date ?? null,
                );
              } catch (error) {
                if (isAuthenticationRequiredError(error)) {
                  await redirectToLoginForAuthenticationIssue();
                  return;
                }
                toast.info(
                  "Unable to verify latest Anes-A intake status. Continuing case creation.",
                );
                await submitCase(payload);
                return;
              }
              const preflightGate = intakeGateStateFromStatus(
                newCaseContextResult.anes_a_intake,
              );
              if (preflightGate) {
                setRepeatAnesAReminder(null);
                setStaleIntakeGateState(preflightGate);
                setDismissedIntakeGateSignature(null);
                setIsIntakeGateModalOpen(true);
                toast.error(
                  intakeGateDraftToast(preflightGate),
                );
                return;
              }
              const lastCaseCreatedAt =
                newCaseContextResult.last_anes_a_case_created_at;
              if (
                lastCaseCreatedAt &&
                newCaseContextResult.show_repeat_anes_a_case_reminder
              ) {
                setRepeatAnesAReminder({
                  procedureDateDisplay: formatDateLabel(payload.procedure_date),
                  lastCaseEnteredAtDisplay:
                    newCaseContextResult.last_anes_a_case_created_at_local_display ??
                    formatReminderDateTime(lastCaseCreatedAt),
                  pendingPayload: payload,
                });
                return;
              }
              await submitCase(payload);
            })(event);
          }}
        />
      </PageLayout>
      <HelpDrawer
        open={helpOpen}
        onToggle={() => setHelpOpen((current) => !current)}
        surfaceId="anes_a.new_case"
        tutorialSectionId="anes_a"
        tutorialStepId="anes_a_new_case"
      />
    </StudyAppTabScopeProvider>
  );
}
