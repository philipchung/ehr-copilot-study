import type { AppViewMode } from "./appViewMode";
import { toSameOriginInternalHref } from "./appNavigation";
import type { WorkflowOrigin, WorkflowPersona, WorkflowSearch } from "./workflowViews";

export type WorkflowRouteSearch<TView extends string = never> = {
  view?: TView;
  origin?: WorkflowOrigin;
  persona?: WorkflowPersona;
  return_href?: string;
};

function asWorkflowValue<TValue extends string>(
  values: readonly TValue[],
  candidate: unknown,
): TValue | undefined {
  if (typeof candidate !== "string") {
    return undefined;
  }
  return values.includes(candidate as TValue)
    ? (candidate as TValue)
    : undefined;
}

export function resolveWorkflowPersona(search: unknown): WorkflowPersona | undefined {
  if (!search || typeof search !== "object") {
    return undefined;
  }
  return asWorkflowValue(
    ["admin", "rater"] as const,
    (search as Record<string, unknown>).persona,
  );
}

export function workflowHomePath(persona?: WorkflowPersona): "/" | "/admin" {
  return persona === "admin" ? "/admin" : "/";
}

export function workflowRouteOwner(
  search: unknown,
  fallbackMode?: AppViewMode | null,
): WorkflowPersona {
  return resolveWorkflowPersona(search) ?? fallbackMode ?? "rater";
}

function adminReturnPathForOrigin(origin?: WorkflowOrigin): string | undefined {
  switch (origin) {
    case "cases":
    case "blocks":
      return "/admin/cases";
    case "users":
      return "/admin/users";
    case "operations":
      return "/admin/exports";
    default:
      return undefined;
  }
}

export function sanitizeWorkflowReturnHref(args: {
  origin?: WorkflowOrigin;
  persona?: WorkflowPersona;
  returnHref?: string;
}): string | undefined {
  if (args.persona !== "admin" || !args.returnHref) {
    return undefined;
  }
  const allowedPathname = adminReturnPathForOrigin(args.origin);
  if (!allowedPathname) {
    return undefined;
  }
  const internalHref = toSameOriginInternalHref(args.returnHref);
  if (!internalHref) {
    return undefined;
  }
  const url = new URL(internalHref, window.location.origin);
  return url.pathname === allowedPathname ? internalHref : undefined;
}

export function buildWorkflowSearch(args: {
  origin?: WorkflowOrigin;
  persona?: WorkflowPersona;
  returnHref?: string;
}): WorkflowRouteSearch;
export function buildWorkflowSearch<TView extends string>(args: {
  view: TView;
  origin?: WorkflowOrigin;
  persona?: WorkflowPersona;
  returnHref?: string;
}): WorkflowRouteSearch<TView>;
export function buildWorkflowSearch<TView extends string>(args: {
  view?: TView;
  origin?: WorkflowOrigin;
  persona?: WorkflowPersona;
  returnHref?: string;
}): WorkflowRouteSearch<TView> {
  const { view, origin, persona, returnHref } = args;
  const safeReturnHref = sanitizeWorkflowReturnHref({ origin, persona, returnHref });
  return {
    ...(view ? { view } : {}),
    ...(origin ? { origin } : {}),
    ...(persona ? { persona } : {}),
    ...(safeReturnHref ? { return_href: safeReturnHref } : {}),
  };
}

export function buildWorkflowViewSearch<TView extends string>(
  current: Pick<WorkflowSearch, "origin" | "persona" | "return_href">,
  view?: TView,
): WorkflowRouteSearch<TView> {
  if (view) {
    return buildWorkflowSearch({
      view,
      origin: current.origin,
      persona: current.persona,
      returnHref: current.return_href,
    });
  }
  return buildWorkflowSearch({
    origin: current.origin,
    persona: current.persona,
    returnHref: current.return_href,
  });
}

export function workflowOriginFallbackHref(args: {
  origin?: WorkflowOrigin;
  returnHref?: string;
}): string | undefined {
  const safeReturnHref = sanitizeWorkflowReturnHref({
    origin: args.origin,
    persona: "admin",
    returnHref: args.returnHref,
  });
  if (safeReturnHref) {
    return safeReturnHref;
  }
  switch (args.origin) {
    case "cases":
    case "blocks":
      return "/admin/cases";
    case "users":
      return "/admin/users";
    case "operations":
      return "/admin/exports";
    default:
      return undefined;
  }
}

export function buildWorkflowCaseHref(args: {
  caseId: string;
  persona?: WorkflowPersona;
  origin?: WorkflowOrigin;
  returnHref?: string;
}): string {
  if (args.persona !== "admin") {
    return `/cases/${args.caseId}`;
  }
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(
    buildWorkflowSearch({
      origin: args.origin,
      persona: "admin",
      returnHref: args.returnHref,
    }),
  )) {
    params.set(key, value);
  }
  const query = params.toString();
  return query ? `/cases/${args.caseId}?${query}` : `/cases/${args.caseId}`;
}
