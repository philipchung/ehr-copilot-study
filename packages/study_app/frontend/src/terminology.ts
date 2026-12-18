export function visibleAnesAWorkflowStep(value: string | undefined | null) {
  if (!value) {
    return value ?? undefined;
  }
  return value === "initial_plan" ? "manual_chart_review" : value;
}

export function getFormJsonValue(
  formJson: Record<string, unknown> | undefined,
  canonicalKey: "manual_chart_review" | "chat_ehr_chart_review",
) {
  if (!formJson) {
    return undefined;
  }
  return formJson[canonicalKey];
}
