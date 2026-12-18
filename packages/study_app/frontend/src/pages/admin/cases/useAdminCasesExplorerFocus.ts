import { useEffect } from "react";

import type { AdminCasesPageController } from "./useAdminCasesPageController";

export function useAdminCasesExplorerFocus(options: {
  focusCaseId: string | undefined;
  items: AdminCasesPageController["explorer"]["data"]["items"];
  rowRefs: AdminCasesPageController["selection"]["rowRefs"];
  setHighlightedCaseId: AdminCasesPageController["selection"]["setHighlightedCaseId"];
}) {
  useEffect(() => {
    if (!options.focusCaseId) {
      return;
    }
    const row = options.rowRefs.current[options.focusCaseId];
    if (!row) {
      return;
    }
    row.scrollIntoView({ block: "center", behavior: "smooth" });
    options.setHighlightedCaseId(options.focusCaseId);
    const clearHighlight = window.setTimeout(() => {
      options.setHighlightedCaseId((current) => (current === options.focusCaseId ? null : current));
    }, 2800);
    return () => window.clearTimeout(clearHighlight);
  }, [options.focusCaseId, options.items, options.rowRefs, options.setHighlightedCaseId]);
}
