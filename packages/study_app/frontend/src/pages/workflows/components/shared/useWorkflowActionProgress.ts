import { useCallback, useRef, useState } from "react";

import {
  beginWorkflowActionProgress,
  completeWorkflowActionProgress,
  createInitialWorkflowActionProgressState,
  DEFAULT_WORKFLOW_ACTION_PROGRESS_TITLE,
  failWorkflowActionProgress,
  resetWorkflowActionProgress,
  updateWorkflowActionProgress,
  type WorkflowActionProgressBeginInput,
  type WorkflowActionProgressCompleteInput,
  type WorkflowActionProgressEventInput,
  type WorkflowActionProgressFailInput,
  type WorkflowActionProgressState,
  type WorkflowActionProgressUpdateInput,
} from "./workflowActionProgress";

type UseWorkflowActionProgressOptions = {
  title?: string;
  now?: () => Date;
};

function eventDefaults(
  event: WorkflowActionProgressEventInput | undefined,
  fallback: WorkflowActionProgressEventInput,
  nextEventId: () => string,
  now: () => Date,
): WorkflowActionProgressEventInput {
  return {
    ...fallback,
    ...event,
    id: event?.id ?? nextEventId(),
    createdAt: event?.createdAt ?? now().toISOString(),
  };
}

export function useWorkflowActionProgress(
  options: UseWorkflowActionProgressOptions = {},
) {
  const now = options.now ?? (() => new Date());
  const [progress, setProgress] = useState<WorkflowActionProgressState>(() =>
    createInitialWorkflowActionProgressState(
      options.title ?? DEFAULT_WORKFLOW_ACTION_PROGRESS_TITLE,
    ),
  );
  const nextEventNumberRef = useRef(0);

  const nextEventId = useCallback(() => {
    nextEventNumberRef.current += 1;
    return `workflow-action-progress-event-${nextEventNumberRef.current}`;
  }, []);

  const begin = useCallback(
    (input: WorkflowActionProgressBeginInput) => {
      setProgress((current) =>
        beginWorkflowActionProgress(current, {
          ...input,
          event: eventDefaults(
            input.event,
            {
              label: input.title,
              message: input.message,
              status: "running",
            },
            nextEventId,
            now,
          ),
        }),
      );
    },
    [nextEventId, now],
  );

  const update = useCallback(
    (input: WorkflowActionProgressUpdateInput) => {
      setProgress((current) =>
        updateWorkflowActionProgress(current, {
          ...input,
          event: input.event
            ? eventDefaults(input.event, input.event, nextEventId, now)
            : undefined,
        }),
      );
    },
    [nextEventId, now],
  );

  const complete = useCallback(
    (input: WorkflowActionProgressCompleteInput = {}) => {
      setProgress((current) =>
        completeWorkflowActionProgress(current, {
          ...input,
          event: eventDefaults(
            input.event,
            {
              label: "Action completed",
              message: input.message,
              status: "completed",
              stepId: input.stepId,
            },
            nextEventId,
            now,
          ),
        }),
      );
    },
    [nextEventId, now],
  );

  const fail = useCallback(
    (input: WorkflowActionProgressFailInput) => {
      setProgress((current) =>
        failWorkflowActionProgress(current, {
          ...input,
          event: eventDefaults(
            input.event,
            {
              label: "Action failed",
              message: input.message,
              status: "failed",
              stepId: input.stepId,
            },
            nextEventId,
            now,
          ),
        }),
      );
    },
    [nextEventId, now],
  );

  const reset = useCallback(() => {
    setProgress(resetWorkflowActionProgress(options.title));
  }, [options.title]);

  return {
    begin,
    complete,
    fail,
    progress,
    reset,
    update,
  };
}
