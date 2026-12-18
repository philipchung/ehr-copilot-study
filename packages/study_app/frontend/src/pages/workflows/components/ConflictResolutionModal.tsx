import { CHART_REVIEW_SECTIONS } from "../../../studyConfig";
import { getFormJsonValue } from "../../../terminology";
import {
  describeChatEhrLookback,
  DraftState,
  TextEntry,
  normalizeEfficiencyQuestionnaire,
  normalizeChatEhrLookback,
  normalizeSections,
  normalizeUtilityQuestionnaire,
} from "./workflowTypes";
import { Modal } from "../../../components/common/Modal";

type DraftDifferenceRow = {
  label: string;
  localValue: string;
  serverValue: string;
  reason: DraftDifferenceReason;
};

type DraftDifferenceReason = "local_only" | "server_only" | "changed";

const EMPTY_VALUE_LABELS = new Set([
  "Not recorded.",
  "No plan text recorded.",
  "Not answered",
]);

const DRAFT_DIFFERENCE_REASON_LABELS: Record<DraftDifferenceReason, string> = {
  local_only: "Local only",
  server_only: "Server only",
  changed: "Changed in both",
};

function hasRecordedDraftValue(value: string) {
  const trimmed = value.trim();
  return trimmed.length > 0 && !EMPTY_VALUE_LABELS.has(trimmed);
}

function getDraftDifferenceReason(
  localValue: string,
  serverValue: string,
): DraftDifferenceReason {
  const hasLocalValue = hasRecordedDraftValue(localValue);
  const hasServerValue = hasRecordedDraftValue(serverValue);
  if (hasLocalValue && !hasServerValue) {
    return "local_only";
  }
  if (!hasLocalValue && hasServerValue) {
    return "server_only";
  }
  return "changed";
}

function summarizeTextEntry(
  entry: TextEntry | undefined | null,
  emptyLabel = "Not recorded.",
) {
  if (!entry) {
    return emptyLabel;
  }
  if (entry.explicit_blank) {
    return "Intentionally Blank";
  }
  return entry.value.trim() || emptyLabel;
}

function summarizeLongValue(value: string, emptyLabel = "Not recorded.") {
  const trimmed = value.trim();
  return trimmed || emptyLabel;
}

function buildDraftComparableRows(
  draft: DraftState,
): Array<{ label: string; value: string }> {
  const rows: Array<{ label: string; value: string }> = [
    {
      label: "Anesthetic Plan",
      value: summarizeLongValue(draft.planText, "No plan text recorded."),
    },
  ];

  const manualSections = normalizeSections(
    typeof getFormJsonValue(draft.formJson, "manual_chart_review") ===
      "object" && getFormJsonValue(draft.formJson, "manual_chart_review")
      ? getFormJsonValue(draft.formJson, "manual_chart_review")
      : null,
  );
  for (const section of manualSections) {
    rows.push({
      label: `Manual Chart Review / ${section.label}`,
      value: summarizeTextEntry(section.entry),
    });
  }

  const chatPayload =
    typeof getFormJsonValue(draft.formJson, "chat_ehr_chart_review") ===
      "object" && getFormJsonValue(draft.formJson, "chat_ehr_chart_review")
      ? (getFormJsonValue(draft.formJson, "chat_ehr_chart_review") as Record<
          string,
          unknown
        >)
      : null;
  rows.push({
    label: "ChatEHR Raw Data",
    value: summarizeLongValue(
      typeof chatPayload?.raw_text === "string" ? chatPayload.raw_text : "",
    ),
  });
  rows.push({
    label: "ChatEHR Time Lookback Period",
    value: describeChatEhrLookback(
      normalizeChatEhrLookback(chatPayload?.lookback),
    ),
  });
  const chatSections = normalizeSections(chatPayload);
  for (const section of chatSections) {
    rows.push({
      label: `ChatEHR Chart Review / ${section.label}`,
      value: summarizeTextEntry(section.entry),
    });
  }

  const utilityQuestionnaire = normalizeUtilityQuestionnaire(
    draft.questionnaireJson,
  );
  const hasUtilityShape =
    utilityQuestionnaire.sections.length > 0 ||
    utilityQuestionnaire.near_miss !== null ||
    utilityQuestionnaire.clinical_impact !== null;
  if (hasUtilityShape) {
    function addGrades(
      label: string,
      severity?: number | null,
      consequence?: number | null,
    ) {
      rows.push(
        {
          label: label + " / Harm Severity",
          value: String(severity ?? "Not answered"),
        },
        {
          label: label + " / Operational Consequence",
          value: String(consequence ?? "Not answered"),
        },
      );
    }
    if (utilityQuestionnaire.near_miss)
      addGrades(
        "Near Miss",
        utilityQuestionnaire.near_miss_harm_severity,
        utilityQuestionnaire.near_miss_operational_consequence,
      );
    if (
      utilityQuestionnaire.clinical_impact &&
      utilityQuestionnaire.clinical_impact !== "No Impact"
    )
      addGrades(
        "Clinical Impact",
        utilityQuestionnaire.clinical_impact_harm_severity,
        utilityQuestionnaire.clinical_impact_operational_consequence,
      );
    for (const section of utilityQuestionnaire.sections) {
      const sectionLabel =
        CHART_REVIEW_SECTIONS.find((item) => item.key === section.key)?.label ??
        section.key;
      if (section.rating === "Helpful" || section.rating === "Harmful")
        addGrades(
          "Utility Questionnaire / " + sectionLabel,
          section.harm_severity,
          section.operational_consequence,
        );
      rows.push({
        label: `Utility Questionnaire / ${sectionLabel} / Rating`,
        value: section.rating ?? "Not answered",
      });
      rows.push({
        label: `Utility Questionnaire / ${sectionLabel} / Rationale`,
        value: summarizeTextEntry(section.rationale),
      });
    }
    rows.push({
      label: "Near Miss",
      value:
        utilityQuestionnaire.near_miss === null
          ? "Not answered"
          : utilityQuestionnaire.near_miss
            ? "Yes"
            : "No",
    });
    rows.push({
      label: "Near Miss Rationale",
      value: summarizeTextEntry(utilityQuestionnaire.near_miss_rationale),
    });
    rows.push({
      label: "Clinical Impact",
      value: utilityQuestionnaire.clinical_impact ?? "Not answered",
    });
    rows.push({
      label: "Clinical Impact Rationale",
      value: summarizeTextEntry(utilityQuestionnaire.clinical_impact_rationale),
    });
  }

  const efficiencyQuestionnaire = normalizeEfficiencyQuestionnaire(
    draft.questionnaireJson,
  );
  if (efficiencyQuestionnaire.additional_manual_chart_review !== null) {
    rows.push({
      label: "Additional manual chart review required",
      value: efficiencyQuestionnaire.additional_manual_chart_review
        ? "Yes"
        : "No",
    });
    rows.push({
      label: "Additional chart review reason",
      value: summarizeTextEntry(efficiencyQuestionnaire.reason),
    });
  }

  return rows;
}

function collectDraftDifferences(
  localDraft: DraftState,
  serverDraft: DraftState,
): DraftDifferenceRow[] {
  const localRows = buildDraftComparableRows(localDraft);
  const serverRows = buildDraftComparableRows(serverDraft);
  const serverByLabel = new Map(
    serverRows.map((row) => [row.label, row.value]),
  );
  const seen = new Set<string>();
  const differences: DraftDifferenceRow[] = [];

  for (const localRow of localRows) {
    const serverValue = serverByLabel.get(localRow.label) ?? "Not recorded.";
    seen.add(localRow.label);
    if (localRow.value !== serverValue) {
      differences.push({
        label: localRow.label,
        localValue: localRow.value,
        serverValue,
        reason: getDraftDifferenceReason(localRow.value, serverValue),
      });
    }
  }

  for (const serverRow of serverRows) {
    if (seen.has(serverRow.label)) {
      continue;
    }
    differences.push({
      label: serverRow.label,
      localValue: "Not recorded.",
      serverValue: serverRow.value,
      reason: getDraftDifferenceReason("Not recorded.", serverRow.value),
    });
  }

  return differences;
}

export function ConflictResolutionModal(props: {
  localDraft: DraftState;
  serverDraft: DraftState;
  onKeepMine: () => void;
  onUseServer: () => void;
}) {
  const differences = collectDraftDifferences(
    props.localDraft,
    props.serverDraft,
  );
  const versionContext = [
    `Version context: local draft v${props.localDraft.draftVersion}`,
    `/ final v${props.localDraft.baseFinalVersion}; server draft v${props.serverDraft.draftVersion}`,
    `/ final v${props.serverDraft.baseFinalVersion}.`,
  ].join(" ");

  return (
    <Modal
      title="Resolve draft conflict"
      onClose={() => undefined}
      wide
      blocking
    >
      <div className="field-stack">
        <p>
          Your browser has a saved draft that differs from the server. Keep the
          local copy to preserve current edits, or use the server version if it
          is correct.
        </p>
        <p className="field-hint">{versionContext}</p>
        {differences.length ? (
          <div className="draft-diff-table-wrap">
            <table className="draft-diff-table">
              <thead>
                <tr>
                  <th>Field</th>
                  <th>Reason</th>
                  <th>Local draft</th>
                  <th>Server draft</th>
                </tr>
              </thead>
              <tbody>
                {differences.map((difference) => (
                  <tr key={difference.label}>
                    <th scope="row">{difference.label}</th>
                    <td>
                      <span
                        className={`draft-diff-reason draft-diff-reason-${difference.reason}`}
                      >
                        {DRAFT_DIFFERENCE_REASON_LABELS[difference.reason]}
                      </span>
                    </td>
                    <td>
                      <div className="draft-diff-value">
                        {difference.localValue}
                      </div>
                    </td>
                    <td>
                      <div className="draft-diff-value">
                        {difference.serverValue}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="page-card">
            No content differences were found. This usually means the server
            draft version changed without changing the actual task content.
          </div>
        )}
        <p className="field-hint" id="draft-conflict-default-hint">
          Default: keep local copy for active edits made in this browser.
        </p>
        <div className="modal-actions">
          <button
            type="button"
            className="ghost-button"
            onClick={props.onUseServer}
          >
            Use server version
          </button>
          <button
            type="button"
            className="primary-button"
            aria-describedby="draft-conflict-default-hint"
            onClick={props.onKeepMine}
          >
            Keep local copy
          </button>
        </div>
      </div>
    </Modal>
  );
}
