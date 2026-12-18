import { CaseSummary } from "../../../api/workflows";
import { CompactInfoCard } from "../../../components/common/PageScaffold";
import { buildCaseInfoRows } from "../../../pageUtils";

export type CaseInfoSummary = Pick<
  CaseSummary,
  | "patient_first_name"
  | "patient_last_name"
  | "patient_mrn"
  | "procedure_name"
  | "procedure_date"
  | "surgical_specialty"
  | "subset_selected"
>;

export function CaseInfoSummaryCard(props: {
  title?: string;
  caseInfo: CaseInfoSummary;
  variant?: "default" | "dense";
  tutorialAnchorId?: string;
}) {
  const rows = buildCaseInfoRows({
    patientFirstName: props.caseInfo.patient_first_name,
    patientLastName: props.caseInfo.patient_last_name,
    patientMrn: props.caseInfo.patient_mrn,
    procedureName: props.caseInfo.procedure_name,
    procedureDate: props.caseInfo.procedure_date,
    surgicalSpecialty: props.caseInfo.surgical_specialty,
    subsetSelected: props.caseInfo.subset_selected,
  });

  return (
    <div data-tutorial-anchor={props.tutorialAnchorId}>
      <CompactInfoCard
        title={props.title ?? "Case Info"}
        rows={rows}
        variant={props.variant ?? "default"}
        className="case-info-summary-card"
      />
    </div>
  );
}
