import { useEffect, useMemo, useState } from "react";

import type { BlockSummary } from "../../../api/admin";

export function useTaskWorkspaceUiState(args: {
  currentPageRowIds: string[];
}) {
  const [selectedRowIds, setSelectedRowIds] = useState<Set<string>>(new Set());
  const [blockPickerOpen, setBlockPickerOpen] = useState(false);
  const [selectedBlockIntakeHistoryTarget, setSelectedBlockIntakeHistoryTarget] =
    useState<BlockSummary | null>(null);

  useEffect(() => {
    setSelectedRowIds((current) => {
      const allowedRowIds = new Set(args.currentPageRowIds);
      const nextRowIds = Array.from(current).filter((rowId) => allowedRowIds.has(rowId));
      if (nextRowIds.length === current.size) {
        return current;
      }
      return new Set(nextRowIds);
    });
  }, [args.currentPageRowIds]);

  const selectedRowIdList = useMemo(
    () => Array.from(selectedRowIds),
    [selectedRowIds],
  );

  return {
    blockPickerOpen,
    selectedBlockIntakeHistoryTarget,
    selectedRowIdList,
    selectedRowIds,
    setBlockPickerOpen,
    setSelectedBlockIntakeHistoryTarget,
    setSelectedRowIds,
  };
}
