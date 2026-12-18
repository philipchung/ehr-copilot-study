import { useEffect, useState } from "react";

import type { ValidationFeedback } from "../../components/common/PageScaffold";
import { useToast } from "../../components/common/ToastProvider";
import type {
  TutorialSectionId,
  TutorialStepId,
} from "../../tutorialGuidance";
import {
  CREATE_CASE_FIELD_LABELS,
  type CreateCaseFormValues,
} from "../workflows/components/NewCaseForm";
import {
  validateChatEhrCompletion,
  resolvedSectionLabels,
  utilityValidationFeedback,
  efficiencyValidationFeedback,
} from "../workflows/components/workflowValidation";
import type {
  ChatEhrLookback,
  EfficiencyQuestionnaire,
  SectionEntry,
  UtilityQuestionnaire,
} from "../workflows/components/workflowTypes";
import { emptyValidationFeedback } from "../workflows/components/workflowTypes";
import {
  TUTORIAL_ANES_A_CASE,
  TUTORIAL_CREATE_CASE_VALUES,
} from "./tutorialScenario";

const INITIAL_PLAN_LOCK_CONFIRMATION_MESSAGE =
  "Submitting your Manual Chart Review & Plan is final and you will no longer be able to edit the Manual Chart Review or Anesthetic Plan before ChatEHR Chart Review.";

const UPDATED_PLAN_LOCK_CONFIRMATION_MESSAGE =
  "Submitting your Updated Anesthetic Plan is final and you will no longer be able to edit this workflow step and prior steps.";

const TASK_PLAN_LOCK_CONFIRMATION_MESSAGE =
  "Submitting your Anesthetic Plan is final and you will no longer be able to edit the Anesthetic Plan.";

const REVIEWER_SECTION_IDS = ["anes_b", "anes_c", "anes_d"] as const;

type ReviewerTutorialSectionId = (typeof REVIEWER_SECTION_IDS)[number];

type CreateCaseInvalidFields = Partial<Record<keyof CreateCaseFormValues, boolean>>;

type TutorialDuplicateCaseConflict = {
  detail: string;
  existingCase: {
    caseDisplayName: string;
    caseId: string;
    raterService: string;
    procedureDate: string;
    surgicalSpecialty: string;
    status: string;
    anesADisplayName: string;
  };
};

type TutorialPlanLockState =
  | {
      kind: "anes_a_initial";
      message: string;
      nextSectionId: "anes_a";
      nextStepId: "anes_a_chat_ehr_chart_review";
    }
  | {
      kind: "anes_a_updated";
      message: string;
      nextSectionId: "anes_a";
      nextStepId: "anes_a_utility_questionnaire";
    }
  | {
      kind: "reviewer";
      message: string;
      sectionId: ReviewerTutorialSectionId;
      nextSectionId: ReviewerTutorialSectionId;
      nextStepId: "reviewer_utility_questionnaire" | "reviewer_efficiency_questionnaire";
    };

function isReviewerTutorialSectionId(
  sectionId: TutorialSectionId,
): sectionId is ReviewerTutorialSectionId {
  return REVIEWER_SECTION_IDS.includes(sectionId as ReviewerTutorialSectionId);
}

function createReviewerSectionMap<T>(value: T): Record<ReviewerTutorialSectionId, T> {
  return {
    anes_b: value,
    anes_c: value,
    anes_d: value,
  };
}

function buildCreateCaseValidationMessage(invalidFieldKeys: Array<keyof CreateCaseFormValues>) {
  if (!invalidFieldKeys.length) {
    return null;
  }
  return `Complete the required fields: ${invalidFieldKeys
    .map((key) => CREATE_CASE_FIELD_LABELS[key] ?? key)
    .join(", ")}`;
}

function requiredCreateCaseFieldKeys(
  values: CreateCaseFormValues,
): Array<keyof CreateCaseFormValues> {
  return (Object.keys(CREATE_CASE_FIELD_LABELS) as Array<keyof CreateCaseFormValues>).filter(
    (key) => String(values[key] ?? "").trim().length === 0,
  );
}

function buildCreateCaseInvalidFields(
  invalidFieldKeys: Array<keyof CreateCaseFormValues>,
): CreateCaseInvalidFields {
  return invalidFieldKeys.reduce<CreateCaseInvalidFields>((accumulator, key) => {
    accumulator[key] = true;
    return accumulator;
  }, {});
}

function calculateAgeOnProcedureDate(patientDob: string, procedureDate: string) {
  if (!patientDob || !procedureDate) {
    return null;
  }
  const dob = new Date(`${patientDob}T00:00:00`);
  const procedure = new Date(`${procedureDate}T00:00:00`);
  if (Number.isNaN(dob.getTime()) || Number.isNaN(procedure.getTime())) {
    return null;
  }
  let age = procedure.getFullYear() - dob.getFullYear();
  const monthDifference = procedure.getMonth() - dob.getMonth();
  if (
    monthDifference < 0 ||
    (monthDifference === 0 && procedure.getDate() < dob.getDate())
  ) {
    age -= 1;
  }
  return age;
}

function buildDuplicateCaseConflict(): TutorialDuplicateCaseConflict {
  return {
    detail:
      "A case with the same MRN and procedure date already exists in the tutorial sandbox.",
    existingCase: {
      caseDisplayName: TUTORIAL_ANES_A_CASE.displayName,
      caseId: TUTORIAL_ANES_A_CASE.caseId,
      raterService: TUTORIAL_CREATE_CASE_VALUES.rater_service === "OR"
        ? "OR"
        : "Inpatient Pre-op Service",
      procedureDate: TUTORIAL_CREATE_CASE_VALUES.procedure_date,
      surgicalSpecialty: TUTORIAL_CREATE_CASE_VALUES.surgical_specialty,
      status: "task_in_progress",
      anesADisplayName: "Avery Chen",
    },
  };
}

function matchesSeededTutorialCase(values: CreateCaseFormValues) {
  return (
    values.patient_mrn.trim() === TUTORIAL_CREATE_CASE_VALUES.patient_mrn &&
    values.procedure_date === TUTORIAL_CREATE_CASE_VALUES.procedure_date
  );
}

function reviewerQuestionnaireStep(
  sectionId: ReviewerTutorialSectionId,
): "reviewer_utility_questionnaire" | "reviewer_efficiency_questionnaire" {
  return sectionId === "anes_d"
    ? "reviewer_efficiency_questionnaire"
    : "reviewer_utility_questionnaire";
}

export function useTutorialWorkflowController(props: {
  sectionId: TutorialSectionId;
  stepId: TutorialStepId;
  onNavigate: (sectionId: TutorialSectionId, stepId: TutorialStepId) => void;
}) {
  const toast = useToast();

  const [newCaseInvalidFields, setNewCaseInvalidFields] =
    useState<CreateCaseInvalidFields>({});
  const [newCaseValidationMessage, setNewCaseValidationMessage] = useState<string | null>(
    null,
  );
  const [patientDobErrorMessage, setPatientDobErrorMessage] = useState<string | null>(null);
  const [underageBlockedDob, setUnderageBlockedDob] = useState<string | null>(null);
  const [duplicateCaseConflict, setDuplicateCaseConflict] =
    useState<TutorialDuplicateCaseConflict | null>(null);
  const [repeatAnesAReminderOpen, setRepeatAnesAReminderOpen] = useState(false);
  const [successfulCaseCreations, setSuccessfulCaseCreations] = useState(0);

  const [anesAValidation, setAnesAValidation] = useState<ValidationFeedback>(
    emptyValidationFeedback(),
  );
  const [reviewerValidation, setReviewerValidation] = useState<ValidationFeedback>(
    emptyValidationFeedback(),
  );
  const [planLockState, setPlanLockState] = useState<TutorialPlanLockState | null>(null);

  const [eligibilityReviewAttested, setEligibilityReviewAttested] = useState(
    createReviewerSectionMap(false),
  );
  const [reviewerSubmitted, setReviewerSubmitted] = useState(
    createReviewerSectionMap(false),
  );
  const [eligibilityReviewModalSectionId, setEligibilityReviewModalSectionId] =
    useState<ReviewerTutorialSectionId | null>(null);
  const [skipDialogSectionId, setSkipDialogSectionId] =
    useState<ReviewerTutorialSectionId | null>(null);
  const [
    skipDialogReturnToEligibilitySectionId,
    setSkipDialogReturnToEligibilitySectionId,
  ] = useState<ReviewerTutorialSectionId | null>(null);

  useEffect(() => {
    setPlanLockState(null);
    if (props.sectionId === "anes_a") {
      setAnesAValidation(emptyValidationFeedback());
      return;
    }
    if (isReviewerTutorialSectionId(props.sectionId)) {
      setReviewerValidation(emptyValidationFeedback());
    }
  }, [props.sectionId, props.stepId]);

  useEffect(() => {
    if (
      isReviewerTutorialSectionId(props.sectionId) &&
      props.stepId === "reviewer_eligibility"
    ) {
      setEligibilityReviewModalSectionId(props.sectionId);
      return;
    }
    setEligibilityReviewModalSectionId(null);
  }, [props.sectionId, props.stepId]);

  useEffect(() => {
    if (
      skipDialogSectionId &&
      (!isReviewerTutorialSectionId(props.sectionId) || props.sectionId !== skipDialogSectionId)
    ) {
      setSkipDialogSectionId(null);
      setSkipDialogReturnToEligibilitySectionId(null);
    }
  }, [props.sectionId, skipDialogSectionId]);

  const clearNewCaseFieldError = <K extends keyof CreateCaseFormValues>(
    key: K,
    nextValue: CreateCaseFormValues[K],
  ) => {
    setNewCaseInvalidFields((current) => {
      if (!current[key]) {
        return current;
      }
      const next = { ...current };
      delete next[key];
      const remainingKeys = Object.keys(next) as Array<keyof CreateCaseFormValues>;
      setNewCaseValidationMessage(buildCreateCaseValidationMessage(remainingKeys));
      return next;
    });
    if (
      key === "patient_dob" &&
      underageBlockedDob &&
      String(nextValue) !== underageBlockedDob
    ) {
      setUnderageBlockedDob(null);
      setPatientDobErrorMessage(null);
    }
  };

  const completeTutorialCaseCreation = () => {
    setDuplicateCaseConflict(null);
    setRepeatAnesAReminderOpen(false);
    setNewCaseInvalidFields({});
    setNewCaseValidationMessage(null);
    setPatientDobErrorMessage(null);
    setUnderageBlockedDob(null);
    setSuccessfulCaseCreations((current) => current + 1);
    toast.success(`Created case ${TUTORIAL_ANES_A_CASE.caseId}.`);
    props.onNavigate("anes_a", "anes_a_manual_chart_review");
  };

  const submitNewCase = (values: CreateCaseFormValues) => {
    const invalidFieldKeys = requiredCreateCaseFieldKeys(values);
    if (invalidFieldKeys.length > 0) {
      setNewCaseInvalidFields(buildCreateCaseInvalidFields(invalidFieldKeys));
      setNewCaseValidationMessage(buildCreateCaseValidationMessage(invalidFieldKeys));
      return;
    }
    setNewCaseInvalidFields({});
    setNewCaseValidationMessage(null);

    const age = calculateAgeOnProcedureDate(values.patient_dob, values.procedure_date);
    if (age !== null && age < 18) {
      setUnderageBlockedDob(values.patient_dob);
      setPatientDobErrorMessage(
        "Patients under age 18 are excluded from the study and cannot be entered.",
      );
      setNewCaseInvalidFields((current) => ({
        ...current,
        patient_dob: true,
      }));
      return;
    }
    setUnderageBlockedDob(null);
    setPatientDobErrorMessage(null);

    if (successfulCaseCreations >= 1 && matchesSeededTutorialCase(values)) {
      setDuplicateCaseConflict(buildDuplicateCaseConflict());
      return;
    }

    if (successfulCaseCreations >= 1) {
      setRepeatAnesAReminderOpen(true);
      return;
    }

    completeTutorialCaseCreation();
  };

  const clearAnesAValidation = () => setAnesAValidation(emptyValidationFeedback());

  const clearReviewerValidation = () => setReviewerValidation(emptyValidationFeedback());

  const completeManualChartReview = (manualSections: SectionEntry[]) => {
    const missingLabels = resolvedSectionLabels(manualSections);
    if (missingLabels.length) {
      setAnesAValidation({
        message: `Complete or mark blank: ${missingLabels.join(", ")}`,
        items: missingLabels,
        sectionKeys: manualSections
          .filter((section) => !section.entry.value.trim() && !section.entry.explicit_blank)
          .map((section) => section.key),
        controlKeys: [],
      });
      return;
    }
    setAnesAValidation(emptyValidationFeedback());
    props.onNavigate("anes_a", "anes_a_chat_ehr_chart_review");
  };

  const requestInitialPlanLock = (
    manualSections: SectionEntry[],
    planText: string,
    onInvalid?: () => void,
  ) => {
    const missingLabels = resolvedSectionLabels(manualSections);
    if (missingLabels.length) {
      setAnesAValidation({
        message: `Complete or mark blank: ${missingLabels.join(", ")}`,
        items: missingLabels,
        sectionKeys: manualSections
          .filter((section) => !section.entry.value.trim() && !section.entry.explicit_blank)
          .map((section) => section.key),
        controlKeys: [],
      });
      onInvalid?.();
      return;
    }
    if (!planText.trim()) {
      setAnesAValidation({
        message: "Anesthetic Plan",
        items: ["Anesthetic Plan"],
        sectionKeys: [],
        controlKeys: ["initial_plan"],
      });
      onInvalid?.();
      return;
    }
    setAnesAValidation(emptyValidationFeedback());
    setPlanLockState({
      kind: "anes_a_initial",
      message: INITIAL_PLAN_LOCK_CONFIRMATION_MESSAGE,
      nextSectionId: "anes_a",
      nextStepId: "anes_a_chat_ehr_chart_review",
    });
  };

  const requestUpdatedPlanLock = (
    planText: string,
    onInvalid?: () => void,
  ) => {
    if (!planText.trim()) {
      setAnesAValidation({
        message: "Updated Anesthetic Plan",
        items: ["Updated Anesthetic Plan"],
        sectionKeys: [],
        controlKeys: ["updated_plan"],
      });
      onInvalid?.();
      return;
    }
    setAnesAValidation(emptyValidationFeedback());
    setPlanLockState({
      kind: "anes_a_updated",
      message: UPDATED_PLAN_LOCK_CONFIRMATION_MESSAGE,
      nextSectionId: "anes_a",
      nextStepId: "anes_a_utility_questionnaire",
    });
  };

  const completeChatEhr = (propsForChat: {
    chatSections: SectionEntry[];
    chatRawText: string;
    chatLookback: ChatEhrLookback;
  }) => {
    const feedback = validateChatEhrCompletion(propsForChat);
    if (feedback.message) {
      setAnesAValidation(feedback);
      return;
    }
    setAnesAValidation(emptyValidationFeedback());
    props.onNavigate("anes_a", "anes_a_updated_plan");
  };

  const submitAnesAQuestionnaire = (value: UtilityQuestionnaire) => {
    const feedback = utilityValidationFeedback(value);
    if (feedback.message) {
      setAnesAValidation(feedback);
      return;
    }
    setAnesAValidation(emptyValidationFeedback());
    toast.success("Case submitted.");
    props.onNavigate("anes_b", "reviewer_eligibility");
  };

  const requestReviewerPlanLock = (
    sectionId: ReviewerTutorialSectionId,
    planText: string,
    onInvalid?: () => void,
  ) => {
    if (!planText.trim()) {
      setReviewerValidation({
        message: "Anesthetic Plan",
        items: ["Anesthetic Plan"],
        sectionKeys: [],
        controlKeys: ["task_plan"],
      });
      onInvalid?.();
      return;
    }
    setReviewerValidation(emptyValidationFeedback());
    setPlanLockState({
      kind: "reviewer",
      message: TASK_PLAN_LOCK_CONFIRMATION_MESSAGE,
      sectionId,
      nextSectionId: sectionId,
      nextStepId: reviewerQuestionnaireStep(sectionId),
    });
  };

  const confirmPlanLock = () => {
    if (!planLockState) {
      return;
    }
    const nextSectionId = planLockState.nextSectionId;
    const nextStepId = planLockState.nextStepId;
    setPlanLockState(null);
    props.onNavigate(nextSectionId, nextStepId);
  };

  const acknowledgeEligibilityReview = (sectionId: ReviewerTutorialSectionId) => {
    setEligibilityReviewAttested((current) => ({
      ...current,
      [sectionId]: true,
    }));
    setEligibilityReviewModalSectionId(null);
    props.onNavigate(sectionId, "reviewer_plan");
  };

  const openSkipDialog = (sectionId: ReviewerTutorialSectionId) => {
    setSkipDialogReturnToEligibilitySectionId(
      eligibilityReviewModalSectionId === sectionId ? sectionId : null,
    );
    setEligibilityReviewModalSectionId(null);
    setSkipDialogSectionId(sectionId);
  };

  const confirmSkipDialog = (sectionId: ReviewerTutorialSectionId) => {
    if (skipDialogSectionId !== sectionId) {
      return;
    }
    setSkipDialogSectionId(null);
    setSkipDialogReturnToEligibilitySectionId(null);
    setEligibilityReviewAttested((current) => ({
      ...current,
      [sectionId]: true,
    }));
    props.onNavigate(sectionId, "reviewer_plan");
  };

  const cancelSkipDialog = () => {
    setSkipDialogSectionId(null);
    if (skipDialogReturnToEligibilitySectionId) {
      setEligibilityReviewModalSectionId(skipDialogReturnToEligibilitySectionId);
      setSkipDialogReturnToEligibilitySectionId(null);
    }
  };

  const submitReviewerUtilityQuestionnaire = (
    sectionId: Exclude<ReviewerTutorialSectionId, "anes_d">,
    value: UtilityQuestionnaire,
  ) => {
    const feedback = utilityValidationFeedback(value);
    if (feedback.message) {
      setReviewerValidation(feedback);
      return;
    }
    setReviewerValidation(emptyValidationFeedback());
    setReviewerSubmitted((current) => ({
      ...current,
      [sectionId]: true,
    }));
    toast.success("Task submitted.");
    if (sectionId === "anes_b") {
      props.onNavigate("anes_c", "reviewer_eligibility");
      return;
    }
    props.onNavigate("anes_d", "reviewer_eligibility");
  };

  const submitReviewerEfficiencyQuestionnaire = (
    sectionId: ReviewerTutorialSectionId,
    value: EfficiencyQuestionnaire,
  ) => {
    const feedback = efficiencyValidationFeedback(value);
    if (feedback.message) {
      setReviewerValidation(feedback);
      return;
    }
    setReviewerValidation(emptyValidationFeedback());
    setReviewerSubmitted((current) => ({
      ...current,
      [sectionId]: true,
    }));
    toast.success("Task submitted.");
  };

  return {
    newCase: {
      duplicateCaseConflict,
      invalidFields: newCaseInvalidFields,
      patientDobErrorMessage,
      repeatAnesAReminderOpen,
      validationMessage: newCaseValidationMessage,
      closeDuplicateCaseConflict: () => setDuplicateCaseConflict(null),
      confirmRepeatAnesAReminder: completeTutorialCaseCreation,
      openExistingCase: () => {
        setDuplicateCaseConflict(null);
        props.onNavigate("anes_a", "anes_a_manual_chart_review");
      },
      onFieldChange: clearNewCaseFieldError,
      onSubmit: submitNewCase,
      cancelRepeatAnesAReminder: () => setRepeatAnesAReminderOpen(false),
    },
    anesA: {
      validation: anesAValidation,
      clearValidation: clearAnesAValidation,
      completeManualChartReview,
      completeChatEhr,
      requestInitialPlanLock,
      requestUpdatedPlanLock,
      submitQuestionnaire: submitAnesAQuestionnaire,
    },
    reviewer: {
      eligibilityReviewModalSectionId,
      reviewerValidation,
      skipDialogSectionId,
      acknowledgeEligibilityReview,
      canShowSkipCaseAction: (sectionId: ReviewerTutorialSectionId) =>
        eligibilityReviewAttested[sectionId] && !reviewerSubmitted[sectionId],
      clearValidation: clearReviewerValidation,
      confirmSkipDialog,
      isSubmitted: (sectionId: ReviewerTutorialSectionId) =>
        reviewerSubmitted[sectionId],
      openSkipDialog,
      requestPlanLock: requestReviewerPlanLock,
      submitEfficiencyQuestionnaire: submitReviewerEfficiencyQuestionnaire,
      submitUtilityQuestionnaire: submitReviewerUtilityQuestionnaire,
      cancelSkipDialog,
    },
    planLock: {
      state: planLockState,
      cancel: () => setPlanLockState(null),
      confirm: confirmPlanLock,
    },
  };
}
