import { ErrorState, LoadingState } from "../../components/common/PageScaffold";
import { SessionVerificationErrorState } from "../../components/common/SessionVerificationErrorState";
import { retryQueries } from "../../retryQueries";
import { AdminCasesAssignmentsView } from "./cases/AdminCasesAssignmentsView";
import { AdminCasesExplorerView } from "./cases/AdminCasesExplorerView";
import { useAdminCasesPageController } from "./cases/useAdminCasesPageController";
import type {
  AdminCasesPreviewSurface,
  AdminCasesPreviewSurfaceAction,
} from "./useAdminCasesWorkspace";

function PreviewBootstrapState(props: { surface: AdminCasesPreviewSurface }) {
  const runnableActions = props.surface.actions.filter(
    (action): action is AdminCasesPreviewSurfaceAction & { run: () => Promise<void> } =>
      "run" in action,
  );

  return (
    <div className="page-card field-stack">
      <strong>{props.surface.title}</strong>
      <div>{props.surface.message}</div>
      {runnableActions.length ? (
        <div className="button-row">
          {runnableActions.map((action) => (
            <button
              key={action.kind}
              type="button"
              className="ghost-button"
              onClick={() => {
                void action.run();
              }}
            >
              {action.label}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

export function CasesPage() {
  const controller = useAdminCasesPageController();

  if (controller.auth.isLoading || controller.workspace.sharedLoading) {
    return <LoadingState label="admin cases" />;
  }
  if (controller.auth.isError) {
    return <SessionVerificationErrorState onRetry={controller.auth.refetch} />;
  }
  if (!controller.auth.isAuthenticated || controller.auth.isForbidden) {
    return null;
  }
  if (controller.workspace.sharedError) {
    return (
      <ErrorState
        message="Unable to load the admin cases explorer."
        onRetry={controller.workspace.retrySharedData}
      />
    );
  }
  if (controller.workspace.mode === "preview") {
    if (controller.workspace.previewSurface.state === "loading") {
      return <PreviewBootstrapState surface={controller.workspace.previewSurface} />;
    }
    if (controller.workspace.previewSurface.state === "error") {
      return <PreviewBootstrapState surface={controller.workspace.previewSurface} />;
    }
  }
  const browseWorkspace = controller.workspaceKey === "browse";
  const showCasesExplorer = browseWorkspace && controller.view === "cases";

  if (showCasesExplorer && !controller.explorer.casesQuery.data && controller.explorer.casesQuery.isLoading) {
    return <LoadingState label="admin cases" />;
  }
  if (showCasesExplorer && controller.explorer.casesQuery.isError && !controller.explorer.casesQuery.data) {
    return (
      <ErrorState
        message="Unable to load the admin cases explorer."
        onRetry={async () => {
          await retryQueries(controller.explorer.casesQuery);
        }}
      />
    );
  }

  if (showCasesExplorer) {
    return <AdminCasesExplorerView controller={controller} />;
  }

  return <AdminCasesAssignmentsView controller={controller} />;
}
