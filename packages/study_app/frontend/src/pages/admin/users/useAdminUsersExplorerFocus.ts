import { useEffect } from "react";
import type { Dispatch, MutableRefObject, SetStateAction } from "react";

import type { UserSummary } from "../../../api/admin";

export function useAdminUsersExplorerFocus(options: {
  focusUserId: string | undefined;
  users: UserSummary[];
  rowRefs: MutableRefObject<Record<string, HTMLElement | null>>;
  setHighlightedUserId: Dispatch<SetStateAction<string | null>>;
}) {
  const visibleUserIds = options.users.map((user) => user.id).join("|");

  useEffect(() => {
    if (!options.focusUserId) {
      return;
    }
    const focusUserId = options.focusUserId;
    const row = options.rowRefs.current[focusUserId];
    if (!row) {
      return;
    }
    row.scrollIntoView({ block: "center", behavior: "smooth" });
    options.setHighlightedUserId((current) =>
      current === focusUserId ? current : focusUserId,
    );
    const clearHighlight = window.setTimeout(() => {
      options.setHighlightedUserId((current) => (current === focusUserId ? null : current));
    }, 2800);
    return () => {
      window.clearTimeout(clearHighlight);
    };
  }, [options.focusUserId, options.rowRefs, options.setHighlightedUserId, visibleUserIds]);
}
