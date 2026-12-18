import { useRef } from "react";
import type { ChangeEventHandler, FormEvent } from "react";

import type {
  ActiveRaterOption,
  CaseClassification,
  NewCaseContextResponse,
} from "../../../api/workflows";
import { HelpTip } from "../../../components/HelpTip";
import { CalendarIcon, XCircleIcon } from "../../../components/Icons";
import { FieldLabel } from "../../../components/common/PageScaffold";
import { SURGICAL_SPECIALTY_OPTIONS } from "../../../studyConfig";
import { STUDY_TERMINOLOGY } from "../../../studyTerminology";
import { handleCreateCaseKeyboardNavigation } from "./createCaseArrowNavigation";

export type CreateCaseFormValues = {
  rater_service: "OR" | "inpatient_preop_service";
  case_classification: CaseClassificationFormValue;
  patient_mrn: string;
  patient_first_name: string;
  patient_last_name: string;
  patient_dob: string;
  procedure_date: string;
  surgical_specialty: string;
  procedure_name: string;
};

type CaseClassificationFormValue = "" | CaseClassification;

const CASE_CLASSIFICATION_OPTIONS = [
  {
    value: "outpatient_elective",
    label: "Outpatient / Elective",
  },
  {
    value: "inpatient_urgent",
    label: "Inpatient / Urgent",
  },
] as const satisfies readonly {
  value: CaseClassification;
  label: string;
}[];

export const DEFAULT_CREATE_CASE_VALUES: CreateCaseFormValues = {
  rater_service: "OR",
  case_classification: "",
  patient_mrn: "",
  patient_first_name: "",
  patient_last_name: "",
  patient_dob: "",
  procedure_date: "",
  surgical_specialty: "",
  procedure_name: "",
};

export const CREATE_CASE_FIELD_LABELS: Record<keyof CreateCaseFormValues, string> = {
  rater_service: "Anesthetist service",
  case_classification: "Case classification",
  patient_mrn: "Patient MRN",
  patient_first_name: "Patient first name",
  patient_last_name: "Patient last name",
  patient_dob: "Patient date of birth",
  procedure_date: "Procedure date",
  surgical_specialty: "Surgical specialty",
  procedure_name: "Procedure name",
};

type CreateCaseInvalidFields = Partial<Record<keyof CreateCaseFormValues, boolean>>;

function NativeDateInput(props: {
  className?: string;
  createCaseNavKey: string;
  "data-testid": string;
  name: string;
  pickerLabel: string;
  value: string;
  onChange: ChangeEventHandler<HTMLInputElement>;
}) {
  const inputRef = useRef<HTMLInputElement>(null);

  const openDatePicker = () => {
    const input = inputRef.current;

    if (!input) {
      return;
    }

    input.focus();

    try {
      input.showPicker?.();
    } catch {
      // Some browsers expose showPicker but reject it outside supported gestures.
    }
  };

  return (
    <span className="date-input-affordance">
      <button
        type="button"
        className="date-input-affordance-button"
        aria-label={`Show date picker for ${props.pickerLabel}`}
        onClick={openDatePicker}
      >
        <CalendarIcon className="date-input-affordance-icon" />
      </button>
      <input
        ref={inputRef}
        className={props.className}
        data-create-case-nav={props.createCaseNavKey}
        data-testid={props["data-testid"]}
        name={props.name}
        type="date"
        value={props.value}
        onChange={props.onChange}
      />
    </span>
  );
}

function formatCaseCount(value: number) {
  return `${value} ${value === 1 ? "case" : "cases"}`;
}

function specialtyOptionId(value: string) {
  return `surgical-specialty-${value
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/(^-|-$)/g, "")}`;
}

function caseClassificationOptionId(value: CaseClassification) {
  return `case-classification-${value.replace(/_/g, "-")}`;
}

export function NewCaseForm(props: {
  values: CreateCaseFormValues;
  invalidFields?: CreateCaseInvalidFields;
  patientDobErrorMessage?: string | null;
  specialtyCounts?: NewCaseContextResponse["specialty_counts"] | null;
  participantPickerValue: string;
  availableRaters: ActiveRaterOption[];
  selectedRaters: ActiveRaterOption[];
  currentUserId?: string;
  participantsLoading?: boolean;
  participantsErrorMessage?: string | null;
  genericErrorMessage?: string | null;
  validationMessage?: string | null;
  submitLabel: string;
  submitDisabled?: boolean;
  submitTestId?: string;
  submitHelpText?: string;
  tutorialAnchorId?: string;
  onFieldChange: <K extends keyof CreateCaseFormValues>(
    key: K,
    value: CreateCaseFormValues[K],
  ) => void;
  onAddParticipant: (participantUserId: string) => void;
  onRemoveParticipant: (participantUserId: string) => void;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
}) {
  const invalid = props.invalidFields ?? {};

  return (
    <form
      className="field-stack"
      data-tutorial-anchor={props.tutorialAnchorId}
      onKeyDownCapture={handleCreateCaseKeyboardNavigation}
      onSubmit={props.onSubmit}
    >
      <div className="page-grid columns-2">
        <div className="field-stack">
          <FieldLabel
            label="Anesthetist Service"
            help="Choose where you are working when creating this case. This is used for study metadata and downstream reporting."
          />
          <select
            className={invalid.rater_service ? "field-invalid" : ""}
            data-create-case-nav="rater_service"
            data-testid="create-case-service-select"
            name="rater_service"
            value={props.values.rater_service}
            onChange={(event) =>
              props.onFieldChange(
                "rater_service",
                event.target.value as CreateCaseFormValues["rater_service"],
              )
            }
          >
            <option value="OR">OR</option>
            <option value="inpatient_preop_service">Inpatient Pre-op Service</option>
          </select>
        </div>
        <div className="field-stack">
          <FieldLabel label="Patient MRN" />
          <input
            className={invalid.patient_mrn ? "field-invalid" : ""}
            data-create-case-nav="patient_mrn"
            data-testid="create-case-patient-mrn"
            name="patient_mrn"
            placeholder="Patient MRN"
            value={props.values.patient_mrn}
            onChange={(event) => props.onFieldChange("patient_mrn", event.target.value)}
          />
        </div>
        <div className="field-stack">
          <FieldLabel label="Patient First Name" />
          <input
            className={invalid.patient_first_name ? "field-invalid" : ""}
            data-create-case-nav="patient_first_name"
            data-testid="create-case-patient-first-name"
            name="patient_first_name"
            placeholder="Patient first name"
            value={props.values.patient_first_name}
            onChange={(event) => props.onFieldChange("patient_first_name", event.target.value)}
          />
        </div>
        <div className="field-stack">
          <FieldLabel label="Patient Last Name" />
          <input
            className={invalid.patient_last_name ? "field-invalid" : ""}
            data-create-case-nav="patient_last_name"
            data-testid="create-case-patient-last-name"
            name="patient_last_name"
            placeholder="Patient last name"
            value={props.values.patient_last_name}
            onChange={(event) => props.onFieldChange("patient_last_name", event.target.value)}
          />
        </div>
        <div className="field-stack">
          <FieldLabel
            label="Patient Date of Birth"
            help="Enter the patient date of birth. Only adult patients ages 18 and older are eligible for study entry."
          />
          <NativeDateInput
            className={invalid.patient_dob ? "field-invalid" : ""}
            createCaseNavKey="patient_dob"
            data-testid="create-case-patient-dob"
            name="patient_dob"
            pickerLabel="Patient Date of Birth"
            value={props.values.patient_dob}
            onChange={(event) => props.onFieldChange("patient_dob", event.target.value)}
          />
          {props.patientDobErrorMessage ? (
            <div className="field-error">{props.patientDobErrorMessage}</div>
          ) : null}
        </div>
        <div className="field-stack">
          <FieldLabel
            label="Procedure Date"
            help="Enter the scheduled or planned procedure date for this case. Time of day is not tracked in the study app."
          />
          <NativeDateInput
            className={invalid.procedure_date ? "field-invalid" : ""}
            createCaseNavKey="procedure_date"
            data-testid="create-case-procedure-date"
            name="procedure_date"
            pickerLabel="Procedure Date"
            value={props.values.procedure_date}
            onChange={(event) => props.onFieldChange("procedure_date", event.target.value)}
          />
        </div>
      </div>
      <fieldset
        className={`field-stack specialty-fieldset ${invalid.surgical_specialty ? "field-invalid" : ""}`}
      >
        <FieldLabel
          label="Surgical Specialty"
          help="Select Surgical Specialty based on primary surgeon's surgical specialty."
        />
        <div className="radio-stack specialty-grid">
          {SURGICAL_SPECIALTY_OPTIONS.map((option, index) => {
            const optionId = specialtyOptionId(option.value);
            return (
              <div key={option.value} className="specialty-option-row">
                <div className="radio-option specialty-option-label">
                  <input
                    id={optionId}
                    data-create-case-nav={`surgical_specialty:${index}`}
                    type="radio"
                    name="surgical_specialty"
                    value={option.value}
                    checked={props.values.surgical_specialty === option.value}
                    onChange={(event) =>
                      props.onFieldChange("surgical_specialty", event.target.value)
                    }
                  />
                  <div className="specialty-option-copy">
                    <div className="specialty-option-title-row">
                      <label htmlFor={optionId} className="specialty-option-text-label">
                        <span className="specialty-option-name">{option.label}</span>
                      </label>
                      <HelpTip
                        text={option.tooltip}
                        label={`Specialty examples for ${option.label}`}
                      />
                    </div>
                    {props.specialtyCounts ? (
                      <span
                        className="panel-context-label specialty-option-count"
                        aria-hidden="true"
                      >
                        {formatCaseCount(props.specialtyCounts[option.value] ?? 0)} currently in
                        study
                      </span>
                    ) : null}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </fieldset>
      <label>
        <FieldLabel label="Procedure Name" help="Enter the planned procedure name for this case." />
      </label>
      <textarea
        className={invalid.procedure_name ? "field-invalid" : ""}
        data-create-case-nav="procedure_name"
        data-testid="create-case-procedure-name"
        name="procedure_name"
        placeholder="Procedure name"
        rows={3}
        value={props.values.procedure_name}
        onChange={(event) => props.onFieldChange("procedure_name", event.target.value)}
      />
      <fieldset
        className={`field-stack specialty-fieldset case-classification-fieldset ${
          invalid.case_classification ? "field-invalid" : ""
        }`}
        data-testid="create-case-classification-group"
        aria-labelledby="case-classification-label"
      >
        <span id="case-classification-label">
          <FieldLabel label="Case classification" />
        </span>
        <div className="radio-stack case-classification-options">
          {CASE_CLASSIFICATION_OPTIONS.map((option, index) => (
            <label
              key={option.value}
              className="radio-option case-classification-option"
              htmlFor={caseClassificationOptionId(option.value)}
            >
              <input
                id={caseClassificationOptionId(option.value)}
                data-create-case-nav={`case_classification:${index}`}
                data-testid={`create-case-classification-${option.value}`}
                type="radio"
                name="case_classification"
                value={option.value}
                checked={props.values.case_classification === option.value}
                aria-required="true"
                onChange={(event) =>
                  props.onFieldChange(
                    "case_classification",
                    event.target.value as CreateCaseFormValues["case_classification"],
                  )
                }
              />
              <span>{option.label}</span>
            </label>
          ))}
        </div>
      </fieldset>
      <div className="page-card field-stack create-case-participants-card">
        <FieldLabel
          label="Anesthetists Involved in This Case"
          help={`Add the active ${STUDY_TERMINOLOGY.studyRaters} who have already seen this patient or participated in care. These anesthetists will be blocked from Anes-B/C/D evaluator matching. You are included automatically.`}
        />
        {props.participantsLoading ? (
          <div className="panel-empty-state">Loading active study raters…</div>
        ) : props.participantsErrorMessage ? (
          <div className="field-error">{props.participantsErrorMessage}</div>
        ) : (
          <div className="field-stack create-case-participants-body">
            <select
              aria-label="Add anesthetist"
              data-create-case-nav="participant_picker"
              data-testid="create-case-participant-picker"
              value={props.participantPickerValue}
              onChange={(event) => props.onAddParticipant(event.target.value)}
            >
              <option value="">
                {props.availableRaters.length
                  ? "Add anesthetist"
                  : "All active raters already added"}
              </option>
              {props.availableRaters.map((rater) => (
                <option key={rater.id} value={rater.id}>
                  {rater.display_name} ({rater.username})
                </option>
              ))}
            </select>
            <div className="selected-rater-token-list create-case-selected-rater-token-list">
              {props.selectedRaters.map((rater) => {
                const isCurrentUser = rater.id === props.currentUserId;
                return (
                  <div key={rater.id} className="selected-rater-token">
                    <div className="selected-rater-copy">
                      <strong>{rater.display_name}</strong>
                      <span className="selected-rater-meta">
                        {rater.username}
                        {isCurrentUser ? " · Anes-A assignee" : ""}
                      </span>
                    </div>
                    {isCurrentUser ? (
                      <span className="assignment-preview-status-badge status-assigned">
                        Required
                      </span>
                    ) : (
                      <button
                        type="button"
                        className="danger-icon-button"
                        aria-label={`Remove ${rater.display_name}`}
                        title={`Remove ${rater.display_name}`}
                        onClick={() => props.onRemoveParticipant(rater.id)}
                      >
                        <XCircleIcon />
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>
      {props.genericErrorMessage ? <div className="field-error">{props.genericErrorMessage}</div> : null}
      <span className="inline-help">
        <button
          data-create-case-nav="submit"
          data-testid={props.submitTestId}
          type="submit"
          disabled={props.submitDisabled}
        >
          {props.submitLabel}
        </button>
        <HelpTip
          text={props.submitHelpText ?? "Create the case record and open the Anes-A workflow."}
        />
      </span>
      {props.validationMessage ? (
        <div className="field-error create-case-submit-error" role="alert">
          {props.validationMessage}
        </div>
      ) : null}
    </form>
  );
}
