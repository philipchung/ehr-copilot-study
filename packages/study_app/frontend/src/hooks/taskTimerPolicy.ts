export const TASK_TIMER_IDLE_TIMEOUT_MS = 30_000;
export const TASK_TIMER_HEARTBEAT_INTERVAL_MS = 10_000;
export const TASK_TIMER_MOUSEMOVE_THROTTLE_MS = 1_000;

export const TASK_TIMER_AUTO_RESUME_REASONS = new Set([
  "document_hidden_timeout",
  "idle_timeout",
  "pagehide",
  "window_blur_timeout",
]);

export const TASK_TIMER_MOUNT_POLICIES = {
  MANUAL: "manual",
  START_FRESH_TASK: "start_fresh_task",
  RESUME_SERVER_STARTED_TASK: "resume_server_started_task",
  START_OR_RESUME: "start_or_resume",
} as const;

export type TaskTimerMountPolicy =
  (typeof TASK_TIMER_MOUNT_POLICIES)[keyof typeof TASK_TIMER_MOUNT_POLICIES];

export type TaskTimerState = "not_started" | "running" | "paused";

type MountPolicyState = {
  hasLocalStart: boolean;
  isRunning: boolean;
  systemActiveSeconds: number;
  timerState: TaskTimerState;
};

export function shouldStartTimerOnMount(
  policy: TaskTimerMountPolicy,
  state: MountPolicyState,
) {
  if (state.isRunning) {
    return false;
  }
  if (
    (policy === TASK_TIMER_MOUNT_POLICIES.RESUME_SERVER_STARTED_TASK ||
      policy === TASK_TIMER_MOUNT_POLICIES.START_OR_RESUME) &&
    state.timerState === "running"
  ) {
    return false;
  }
  if (
    (policy === TASK_TIMER_MOUNT_POLICIES.START_FRESH_TASK ||
      policy === TASK_TIMER_MOUNT_POLICIES.START_OR_RESUME) &&
    !state.hasLocalStart &&
    state.timerState === "not_started" &&
    state.systemActiveSeconds <= 0
  ) {
    return true;
  }
  return false;
}
