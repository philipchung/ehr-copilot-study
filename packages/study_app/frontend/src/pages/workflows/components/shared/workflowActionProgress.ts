export type WorkflowActionProgressStatus = "idle" | "running" | "completed" | "failed";

export type WorkflowActionProgressStepStatus =
  | "pending"
  | "running"
  | "completed"
  | "failed";

export type WorkflowActionProgressStep = {
  id: string;
  label: string;
  description?: string;
  detail?: string;
  status: WorkflowActionProgressStepStatus;
};

export type WorkflowActionProgressEvent = {
  id: string;
  createdAt: string;
  label: string;
  message?: string;
  status: Exclude<WorkflowActionProgressStatus, "idle">;
  stepId?: string;
};

export type WorkflowActionProgressState = {
  active: boolean;
  title: string;
  message?: string;
  error?: string;
  status: WorkflowActionProgressStatus;
  steps: WorkflowActionProgressStep[];
  events: WorkflowActionProgressEvent[];
};

export type WorkflowActionProgressStepInput = {
  id: string;
  label: string;
  description?: string;
  detail?: string;
  status?: WorkflowActionProgressStepStatus;
};

export type WorkflowActionProgressEventInput = Omit<WorkflowActionProgressEvent, "id" | "createdAt"> & {
  id?: string;
  createdAt?: string;
};

export type WorkflowActionProgressBeginInput = {
  title: string;
  message?: string;
  steps: WorkflowActionProgressStepInput[];
  event?: WorkflowActionProgressEventInput;
};

export type WorkflowActionProgressUpdateInput = {
  message?: string;
  stepId?: string;
  stepStatus?: WorkflowActionProgressStepStatus;
  stepDetail?: string;
  event?: WorkflowActionProgressEventInput;
};

export type WorkflowActionProgressCompleteInput = {
  message?: string;
  stepId?: string;
  event?: WorkflowActionProgressEventInput;
};

export type WorkflowActionProgressFailInput = {
  message: string;
  stepId?: string;
  event?: WorkflowActionProgressEventInput;
};

export const DEFAULT_WORKFLOW_ACTION_PROGRESS_TITLE = "Workflow action progress";

export function createInitialWorkflowActionProgressState(
  title = DEFAULT_WORKFLOW_ACTION_PROGRESS_TITLE,
): WorkflowActionProgressState {
  return {
    active: false,
    title,
    status: "idle",
    steps: [],
    events: [],
  };
}

function normalizeSteps(
  steps: WorkflowActionProgressStepInput[],
): WorkflowActionProgressStep[] {
  return steps.map((step) => ({
    id: step.id,
    label: step.label,
    description: step.description,
    detail: step.detail,
    status: step.status ?? "pending",
  }));
}

function appendEvent(
  state: WorkflowActionProgressState,
  event: WorkflowActionProgressEventInput | undefined,
): WorkflowActionProgressEvent[] {
  if (!event?.id || !event.createdAt) {
    return state.events;
  }
  return [
    ...state.events,
    {
      id: event.id,
      createdAt: event.createdAt,
      label: event.label,
      message: event.message,
      status: event.status,
      stepId: event.stepId,
    },
  ];
}

function applyStepUpdate(
  steps: WorkflowActionProgressStep[],
  input: {
    stepId?: string;
    stepStatus?: WorkflowActionProgressStepStatus;
    stepDetail?: string;
  },
) {
  if (!input.stepId) {
    return steps;
  }
  return steps.map((step) =>
    step.id === input.stepId
      ? {
          ...step,
          detail: input.stepDetail ?? step.detail,
          status: input.stepStatus ?? step.status,
        }
      : step,
  );
}

function completeOpenSteps(steps: WorkflowActionProgressStep[]) {
  return steps.map((step) =>
    step.status === "pending" || step.status === "running"
      ? { ...step, status: "completed" as const }
      : step,
  );
}

export function beginWorkflowActionProgress(
  _state: WorkflowActionProgressState,
  input: WorkflowActionProgressBeginInput,
): WorkflowActionProgressState {
  return {
    active: true,
    title: input.title,
    message: input.message,
    status: "running",
    steps: normalizeSteps(input.steps),
    events: appendEvent(
      {
        active: true,
        title: input.title,
        message: input.message,
        status: "running",
        steps: [],
        events: [],
      },
      input.event,
    ),
  };
}

export function updateWorkflowActionProgress(
  state: WorkflowActionProgressState,
  input: WorkflowActionProgressUpdateInput,
): WorkflowActionProgressState {
  return {
    ...state,
    active: true,
    message: input.message ?? state.message,
    status: state.status === "idle" ? "running" : state.status,
    steps: applyStepUpdate(state.steps, input),
    events: appendEvent(state, input.event),
  };
}

export function completeWorkflowActionProgress(
  state: WorkflowActionProgressState,
  input: WorkflowActionProgressCompleteInput = {},
): WorkflowActionProgressState {
  return {
    ...state,
    active: true,
    message: input.message ?? state.message,
    status: "completed",
    error: undefined,
    steps: input.stepId
      ? applyStepUpdate(state.steps, {
          stepId: input.stepId,
          stepStatus: "completed",
        })
      : completeOpenSteps(state.steps),
    events: appendEvent(state, input.event),
  };
}

export function failWorkflowActionProgress(
  state: WorkflowActionProgressState,
  input: WorkflowActionProgressFailInput,
): WorkflowActionProgressState {
  return {
    ...state,
    active: true,
    message: input.message,
    error: input.message,
    status: "failed",
    steps: input.stepId
      ? applyStepUpdate(state.steps, {
          stepId: input.stepId,
          stepStatus: "failed",
          stepDetail: input.message,
        })
      : state.steps,
    events: appendEvent(state, input.event),
  };
}

export function resetWorkflowActionProgress(
  title = DEFAULT_WORKFLOW_ACTION_PROGRESS_TITLE,
): WorkflowActionProgressState {
  return createInitialWorkflowActionProgressState(title);
}
