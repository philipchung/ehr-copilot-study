import { useRef, useState } from "react";

import type { BlockSummary } from "../../api/admin";
import type { DraftIssueFocusState } from "./task-workspace/taskWorkspaceTypes";
import type { BlockFormState } from "./cases/blockForms";

export function useAdminCasesPageState() {
  const [timelineTarget, setTimelineTarget] = useState<{
    caseId: string;
    caseDisplayName: string;
  } | null>(null);
  const [highlightedCaseId, setHighlightedCaseId] = useState<string | null>(null);
  const [blockPickerOpen, setBlockPickerOpen] = useState(false);
  const [blockPickerQuery, setBlockPickerQuery] = useState("");
  const [editorOpen, setEditorOpen] = useState(false);
  const [editorTargetLabel, setEditorTargetLabel] = useState<string | null>(null);
  const [editorValues, setEditorValues] = useState<BlockFormState | null>(null);
  const [selectedBlockIntakeHistoryTarget, setSelectedBlockIntakeHistoryTarget] =
    useState<BlockSummary | null>(null);
  const [draftIssuesModalOpen, setDraftIssuesModalOpen] = useState(false);
  const [activeDraftIssueScope, setActiveDraftIssueScope] = useState<DraftIssueFocusState | null>(
    null,
  );
  const [plannerReviewTrayOpen, setPlannerReviewTrayOpen] = useState(false);
  const [plannerReviewFocusRequestKey, setPlannerReviewFocusRequestKey] = useState(0);
  const rowRefs = useRef<Record<string, HTMLElement | null>>({});

  return {
    activeDraftIssueScope,
    blockPickerOpen,
    blockPickerQuery,
    draftIssuesModalOpen,
    editorOpen,
    editorTargetLabel,
    editorValues,
    highlightedCaseId,
    plannerReviewTrayOpen,
    plannerReviewFocusRequestKey,
    rowRefs,
    selectedBlockIntakeHistoryTarget,
    bumpPlannerReviewFocusRequest: () =>
      setPlannerReviewFocusRequestKey((current) => current + 1),
    setActiveDraftIssueScope,
    setBlockPickerOpen,
    setBlockPickerQuery,
    setDraftIssuesModalOpen,
    setEditorOpen,
    setEditorTargetLabel,
    setEditorValues,
    setHighlightedCaseId,
    setPlannerReviewTrayOpen,
    setSelectedBlockIntakeHistoryTarget,
    setTimelineTarget,
    timelineTarget,
  };
}
