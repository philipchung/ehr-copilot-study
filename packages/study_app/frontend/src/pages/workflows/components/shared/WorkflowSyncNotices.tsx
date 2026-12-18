import { workflowLocalSyncUncertaintySentence } from "./workflowReliabilityCopy";

export type WorkflowLocalSyncStatusNotice = {
  lastAttemptAt: number | null;
  message: string;
};

export type ConnectivityQualityState = {
  quality: "unknown" | "online" | "degraded" | "server_unreachable" | "offline";
  label: string;
  description: string;
  apiReachable?: boolean | null;
  browserOnline?: boolean;
};

export function workflowLocalSyncStatusNoticeMessage(options: {
  connectivityQuality?: ConnectivityQualityState | null;
  syncStatus: string;
}) {
  const sentence = (value: string) =>
    /[.!?]$/.test(value) ? value : `${value}.`;
  const quality = options.connectivityQuality;
  if (quality?.quality === "server_unreachable") {
    return [
      "Server unavailable.",
      workflowLocalSyncUncertaintySentence(),
      "Sync will continue when the server is available.",
    ].join(" ");
  }
  if (quality?.quality === "degraded") {
    return [
      "Sync is taking longer than usual.",
      workflowLocalSyncUncertaintySentence(),
    ].join(" ");
  }
  if (
    quality?.quality === "offline"
  ) {
    const label = quality.label.trim();
    const description = quality.description.trim();
    return [
      sentence(label || options.syncStatus),
      description ? sentence(description) : null,
      workflowLocalSyncUncertaintySentence(),
    ]
      .filter((part): part is string => Boolean(part))
      .join(" ");
  }
  return `${options.syncStatus}. ${workflowLocalSyncUncertaintySentence()}`;
}

export function WorkflowFieldSyncHint(props: {
  className?: string;
  message?: string | null;
  testId?: string;
}) {
  if (!props.message) {
    return null;
  }

  return (
    <p
      className={["field-hint", "workflow-field-sync-hint", props.className]
        .filter(Boolean)
        .join(" ")}
      data-testid={props.testId}
    >
      {props.message}
    </p>
  );
}
