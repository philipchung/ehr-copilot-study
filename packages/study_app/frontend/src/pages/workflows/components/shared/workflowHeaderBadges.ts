import type { HeaderBadge } from "../../../../components/common/PageScaffold";
import { SUBSET_SELECTED_HELP } from "../../../../lifecycleHelp";
import { humanizeTaskStatus } from "../../../../pageUtils";

export function workflowTaskStatusHeaderBadge(status: string): HeaderBadge {
  if (status === "task_locked") {
    return { label: humanizeTaskStatus(status), tone: "locked" };
  }
  if (
    status === "task_needs_reassignment" ||
    status === "task_needs_assignment" ||
    status === "task_overdue_warning" ||
    status === "task_overdue_escalated"
  ) {
    return { label: humanizeTaskStatus(status), tone: "danger" };
  }
  if (status === "task_assigned" || status === "task_in_progress") {
    return { label: humanizeTaskStatus(status), tone: "assigned" };
  }
  return { label: humanizeTaskStatus(status), tone: "not-applicable" };
}

export function workflowSubsetHeaderBadge(
  subsetSelected: boolean | null | undefined,
): HeaderBadge | null {
  if (!subsetSelected) {
    return null;
  }
  return {
    label: "Subset Case",
    title: SUBSET_SELECTED_HELP,
    tone: "locked",
  };
}
