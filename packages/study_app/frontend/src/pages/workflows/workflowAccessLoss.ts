import { useEffect } from "react";

import { useNavigate } from "@tanstack/react-router";

import { ApiError } from "../../api/client";
import { workflowHomePath } from "../../workflowRouting";
import type { WorkflowPersona } from "../../workflowViews";
import { setWorkflowNotice } from "../../workflowNotices";

export function isWorkflowAccessLossError(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 403 || error.status === 404);
}

export function useWorkflowAccessLossRedirect(args: {
  hasLostAccess: boolean;
  message: string;
  persona?: WorkflowPersona;
}) {
  const navigate = useNavigate();

  useEffect(() => {
    if (!args.hasLostAccess) {
      return;
    }
    setWorkflowNotice(args.message);
    void navigate({ to: workflowHomePath(args.persona), replace: true });
  }, [args.hasLostAccess, args.message, args.persona, navigate]);
}
