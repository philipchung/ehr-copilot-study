import type { TaskContextResponse } from "../../../api/workflows";
import { TaskDetailCoordinator } from "./taskDetail/TaskDetailCoordinator";

export function TaskDetailCore(props: { context: TaskContextResponse }) {
  return <TaskDetailCoordinator {...props} />;
}
