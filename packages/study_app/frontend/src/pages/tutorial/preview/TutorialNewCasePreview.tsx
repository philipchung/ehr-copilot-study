import { useMemo, useState } from "react";

import { PageLayout } from "../../../components/common/PageScaffold";
import {
  DEFAULT_CREATE_CASE_VALUES,
  NewCaseForm,
  type CreateCaseFormValues,
} from "../../workflows/components/NewCaseForm";
import {
  NewCaseDuplicateConflictModal,
  type NewCaseDuplicateConflictDisplay,
} from "../../workflows/components/NewCaseDuplicateConflictModal";
import { NewCaseRepeatReminderModal } from "../../workflows/components/NewCaseRepeatReminderModal";
import { TUTORIAL_CREATE_CASE_VALUES } from "../tutorialScenario";
import type { useTutorialWorkflowController } from "../useTutorialWorkflowController";
import { useTutorialActiveRaters, useTutorialSpecialtyCounts } from "./shared";

export function TutorialNewCasePreview(props: {
  controller: ReturnType<typeof useTutorialWorkflowController>;
}) {
  const [values, setValues] = useState<CreateCaseFormValues>({
    ...DEFAULT_CREATE_CASE_VALUES,
    ...TUTORIAL_CREATE_CASE_VALUES,
  });
  const raters = useTutorialActiveRaters();
  const specialtyCounts = useTutorialSpecialtyCounts();
  const [participantPickerValue, setParticipantPickerValue] = useState("");
  const [selectedParticipantIds, setSelectedParticipantIds] = useState<string[]>(["tutorial-rater-a"]);
  const selectedRaters = useMemo(
    () =>
      selectedParticipantIds
        .map((participantId) => raters.find((rater) => rater.id === participantId))
        .filter((rater): rater is (typeof raters)[number] => Boolean(rater)),
    [raters, selectedParticipantIds],
  );
  const availableRaters = useMemo(
    () => raters.filter((rater) => !selectedParticipantIds.includes(rater.id)),
    [raters, selectedParticipantIds],
  );
  const duplicateCaseConflictDisplay =
    useMemo<NewCaseDuplicateConflictDisplay | null>(() => {
      const conflict = props.controller.newCase.duplicateCaseConflict;
      if (!conflict) {
        return null;
      }
      return {
        detail: conflict.detail,
        existingCase: {
          caseDisplayName: conflict.existingCase.caseDisplayName,
          caseId: conflict.existingCase.caseId,
          raterService: conflict.existingCase.raterService,
          procedureDate: conflict.existingCase.procedureDate,
          surgicalSpecialty: conflict.existingCase.surgicalSpecialty,
          status: conflict.existingCase.status,
          anesADisplayName: conflict.existingCase.anesADisplayName,
        },
      };
    }, [props.controller.newCase.duplicateCaseConflict]);

  return (
    <>
      <PageLayout
        title="Create Case"
        description="Enter the required case metadata to begin Anes-A workflow."
        breadcrumbs={[
          { label: "Task Dashboard", href: "/" },
          { label: "New Case" },
        ]}
        narrow
      >
        <NewCaseForm
          values={values}
          invalidFields={props.controller.newCase.invalidFields}
          patientDobErrorMessage={props.controller.newCase.patientDobErrorMessage}
          specialtyCounts={specialtyCounts}
          participantPickerValue={participantPickerValue}
          availableRaters={availableRaters}
          selectedRaters={selectedRaters}
          currentUserId="tutorial-rater-a"
          validationMessage={props.controller.newCase.validationMessage}
          submitLabel="Create case"
          tutorialAnchorId="tutorial-new-case-form"
          onFieldChange={(key, value) => {
            setValues((current) => ({
              ...current,
              [key]: value,
            }));
            props.controller.newCase.onFieldChange(key, value);
          }}
          onAddParticipant={(participantId) => {
            if (!participantId) {
              setParticipantPickerValue("");
              return;
            }
            setSelectedParticipantIds((current) =>
              current.includes(participantId) ? current : [...current, participantId],
            );
            setParticipantPickerValue("");
          }}
          onRemoveParticipant={(participantId) =>
            setSelectedParticipantIds((current) =>
              current.filter((currentId) => currentId !== participantId),
            )
          }
          onSubmit={(event) => {
            event.preventDefault();
            props.controller.newCase.onSubmit(values);
          }}
        />
      </PageLayout>
      {duplicateCaseConflictDisplay ? (
        <NewCaseDuplicateConflictModal
          conflict={duplicateCaseConflictDisplay}
          onClose={props.controller.newCase.closeDuplicateCaseConflict}
          onOpenExistingCase={props.controller.newCase.openExistingCase}
        />
      ) : null}
      {props.controller.newCase.repeatAnesAReminderOpen ? (
        <NewCaseRepeatReminderModal
          message="You already entered an Anes-A case for this procedure date earlier in this tutorial walkthrough. The study recommendation is no more than 1 new Anes-A case per date of surgery/procedure. If this case is an approved exception, you can still proceed."
          onCancel={props.controller.newCase.cancelRepeatAnesAReminder}
          onConfirm={props.controller.newCase.confirmRepeatAnesAReminder}
        />
      ) : null}
    </>
  );
}
