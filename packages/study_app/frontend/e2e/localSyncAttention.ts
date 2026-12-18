import type { Locator } from "@playwright/test";

export async function localSyncAttentionHasOnlyDraftIssues(dialog: Locator) {
  const issueKinds = await dialog
    .locator(".local-sync-attention-issue-kind")
    .allTextContents()
    .catch(() => []);
  return issueKinds.length > 0 && issueKinds.every((kind) => kind.trim() === "Draft");
}
