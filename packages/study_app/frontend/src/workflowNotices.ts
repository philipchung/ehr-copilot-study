import { sessionBrowserStorage } from "./browserStorage";

const WORKFLOW_NOTICE_STORAGE_KEY = "study-app:workflow-notice";

export function setWorkflowNotice(message: string) {
  const trimmed = message.trim();
  if (!trimmed) {
    return;
  }
  sessionBrowserStorage.setString(WORKFLOW_NOTICE_STORAGE_KEY, trimmed);
}

export function consumeWorkflowNotice() {
  const stored = sessionBrowserStorage.getString(WORKFLOW_NOTICE_STORAGE_KEY);
  if (!stored) {
    return null;
  }
  sessionBrowserStorage.remove(WORKFLOW_NOTICE_STORAGE_KEY);
  return stored;
}

export function clearWorkflowNotice() {
  sessionBrowserStorage.remove(WORKFLOW_NOTICE_STORAGE_KEY);
}
