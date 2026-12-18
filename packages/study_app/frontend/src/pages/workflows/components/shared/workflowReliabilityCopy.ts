import type { WorkflowReliabilityUserState } from "./workflowReliabilityPolicy";

export type WorkflowReliabilityCopy = {
  actionHint: string;
  message: string;
  shortLabel: string;
  title: string;
};

export type WorkflowReliabilityCopyContext = {
  localWorkSaved?: boolean;
  operation?: "draft_sync" | "timer_sync" | "workflow_submit" | "lease_check" | "generic";
};

export function workflowLocalSyncUncertaintySentence(options: {
  serverAccepted?: boolean;
  subject?: "work" | "local work" | "local workflow changes" | "timer data" | "draft";
} = {}) {
  const subject = options.subject ?? "local workflow changes";
  if (options.serverAccepted) {
    return `Your ${subject} remains saved in this browser.`;
  }
  return `Study App has not confirmed ${subject} on the server.`;
}

function savedLocalWorkSentence(context: WorkflowReliabilityCopyContext) {
  if (!context.localWorkSaved) {
    return "";
  }
  if (context.operation === "workflow_submit") {
    return ` ${workflowLocalSyncUncertaintySentence()}`;
  }
  return ` ${workflowLocalSyncUncertaintySentence({ serverAccepted: true, subject: "work" })}`;
}

function retryHint(operation: WorkflowReliabilityCopyContext["operation"]) {
  if (operation === "workflow_submit") {
    return "Wait a moment, refresh workflow status, then retry submission.";
  }
  if (operation === "lease_check") {
    return "Wait a moment, then refresh edit ownership.";
  }
  return "Wait a moment, then retry sync.";
}

export function workflowReliabilityCopy(
  state: WorkflowReliabilityUserState,
  context: WorkflowReliabilityCopyContext = {},
): WorkflowReliabilityCopy {
  const localWorkSentence = savedLocalWorkSentence(context);
  const actionHint = retryHint(context.operation);

  if (state === "browser_offline") {
    return {
      actionHint: "Reconnect before submitting workflow progress.",
      message: `Your browser is offline.${localWorkSentence} Reconnect before submitting workflow progress.`,
      shortLabel: "Offline",
      title: "Workflow action unavailable offline",
    };
  }
  if (state === "server_unavailable") {
    return {
      actionHint,
      message: `Study App server is unavailable or cannot be reached.${localWorkSentence} ${actionHint}`,
      shortLabel: "Server unavailable",
      title: "Study App server unavailable",
    };
  }
  if (state === "server_degraded") {
    return {
      actionHint,
      message: `Study App server is responding slowly or reporting degraded readiness.${localWorkSentence} ${actionHint}`,
      shortLabel: "Server slow",
      title: "Study App server is slow",
    };
  }
  if (state === "request_timeout") {
    return {
      actionHint,
      message: `Study App did not respond in time.${localWorkSentence} ${actionHint}`,
      shortLabel: "Request timed out",
      title: "Study App did not respond in time",
    };
  }
  if (state === "server_busy") {
    return {
      actionHint,
      message: `Study App is temporarily busy.${localWorkSentence} ${actionHint}`,
      shortLabel: "Server busy",
      title: "Study App is temporarily busy",
    };
  }
  if (state === "server_error") {
    return {
      actionHint,
      message: `Study App server did not complete the request.${localWorkSentence} ${actionHint}`,
      shortLabel: "Server error",
      title: "Study App server error",
    };
  }
  if (state === "auth_required") {
    return {
      actionHint: "Refresh your session, then retry.",
      message: "Your session must be refreshed before this workflow action can continue.",
      shortLabel: "Session refresh needed",
      title: "Session refresh needed",
    };
  }
  if (state === "domain_conflict") {
    return {
      actionHint: "Refresh workflow status and resolve the conflict.",
      message: "The server has a newer workflow state. Refresh workflow status and resolve the conflict before continuing.",
      shortLabel: "Conflict",
      title: "Workflow conflict",
    };
  }
  if (state === "local_state_mismatch") {
    return {
      actionHint: "Review the local sync issue before continuing.",
      message: "This browser's local workflow state no longer matches the server record. Review the local sync issue before continuing.",
      shortLabel: "Local sync issue",
      title: "Local sync needs review",
    };
  }
  if (state === "unknown_transport") {
    return {
      actionHint,
      message: `The request did not complete.${localWorkSentence} ${actionHint}`,
      shortLabel: "Request incomplete",
      title: "Workflow request did not complete",
    };
  }
  return {
    actionHint: "Review the workflow status before continuing.",
    message: "The workflow action could not continue. Review the workflow status before trying again.",
    shortLabel: "Needs review",
    title: "Workflow needs review",
  };
}
