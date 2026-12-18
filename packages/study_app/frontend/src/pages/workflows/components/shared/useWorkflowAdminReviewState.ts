import { useCallback, useEffect, useRef, useState } from "react";
import type { Dispatch, SetStateAction } from "react";

import type { WorkflowAdminReviewState } from "./workflowCoordinatorShared";

export function useWorkflowAdminReviewState(options: {
  isAdminDetailsDrawerOpen: boolean;
  setAdminDetailsDrawerOpen: Dispatch<SetStateAction<boolean>>;
  initialCorrectionPlan: string;
  resetKey: string;
  defaultCorrectionReason?: string;
}): WorkflowAdminReviewState {
  const [correctionReason, setCorrectionReason] = useState(
    options.defaultCorrectionReason ?? "Admin correction",
  );
  const [correctionPlan, setCorrectionPlan] = useState(
    options.initialCorrectionPlan,
  );
  const latestInitialCorrectionPlanRef = useRef(options.initialCorrectionPlan);

  useEffect(() => {
    latestInitialCorrectionPlanRef.current = options.initialCorrectionPlan;
    setCorrectionPlan(options.initialCorrectionPlan);
  }, [options.initialCorrectionPlan]);

  useEffect(() => {
    setCorrectionReason(options.defaultCorrectionReason ?? "Admin correction");
    setCorrectionPlan(latestInitialCorrectionPlanRef.current);
  }, [options.defaultCorrectionReason, options.resetKey]);

  const submitCorrection = useCallback(
    async (
      submitter: (payload: { reason: string; planText: string }) => Promise<void>,
    ) => {
      await submitter({
        reason: correctionReason,
        planText: correctionPlan,
      });
    },
    [correctionPlan, correctionReason],
  );

  return {
    isAdminDetailsDrawerOpen: options.isAdminDetailsDrawerOpen,
    toggleAdminDetailsDrawer: () =>
      options.setAdminDetailsDrawerOpen((current: boolean) => !current),
    correctionReason,
    setCorrectionReason,
    correctionPlan,
    setCorrectionPlan,
    submitCorrection,
  };
}
