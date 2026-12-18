import type { TaskContextResponse } from "../../../../api/workflows";

export type CurrentWorkArtifact = NonNullable<TaskContextResponse["current_work_artifact"]>;

// Draft/session state follows the current work artifact; the task remains the routing identity.
type CurrentWorkArtifactContext = {
  current_work_artifact: object | null;
  task: Pick<TaskContextResponse["task"], "id">;
};

export function requireCurrentWorkArtifact<T extends CurrentWorkArtifactContext>(
  context: T,
): NonNullable<T["current_work_artifact"]> {
  if (!context.current_work_artifact) {
    throw new Error(`Task context ${context.task.id} is missing current_work_artifact.`);
  }
  return context.current_work_artifact;
}
