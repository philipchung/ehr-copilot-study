import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import {
  DEFAULT_CREATE_CASE_VALUES,
  NewCaseForm,
  type CreateCaseFormValues,
} from "./NewCaseForm";

function renderForm(overrides?: Partial<CreateCaseFormValues>) {
  const onFieldChange = vi.fn();

  render(
    <NewCaseForm
      values={{ ...DEFAULT_CREATE_CASE_VALUES, ...overrides }}
      specialtyCounts={{ "Cardiothoracic & Vascular Surgery": 0 }}
      participantPickerValue=""
      availableRaters={[]}
      selectedRaters={[]}
      submitLabel="Create Case"
      onFieldChange={onFieldChange}
      onAddParticipant={() => undefined}
      onRemoveParticipant={() => undefined}
      onSubmit={(event) => event.preventDefault()}
    />,
  );

  return { onFieldChange };
}

describe("NewCaseForm", () => {
  it("renders case classification radios and reports changes", () => {
    const { onFieldChange } = renderForm();
    const caseClassificationGroup = screen.getByRole("group", {
      name: "Case classification",
    });
    const outpatientOption = screen.getByRole("radio", { name: "Outpatient / Elective" });
    const inpatientOption = screen.getByRole("radio", { name: "Inpatient / Urgent" });

    expect(caseClassificationGroup).toBeInTheDocument();
    expect(screen.queryByText(/Used only for final analysis/)).not.toBeInTheDocument();
    fireEvent.click(outpatientOption);
    fireEvent.click(inpatientOption);

    expect(onFieldChange).toHaveBeenNthCalledWith(
      1,
      "case_classification",
      "outpatient_elective",
    );
    expect(onFieldChange).toHaveBeenNthCalledWith(
      2,
      "case_classification",
      "inpatient_urgent",
    );
  });

  it("marks case classification invalid when requested", () => {
    render(
      <NewCaseForm
        values={DEFAULT_CREATE_CASE_VALUES}
        invalidFields={{ case_classification: true }}
        specialtyCounts={{ "Cardiothoracic & Vascular Surgery": 0 }}
        participantPickerValue=""
        availableRaters={[]}
        selectedRaters={[]}
        submitLabel="Create Case"
        onFieldChange={() => undefined}
        onAddParticipant={() => undefined}
        onRemoveParticipant={() => undefined}
        onSubmit={(event) => event.preventDefault()}
      />,
    );

    expect(screen.getByTestId("create-case-classification-group")).toHaveClass("field-invalid");
  });

  it("shows submit-adjacent validation feedback when provided", () => {
    render(
      <NewCaseForm
        values={DEFAULT_CREATE_CASE_VALUES}
        validationMessage="Fix required fields: Patient MRN"
        specialtyCounts={{ "Cardiothoracic & Vascular Surgery": 0 }}
        participantPickerValue=""
        availableRaters={[]}
        selectedRaters={[]}
        submitLabel="Create Case"
        onFieldChange={() => undefined}
        onAddParticipant={() => undefined}
        onRemoveParticipant={() => undefined}
        onSubmit={(event) => event.preventDefault()}
      />,
    );

    const feedback = screen.getByRole("alert");
    expect(feedback).toHaveClass("create-case-submit-error");
    expect(feedback).toHaveTextContent("Fix required fields: Patient MRN");
    expect(screen.getByRole("button", { name: "Create Case" })).toBeInTheDocument();
  });

  it("keeps date fields native and renders the calendar affordance", () => {
    renderForm({
      patient_dob: "1980-04-12",
      procedure_date: "2030-03-15",
    });

    for (const testId of ["create-case-patient-dob", "create-case-procedure-date"]) {
      const input = screen.getByTestId(testId);
      const affordance = input.closest(".date-input-affordance");

      expect(input).toHaveAttribute("type", "date");
      expect(input).toHaveAttribute("data-testid", testId);
      expect(affordance).not.toBeNull();
      expect(
        affordance?.querySelector(".date-input-affordance-icon"),
      ).toBeInTheDocument();
    }
    expect(
      screen.getByRole("button", { name: "Show date picker for Patient Date of Birth" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Show date picker for Procedure Date" }),
    ).toBeInTheDocument();
  });

  it("opens the native date picker when clicking the calendar affordance", () => {
    renderForm();
    const input = screen.getByTestId("create-case-patient-dob") as HTMLInputElement;
    const pickerButton = screen.getByRole("button", {
      name: "Show date picker for Patient Date of Birth",
    });
    const showPicker = vi.fn();
    const focus = vi.spyOn(input, "focus");

    input.showPicker = showPicker;

    fireEvent.click(pickerButton);

    expect(focus).toHaveBeenCalledTimes(1);
    expect(showPicker).toHaveBeenCalledTimes(1);
  });

  it("keeps direct date input clicks available for manual entry", () => {
    renderForm();
    const input = screen.getByTestId("create-case-patient-dob") as HTMLInputElement;
    const showPicker = vi.fn();

    input.showPicker = showPicker;

    fireEvent.click(input);

    expect(showPicker).not.toHaveBeenCalled();
  });

  it("focuses the date input when showPicker is unavailable", () => {
    renderForm();
    const input = screen.getByTestId("create-case-procedure-date") as HTMLInputElement;
    const pickerButton = screen.getByRole("button", {
      name: "Show date picker for Procedure Date",
    });
    const focus = vi.spyOn(input, "focus");

    input.showPicker = undefined as unknown as HTMLInputElement["showPicker"];

    fireEvent.click(pickerButton);

    expect(focus).toHaveBeenCalledTimes(1);
  });

  it("opens the native date picker when pressing Enter on a focused date input", () => {
    renderForm();
    const input = screen.getByTestId("create-case-patient-dob") as HTMLInputElement;
    const showPicker = vi.fn();
    const focus = vi.spyOn(input, "focus");

    input.showPicker = showPicker;
    input.focus();
    fireEvent.keyDown(input, { key: "Enter" });

    expect(focus).toHaveBeenCalled();
    expect(showPicker).toHaveBeenCalledTimes(1);
  });

  it("reports native date input changes", () => {
    const { onFieldChange } = renderForm();

    fireEvent.change(screen.getByTestId("create-case-patient-dob"), {
      target: { value: "1980-04-12" },
    });
    fireEvent.change(screen.getByTestId("create-case-procedure-date"), {
      target: { value: "2030-03-15" },
    });

    expect(onFieldChange).toHaveBeenNthCalledWith(1, "patient_dob", "1980-04-12");
    expect(onFieldChange).toHaveBeenNthCalledWith(2, "procedure_date", "2030-03-15");
  });

  it("does not show help tips on patient identity labels", () => {
    renderForm();

    for (const label of ["Patient MRN", "Patient First Name", "Patient Last Name"]) {
      const labelElement = screen.getByText(label).closest(".field-label");
      expect(labelElement).not.toBeNull();
      expect(
        within(labelElement as HTMLElement).queryByTestId("help-tip-trigger"),
      ).not.toBeInTheDocument();
    }
  });

  it("keeps the specialty radio accessible name scoped to the option label", () => {
    renderForm();

    expect(
      screen.getByRole("radio", {
        name: "Cardiothoracic & Vascular Surgery",
      }),
    ).toBeInTheDocument();
  });

  it("does not toggle the specialty radio when the help tip is activated", () => {
    const { onFieldChange } = renderForm();

    fireEvent.click(
      screen.getAllByLabelText("Specialty examples for Cardiothoracic & Vascular Surgery")[0],
    );

    expect(onFieldChange).not.toHaveBeenCalled();
  });

  it("moves focus through text inputs by arrow keys without breaking caret movement", () => {
    renderForm({ patient_mrn: "MRN-0001" });
    const serviceSelect = screen.getByTestId("create-case-service-select");
    const patientMrn = screen.getByTestId("create-case-patient-mrn") as HTMLInputElement;
    const patientLastName = screen.getByTestId("create-case-patient-last-name");

    patientMrn.focus();
    patientMrn.setSelectionRange(3, 3);
    fireEvent.keyDown(patientMrn, { key: "ArrowLeft" });
    expect(document.activeElement).toBe(patientMrn);

    patientMrn.setSelectionRange(0, 0);
    fireEvent.keyDown(patientMrn, { key: "ArrowLeft" });
    expect(document.activeElement).toBe(serviceSelect);

    patientMrn.focus();
    patientMrn.setSelectionRange(3, 3);
    fireEvent.keyDown(patientMrn, { key: "ArrowDown" });
    expect(document.activeElement).toBe(patientLastName);
  });

  it("navigates from select controls into the visible Create Case grid", () => {
    renderForm();
    const serviceSelect = screen.getByTestId("create-case-service-select");
    const patientMrn = screen.getByTestId("create-case-patient-mrn");
    const patientFirstName = screen.getByTestId("create-case-patient-first-name");

    serviceSelect.focus();
    fireEvent.keyDown(serviceSelect, { key: "ArrowRight" });
    expect(document.activeElement).toBe(patientMrn);

    serviceSelect.focus();
    fireEvent.keyDown(serviceSelect, { key: "ArrowDown" });
    expect(document.activeElement).toBe(patientFirstName);
  });

  it("navigates specialty radios in the visible grid without changing selection", () => {
    const { onFieldChange } = renderForm({
      surgical_specialty: "General Surgery",
    });
    const generalSurgery = screen.getByRole("radio", { name: "General Surgery" });
    const orthopedicSurgery = screen.getByRole("radio", {
      name: "Orthopedic Surgery & Podiatry",
    });
    const neurosurgery = screen.getByRole("radio", { name: "Neurosurgery" });

    generalSurgery.focus();
    fireEvent.keyDown(generalSurgery, { key: "ArrowRight" });
    expect(document.activeElement).toBe(orthopedicSurgery);
    expect(onFieldChange).not.toHaveBeenCalled();

    generalSurgery.focus();
    fireEvent.keyDown(generalSurgery, { key: "ArrowDown" });
    expect(document.activeElement).toBe(neurosurgery);
    expect(onFieldChange).not.toHaveBeenCalled();
  });

  it("selects the focused specialty radio when pressing Enter", () => {
    const { onFieldChange } = renderForm({
      surgical_specialty: "General Surgery",
    });
    const orthopedicSurgery = screen.getByRole("radio", {
      name: "Orthopedic Surgery & Podiatry",
    });

    orthopedicSurgery.focus();
    fireEvent.keyDown(orthopedicSurgery, { key: "Enter" });

    expect(onFieldChange).toHaveBeenCalledWith(
      "surgical_specialty",
      "Orthopedic Surgery & Podiatry",
    );
  });

  it("selects the focused case classification radio when pressing Enter", () => {
    const { onFieldChange } = renderForm();
    const inpatientOption = screen.getByRole("radio", { name: "Inpatient / Urgent" });

    inpatientOption.focus();
    fireEvent.keyDown(inpatientOption, { key: "Enter" });

    expect(onFieldChange).toHaveBeenCalledWith("case_classification", "inpatient_urgent");
  });

  it("keeps textarea arrow keys native until the caret reaches a navigation boundary", () => {
    renderForm({ procedure_name: "Line one\nLine two" });
    const procedureName = screen.getByTestId("create-case-procedure-name") as HTMLTextAreaElement;
    const outpatientClassification = screen.getByRole("radio", {
      name: "Outpatient / Elective",
    });

    procedureName.focus();
    procedureName.setSelectionRange(3, 3);
    fireEvent.keyDown(procedureName, { key: "ArrowDown" });
    expect(document.activeElement).toBe(procedureName);

    procedureName.setSelectionRange(procedureName.value.length, procedureName.value.length);
    fireEvent.keyDown(procedureName, { key: "ArrowDown" });
    expect(document.activeElement).toBe(outpatientClassification);
  });
});
