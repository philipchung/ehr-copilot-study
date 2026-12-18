import { useEffect } from "react";
import type { Dispatch, MutableRefObject, SetStateAction } from "react";

export function useAdminOperationsExplorerFocus(options: {
  focusRowKey: string | null;
  rowRefs: MutableRefObject<Record<string, HTMLElement | null>>;
  setHighlightedRowKey: Dispatch<SetStateAction<string | null>>;
}) {
  useEffect(() => {
    if (!options.focusRowKey) {
      return;
    }
    const row = options.rowRefs.current[options.focusRowKey];
    if (!row) {
      return;
    }
    if (typeof row.scrollIntoView === "function") {
      row.scrollIntoView({ block: "center", behavior: "smooth" });
    }
    options.setHighlightedRowKey(options.focusRowKey);
    const clearHighlight = window.setTimeout(() => {
      options.setHighlightedRowKey((current) => (current === options.focusRowKey ? null : current));
    }, 2800);
    return () => {
      window.clearTimeout(clearHighlight);
    };
  }, [options.focusRowKey, options.rowRefs, options.setHighlightedRowKey]);
}
