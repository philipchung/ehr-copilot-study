import { useCallback, useRef, useState } from "react";

import {
  terminalActionPendingBlocker,
  type WorkflowActionBlocker,
} from "./workflowActionAvailability";

export function useWorkflowTerminalAction(options: {
  onBlocked: (blocker: WorkflowActionBlocker) => void;
}) {
  const { onBlocked } = options;
  const inFlightRef = useRef(false);
  const [pending, setPending] = useState(false);

  const begin = useCallback(() => {
    if (inFlightRef.current) {
      onBlocked(terminalActionPendingBlocker());
      return false;
    }
    inFlightRef.current = true;
    return true;
  }, [onBlocked]);

  const end = useCallback(() => {
    inFlightRef.current = false;
  }, []);

  const reset = useCallback(() => {
    inFlightRef.current = false;
    setPending(false);
  }, []);

  return {
    begin,
    end,
    pending,
    reset,
    setPending,
  };
}
