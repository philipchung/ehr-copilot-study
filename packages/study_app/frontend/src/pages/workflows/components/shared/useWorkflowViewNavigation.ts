import { useCallback, useEffect, useRef, useState } from "react";

import type {
  WorkflowViewRoutingOptions,
  WorkflowViewRoutingResult,
} from "./workflowCoordinatorShared";

export function useWorkflowViewNavigation<TView extends string>(
  options: WorkflowViewRoutingOptions<TView>,
): WorkflowViewRoutingResult<TView> {
  const {
    activeView,
    navigateToView,
    requestedView,
    serverWorkflowStep,
    workflowSteps,
  } = options;
  const [pendingView, setPendingView] = useState<TView | null>(null);
  const previousServerWorkflowStep = useRef<TView | undefined>(serverWorkflowStep);

  const goToView = useCallback(
    async (view?: TView, replace = false, deferNormalization = false) => {
      setPendingView(deferNormalization && view ? view : null);
      await navigateToView(view, replace);
    },
    [navigateToView],
  );

  useEffect(() => {
    if (requestedView === pendingView) {
      return;
    }
    if (
      requestedView &&
      !workflowSteps.some((step) => step.key === requestedView)
    ) {
      void goToView(activeView, true);
    }
  }, [activeView, goToView, pendingView, requestedView, workflowSteps]);

  useEffect(() => {
    if (!pendingView) {
      return;
    }
    if (requestedView !== pendingView) {
      setPendingView(null);
      return;
    }
    const pendingStep = workflowSteps.find((step) => step.key === pendingView);
    if (pendingStep?.can_view) {
      setPendingView(null);
    }
  }, [pendingView, requestedView, workflowSteps]);

  useEffect(() => {
    const previousStep = previousServerWorkflowStep.current;
    previousServerWorkflowStep.current = serverWorkflowStep;
    if (
      !serverWorkflowStep ||
      !previousStep ||
      previousStep === serverWorkflowStep
    ) {
      return;
    }
    if (!requestedView || requestedView === previousStep) {
      void goToView(serverWorkflowStep, true, true);
    }
  }, [goToView, requestedView, serverWorkflowStep]);

  return {
    goToView,
    pendingView,
    clearPendingView: () => setPendingView(null),
  };
}
