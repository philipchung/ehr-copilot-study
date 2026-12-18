import type {
  RecordTaskActivityPayload,
  WorkflowCommandPayload,
} from "../api/requestTypes";

export type QueuedTaskTimerEventPayloadSource = {
  id: string;
  enqueuedAt?: string;
  payload: RecordTaskActivityPayload;
  clientSequence: number;
  clientTimestamp: string;
};

export type TerminalWorkflowTimerEventPayload =
  NonNullable<WorkflowCommandPayload["timer_events"]>[number];

export function markTaskTimerActivityClientSent(
  payload: RecordTaskActivityPayload,
): RecordTaskActivityPayload {
  return {
    ...payload,
    client_sent_at: new Date().toISOString(),
  };
}

function isUuidString(value: unknown): value is string {
  return (
    typeof value === "string" &&
    /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(
      value,
    )
  );
}

export function toTerminalWorkflowTimerEvent(
  event: QueuedTaskTimerEventPayloadSource,
  options: { clientSentAt?: string } = {},
): TerminalWorkflowTimerEventPayload {
  const payload = event.payload;
  const activityId = isUuidString(payload.activity_id) ? payload.activity_id : undefined;
  return {
    ...(activityId ? { activity_id: activityId } : {}),
    ...(payload.client_event_id ? { client_event_id: payload.client_event_id } : {}),
    client_id: payload.client_id,
    client_occurred_at: payload.client_occurred_at,
    client_sent_at:
      options.clientSentAt ??
      payload.client_sent_at ??
      event.enqueuedAt ??
      event.clientTimestamp,
    client_sequence: payload.client_sequence ?? event.clientSequence,
    client_session_id: payload.client_session_id,
    event_type: payload.event_type,
    ...(payload.metadata ? { metadata: payload.metadata } : {}),
    raw_elapsed_seconds: payload.raw_elapsed_seconds,
    system_active_seconds: payload.system_active_seconds,
    task_work_artifact_id: payload.task_work_artifact_id,
  };
}
