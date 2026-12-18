import { Modal } from "../../components/common/Modal";
import {
  ActionButton,
  ErrorState,
  LoadingState,
  PageLayout,
} from "../../components/common/PageScaffold";
import { SessionVerificationErrorState } from "../../components/common/SessionVerificationErrorState";
import { useProtectedPage } from "../../hooks/useProtectedPage";
import { adminPageMetadata } from "../../pageMetadata";
import { resolveAdminDisplayTimeZone } from "../../pageUtils";
import { retryQueries } from "../../retryQueries";
import { OperationsControlRail } from "./exports/OperationsControlRail";
import { OperationsExplorerView } from "./exports/OperationsExplorerView";
import { OperationsSettingsDrawer } from "./exports/OperationsSettingsDrawer";
import { useAdminOperationsExplorerState } from "./exports/useAdminOperationsExplorerState";

export function ExportsPage() {
  const page = adminPageMetadata("Operations");
  const auth = useProtectedPage({ requiredRole: "admin" });
  const state = useAdminOperationsExplorerState(auth.isAuthenticated && auth.hasRequiredRole);

  if (auth.isLoading || state.feedQuery.isLoading || state.runtimeSettingsQuery.isLoading) {
    return <LoadingState label="exports" />;
  }
  if (auth.isError) {
    return <SessionVerificationErrorState onRetry={auth.refetch} />;
  }
  if (!auth.isAuthenticated || auth.isForbidden) {
    return null;
  }
  if (
    (state.feedQuery.isError && !state.feedQuery.data) ||
    (state.runtimeSettingsQuery.isError && !state.runtimeSettingsQuery.data)
  ) {
    return (
      <ErrorState
        message="Unable to load operations data."
        onRetry={async () => {
          await retryQueries(state.feedQuery, state.runtimeSettingsQuery);
        }}
      />
    );
  }
  if (!state.settingsForm) {
    return (
      <ErrorState
        message="Unable to load operations settings."
        onRetry={async () => {
          await retryQueries(state.feedQuery, state.runtimeSettingsQuery);
        }}
      />
    );
  }
  const studyTimezone = auth.data!.study_timezone;
  const displayTimeZone = resolveAdminDisplayTimeZone(auth.data!.display_timezone);

  return (
    <PageLayout
      title={page.title}
      description={undefined}
      titleHelp={page.description}
      breadcrumbs={page.breadcrumbs}
      wide
      boundedScroll
      drawerInset
    >
      <div className="admin-operations-page-stack">
        <OperationsControlRail
          displayTimeZone={displayTimeZone}
          isQueueOverdueScanPending={state.isQueueOverdueScanPending}
          isRunExportsPending={state.isRunExportsPending}
          isRunPendingJobsPending={state.isRunPendingJobsPending}
          isRunPgDumpPending={state.isRunPgDumpPending}
          isSendRaterStatusEmailsPending={state.isSendRaterStatusEmailsPending}
          operations={state.runtimeSettingsQuery.data?.operations}
          onQueueOverdueScan={state.onQueueOverdueScan}
          onRunExports={state.onRunExports}
          onRunPendingJobs={state.onRunPendingJobs}
          onRunPgDump={state.onRunPgDump}
          onSendRaterStatusEmails={state.onSendRaterStatusEmails}
          studyTimezone={studyTimezone}
        />
        <OperationsExplorerView
          displayTimeZone={displayTimeZone}
          state={state}
          studyTimezone={studyTimezone}
        />
      </div>
      <OperationsSettingsDrawer
        hasUnsavedSettingsChanges={state.hasUnsavedSettingsChanges}
        isSettingsSavePending={state.isSettingsSavePending}
        isDrawerOpen={state.isDrawerOpen}
        onSaveSettings={state.onSaveSettings}
        onTestWriteAccess={state.onTestWriteAccess}
        pathTestResults={state.pathTestResults}
        settingsFieldErrors={state.settingsFieldErrors}
        settingsSource={state.settingsSource!}
        settingsSaveError={state.settingsSaveError}
        settingsValidationMessages={state.settingsValidationMessages}
        setIsDrawerOpen={state.setIsDrawerOpen}
        setSettingsForm={state.setSettingsForm}
        settingsForm={state.settingsForm}
      />
      {state.isNavigatingAfterSave ? (
        <Modal title="Saving Operations Settings" onClose={() => {}} blocking>
          <div className="field-stack">
            <p>Saving operations settings before leaving this page.</p>
          </div>
        </Modal>
      ) : null}
      {state.shouldShowNavigationWarning ? (
        <Modal title="Leave Without Saving?" onClose={state.onStayOnPage}>
          <div className="field-stack">
            <p>
              {state.hasInvalidSettingsDraft
                ? "This page has invalid operations settings. Leave without saving to discard those invalid changes."
                : state.settingsSaveError
                  ? "The latest operations settings changes could not be saved. Leave without saving to discard them."
                  : "Operations settings still have unsaved changes. Leave without saving to discard them."}
            </p>
            <div className="admin-table-toolbar">
              <ActionButton label="Stay on page" onClick={state.onStayOnPage} variant="outline" />
              <ActionButton
                label="Leave without saving"
                onClick={state.onLeavePageWithoutSaving}
              />
            </div>
          </div>
        </Modal>
      ) : null}
    </PageLayout>
  );
}
