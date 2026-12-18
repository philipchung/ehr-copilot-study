import { useEffect, useState } from "react";

import { useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError } from "../../api/client";
import { invalidateStudyClockGraph } from "../../api/queryInvalidation";
import { queryKeys } from "../../api/queryKeys";
import {
  type UserSummary,
  type StudyClockResponse,
  advanceStudyClock,
  getStudyClock,
  resetStudyClock,
  updateStudyClock,
} from "../../api/admin";
import {
  CompactInfoCard,
  ErrorState,
  FieldLabel,
  InlineHelpLabel,
  LoadingState,
  PageLayout,
} from "../../components/common/PageScaffold";
import { SessionVerificationErrorState } from "../../components/common/SessionVerificationErrorState";
import { TimeReferenceStack } from "../../components/common/TimeReferenceStack";
import { useToast } from "../../components/common/ToastProvider";
import { useProtectedPage } from "../../hooks/useProtectedPage";
import {
  STUDY_CLOCK_ESCALATED_ASSIGNMENT_CONCERNS_HELP,
  STUDY_CLOCK_ESCALATED_TASKS_HELP,
  STUDY_CLOCK_WARNED_TASKS_HELP,
} from "../../lifecycleHelp";
import { adminPageMetadata } from "../../pageMetadata";
import {
  formatBrowserLocalDateTimeInputValue,
  formatDateTimeLabel,
  parseBrowserLocalDateTimeInputValue,
  resolveAdminDisplayTimeZone,
} from "../../pageUtils";

type PendingAction = "set" | "advance-60" | "advance-360" | "advance-1440" | "reset" | null;

function errorMessage(error: unknown) {
  if (error instanceof ApiError) {
    return error.detail;
  }
  return error instanceof Error ? error.message : "Unable to update Study Clock.";
}

function successMessage(action: PendingAction, response: StudyClockResponse) {
  switch (action) {
    case "set":
      return `Study clock set to ${formatDateTimeLabel(response.clock.effective_now_utc)}.`;
    case "advance-60":
      return "Study clock advanced by 1 hour.";
    case "advance-360":
      return "Study clock advanced by 6 hours.";
    case "advance-1440":
      return "Study clock advanced by 1 day.";
    case "reset":
      return "Study clock reset to real time.";
    default:
      return null;
  }
}

export function StudyClockPage() {
  const page = adminPageMetadata("Study Clock");
  const auth = useProtectedPage({ requiredRole: "admin" });
  const queryClient = useQueryClient();
  const toast = useToast();
  const [exactTimeInput, setExactTimeInput] = useState("");
  const [reason, setReason] = useState("");
  const [pendingAction, setPendingAction] = useState<PendingAction>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [latestReconciliation, setLatestReconciliation] = useState<StudyClockResponse["reconciliation"] | null>(null);
  const studyClockQuery = useQuery({
    queryKey: queryKeys.admin.studyClock(),
    queryFn: getStudyClock,
    enabled:
      auth.isAuthenticated &&
      auth.hasRequiredRole &&
      Boolean(auth.data?.study_clock_available),
  });

  const effectiveResponse = studyClockQuery.data ?? null;

  useEffect(() => {
    if (!effectiveResponse?.clock.effective_now_utc) {
      return;
    }
    setExactTimeInput(
      formatBrowserLocalDateTimeInputValue(effectiveResponse.clock.effective_now_utc, {
        includeSeconds: true,
      }),
    );
  }, [effectiveResponse?.clock.effective_now_utc]);

  async function runMutation(action: PendingAction, request: () => Promise<StudyClockResponse>) {
    setPendingAction(action);
    setFeedback(null);
    try {
      const response = await request();
      setLatestReconciliation(response.reconciliation);
      queryClient.setQueryData(queryKeys.admin.studyClock(), response);
      queryClient.setQueryData<UserSummary | null>(queryKeys.auth.me(), (current) =>
        current
          ? {
              ...current,
              study_clock_available: response.clock.available,
              study_clock_active: response.clock.active,
              study_clock_effective_now_utc: response.clock.active
                ? response.clock.effective_now_utc
                : null,
              study_clock_real_now_utc: response.clock.active ? response.clock.real_now_utc : null,
            }
          : current,
      );
      setReason("");
      await invalidateStudyClockGraph(queryClient);
      const nextToastMessage = successMessage(action, response);
      if (nextToastMessage) {
        toast.success(nextToastMessage);
      }
    } catch (error) {
      setFeedback(errorMessage(error));
    } finally {
      setPendingAction(null);
    }
  }

  if (auth.isLoading || (auth.isAuthenticated && auth.data?.study_clock_available && studyClockQuery.isLoading)) {
    return <LoadingState label="study clock" />;
  }
  if (auth.isError) {
    return <SessionVerificationErrorState onRetry={auth.refetch} />;
  }
  if (!auth.isAuthenticated || auth.isForbidden) {
    return null;
  }
  if (!auth.data?.study_clock_available) {
    return (
      <PageLayout title={page.title} description={page.description} breadcrumbs={page.breadcrumbs}>
        <div className="page-card">Study Clock is only available in development and test environments.</div>
      </PageLayout>
    );
  }
  if (studyClockQuery.isError || !effectiveResponse) {
    return <ErrorState message="Unable to load Study Clock." />;
  }

  const clock = effectiveResponse.clock;
  const reconciliation = latestReconciliation ?? effectiveResponse.reconciliation;
  const isBusy = pendingAction !== null;
  const studyTimeZone = auth.data?.study_timezone ?? clock.timezone;
  const displayTimeZone = resolveAdminDisplayTimeZone(auth.data?.display_timezone);
  const pendingOverrideUtc = parseBrowserLocalDateTimeInputValue(exactTimeInput);

  return (
    <PageLayout
      title={page.title}
      description={page.description}
      breadcrumbs={page.breadcrumbs}
      badges={["Admin", clock.active ? "Simulated Time Active" : "Real Time"]}
      wide
    >
      <div className="study-clock-grid">
        <CompactInfoCard
          title="Current Time"
          rows={[
            { label: "Mode", value: clock.active ? "Simulated" : "Real time" },
            {
              label: "Effective study time",
              value: (
                <TimeReferenceStack
                  density="expanded"
                  displayTimeZone={displayTimeZone}
                  mode="cross_zone"
                  studyTimeZone={studyTimeZone}
                  timestamp={clock.effective_now_utc}
                />
              ),
            },
            {
              label: "Wall-clock time",
              value: (
                <TimeReferenceStack
                  allowDisclosure
                  density="compact"
                  displayTimeZone={displayTimeZone}
                  mode="audit"
                  studyTimeZone={studyTimeZone}
                  timestamp={clock.real_now_utc}
                />
              ),
            },
            { label: "Timezone", value: clock.timezone },
            {
              label: "Override",
              value: (
                <TimeReferenceStack
                  allowDisclosure
                  density="compact"
                  displayTimeZone={displayTimeZone}
                  mode="audit"
                  studyTimeZone={studyTimeZone}
                  timestamp={clock.override_utc}
                />
              ),
            },
          ]}
        />
        <CompactInfoCard
          title="Last Change"
          rows={[
            { label: "Changed by", value: clock.last_changed_by_display_name ?? "—" },
            {
              label: "Changed at",
              value: (
                <TimeReferenceStack
                  allowDisclosure
                  density="compact"
                  displayTimeZone={displayTimeZone}
                  mode="audit"
                  studyTimeZone={studyTimeZone}
                  timestamp={clock.last_changed_at_real_utc}
                />
              ),
            },
            { label: "Phase 1 transitions", value: String(reconciliation.closed_blocks) },
            { label: "Created blocks", value: String(reconciliation.created_blocks) },
            { label: "Warned tasks", value: String(reconciliation.warned_tasks), help: STUDY_CLOCK_WARNED_TASKS_HELP },
            {
              label: "Escalated tasks",
              value: String(reconciliation.escalated_tasks),
              help: STUDY_CLOCK_ESCALATED_TASKS_HELP,
            },
          ]}
        />
      </div>

      <div className="study-clock-grid">
        <div className="page-card field-stack">
          <h3>Set Exact Time</h3>
          <label className="field-stack">
            <FieldLabel label="Effective study time" />
            <input
              type="datetime-local"
              step={1}
              value={exactTimeInput}
              onChange={(event) => setExactTimeInput(event.target.value)}
              disabled={isBusy}
              data-testid="study-clock-datetime-input"
            />
          </label>
          <TimeReferenceStack
            allowDisclosure
            density="compact"
            mode="input_companion"
            studyTimeZone={studyTimeZone}
            timestamp={pendingOverrideUtc}
          />
          <label className="field-stack">
            <FieldLabel label="Reason" help="Optional audit note for the simulated-time change." />
            <input
              type="text"
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              disabled={isBusy}
              placeholder="Optional reason"
              data-testid="study-clock-reason-input"
            />
          </label>
          <div className="study-clock-actions">
            <button
              type="button"
              disabled={isBusy || !exactTimeInput}
              data-testid="study-clock-set-button"
              onClick={() =>
                void runMutation("set", () =>
                  updateStudyClock({
                    override_utc: parseBrowserLocalDateTimeInputValue(exactTimeInput) ?? "",
                    reason: reason.trim() || undefined,
                  }),
                )
              }
            >
              Set study time
            </button>
            <button
              type="button"
              disabled={isBusy}
              data-testid="study-clock-reset-button"
              onClick={() =>
                void runMutation("reset", () =>
                  resetStudyClock({ reason: reason.trim() || undefined }),
                )
              }
            >
              Reset to real time
            </button>
          </div>
          {feedback ? <div className="field-error">{feedback}</div> : null}
        </div>

        <div className="page-card field-stack">
          <h3>Quick Advance</h3>
          <p className="field-hint">
            Advances from the current effective study time and reconciles block lifecycle, overdue
            thresholds, and assignment concern escalation immediately.
          </p>
          <div className="study-clock-quick-actions">
            {[
              { action: "advance-60" as const, label: "+1 hour", minutes: 60 },
              { action: "advance-360" as const, label: "+6 hours", minutes: 360 },
              { action: "advance-1440" as const, label: "+1 day", minutes: 1440 },
            ].map((option) => (
              <button
                key={option.action}
                type="button"
                disabled={isBusy}
                data-testid={`study-clock-${option.label.replace(/\s+/g, "-").toLowerCase()}`}
                onClick={() =>
                  void runMutation(option.action, () =>
                    advanceStudyClock({
                      minutes: option.minutes,
                      reason: reason.trim() || undefined,
                    }),
                  )
                }
              >
                {option.label}
              </button>
            ))}
          </div>
          <div className="study-clock-reconciliation">
            <div>
              <InlineHelpLabel
                label={<strong>Warned tasks:</strong>}
                help={STUDY_CLOCK_WARNED_TASKS_HELP}
                helpLabel="Warned tasks help"
              />{" "}
              {reconciliation.warned_tasks}
            </div>
            <div>
              <InlineHelpLabel
                label={<strong>Escalated tasks:</strong>}
                help={STUDY_CLOCK_ESCALATED_TASKS_HELP}
                helpLabel="Escalated tasks help"
              />{" "}
              {reconciliation.escalated_tasks}
            </div>
            <div>
              <InlineHelpLabel
                label={<strong>Escalated assignment concerns:</strong>}
                help={STUDY_CLOCK_ESCALATED_ASSIGNMENT_CONCERNS_HELP}
                helpLabel="Escalated assignment concern help"
              />{" "}
              {reconciliation.escalated_assignment_concerns}
            </div>
          </div>
        </div>
      </div>
    </PageLayout>
  );
}
