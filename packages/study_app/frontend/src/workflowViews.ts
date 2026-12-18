import { asString } from "./lib/routeSearch";
import { sanitizeWorkflowReturnHref } from "./workflowRouting";

export const CASE_WORKFLOW_VIEW_KEYS = [
  "manual_chart_review",
  "chat_ehr_chart_review",
  "updated_plan",
  "utility_questionnaire",
  "submitted",
] as const;

export type CaseWorkflowView = (typeof CASE_WORKFLOW_VIEW_KEYS)[number];

export const TASK_WORKFLOW_VIEW_KEYS = [
  "plan",
  "utility_questionnaire",
  "efficiency_questionnaire",
  "submitted",
] as const;

export type TaskWorkflowView = (typeof TASK_WORKFLOW_VIEW_KEYS)[number];

export const WORKFLOW_ORIGIN_KEYS = [
  "cases",
  "blocks",
  "users",
  "operations",
] as const;

export type WorkflowOrigin = (typeof WORKFLOW_ORIGIN_KEYS)[number];

export const WORKFLOW_PERSONA_KEYS = ["admin", "rater"] as const;

export type WorkflowPersona = (typeof WORKFLOW_PERSONA_KEYS)[number];

export type WorkflowView = CaseWorkflowView | TaskWorkflowView;

export type WorkflowSearch = {
  view?: WorkflowView;
  origin?: WorkflowOrigin;
  persona?: WorkflowPersona;
  return_href?: string;
};

export function sanitizeCaseWorkflowSearch(search: Record<string, unknown>): {
  view?: CaseWorkflowView;
  origin?: WorkflowOrigin;
  persona?: WorkflowPersona;
  return_href?: string;
} {
  const origin = asWorkflowView(WORKFLOW_ORIGIN_KEYS, search.origin);
  const persona = asWorkflowView(WORKFLOW_PERSONA_KEYS, search.persona);
  return {
    view: asWorkflowView(CASE_WORKFLOW_VIEW_KEYS, asString(search.view)),
    origin,
    persona,
    return_href: sanitizeWorkflowReturnHref({
      origin,
      persona,
      returnHref: asString(search.return_href),
    }),
  };
}

export function sanitizeTaskWorkflowSearch(search: Record<string, unknown>): {
  view?: TaskWorkflowView;
  origin?: WorkflowOrigin;
  persona?: WorkflowPersona;
  return_href?: string;
} {
  const origin = asWorkflowView(WORKFLOW_ORIGIN_KEYS, search.origin);
  const persona = asWorkflowView(WORKFLOW_PERSONA_KEYS, search.persona);
  return {
    view: asWorkflowView(TASK_WORKFLOW_VIEW_KEYS, search.view),
    origin,
    persona,
    return_href: sanitizeWorkflowReturnHref({
      origin,
      persona,
      returnHref: asString(search.return_href),
    }),
  };
}

export function normalizeWorkflowView(
  requestedView: string | undefined,
  steps: Array<{ key: string; can_view: boolean; is_current: boolean }>,
) {
  const currentStep = steps.find((step) => step.is_current)?.key;
  const highestAllowedStep = [...steps].reverse().find((step) => step.can_view)?.key;
  const fallbackView = highestAllowedStep ?? currentStep ?? steps[0]?.key ?? undefined;
  if (!requestedView) {
    return currentStep ?? fallbackView;
  }
  const requestedStep = steps.find((step) => step.key === requestedView);
  if (!requestedStep || !requestedStep.can_view) {
    return fallbackView;
  }
  return requestedStep.key;
}

export function buildWorkflowHref(pathname: string, view?: string) {
  if (!view) {
    return pathname;
  }
  return `${pathname}?view=${encodeURIComponent(view)}`;
}

function asWorkflowView<TValue extends string>(
  values: readonly TValue[],
  candidate: unknown,
): TValue | undefined {
  if (typeof candidate !== "string") {
    return undefined;
  }
  return values.includes(candidate as TValue) ? (candidate as TValue) : undefined;
}
