import { type DependencyList, useCallback, useEffect, useState } from "react";

import type { ValidationFeedback } from "../../../../components/common/PageScaffold";
import { focusFirstInvalidControl } from "../workflowValidation";
import { emptyValidationFeedback } from "../workflowTypes";

function validationFeedbackIsEmpty(validation: ValidationFeedback) {
  return (
    validation.message === null &&
    validation.items.length === 0 &&
    validation.sectionKeys.length === 0 &&
    validation.controlKeys.length === 0
  );
}

export function useWorkflowValidationState(resetDeps: DependencyList) {
  const [validation, setValidation] = useState<ValidationFeedback>(emptyValidationFeedback());

  const clearValidation = useCallback(() => {
    setValidation((current) =>
      validationFeedbackIsEmpty(current) ? current : emptyValidationFeedback(),
    );
  }, []);

  useEffect(() => {
    clearValidation();
  }, [clearValidation, ...resetDeps]);

  useEffect(() => {
    if (validation.message) {
      window.requestAnimationFrame(() => {
        focusFirstInvalidControl();
      });
    }
  }, [validation]);

  return {
    clearValidation,
    setValidation,
    validation,
  };
}
