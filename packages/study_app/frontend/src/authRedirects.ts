export const LOGIN_AUTH_ISSUE_QUERY_PARAM = "auth_issue";

export const CREATE_CASE_AUTH_REQUIRED_ISSUE = "create_case_auth_required";

const LOGIN_AUTH_ISSUE_MESSAGES: Record<string, string> = {
  [CREATE_CASE_AUTH_REQUIRED_ISSUE]:
    "Your session was no longer authenticated while creating the case. This can happen after a backend restart, user reseed, sign-out in another tab, or session expiry. Please sign in again; your New Case draft remains saved locally.",
};

export function buildLoginAuthIssueHref(issue: string) {
  const params = new URLSearchParams();
  params.set(LOGIN_AUTH_ISSUE_QUERY_PARAM, issue);
  return `/login?${params.toString()}`;
}

export function resolveLoginAuthIssueMessage(issue: string | null | undefined) {
  return issue ? LOGIN_AUTH_ISSUE_MESSAGES[issue] ?? null : null;
}
