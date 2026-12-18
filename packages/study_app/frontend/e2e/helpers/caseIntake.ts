import { expect, type Page } from "@playwright/test";

export async function fillCaseIdentity(
  page: Page,
  mrn: string,
  firstName = "Test",
  lastName = "Patient",
) {
  await page.getByTestId("create-case-patient-mrn").fill(mrn);
  await page.getByTestId("create-case-patient-first-name").fill(firstName);
  await page.getByTestId("create-case-patient-last-name").fill(lastName);
}

export async function selectCaseClassification(
  page: Page,
  classification: "outpatient_elective" | "inpatient_urgent" = "outpatient_elective",
) {
  await page.getByTestId(`create-case-classification-${classification}`).check();
}

export async function fillNewCaseDates(
  page: Page,
  {
    patientDob = "1990-01-01",
    procedureDate = "2026-03-24",
    caseClassification = "outpatient_elective",
  }: {
    patientDob?: string;
    procedureDate?: string;
    caseClassification?: "outpatient_elective" | "inpatient_urgent" | null;
  } = {},
) {
  await page.getByTestId("create-case-patient-dob").fill(patientDob);
  await page.getByTestId("create-case-procedure-date").fill(procedureDate);
  if (caseClassification) {
    await selectCaseClassification(page, caseClassification);
  }
}

export async function attestEligibilityReview(page: Page) {
  await page.getByTestId("review-attestation-continue").click();
  await expect(page.getByRole("dialog", { name: "Eligibility Review Required" })).toHaveCount(0);
}
