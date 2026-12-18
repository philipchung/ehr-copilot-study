import { useMemo } from "react";

import { TaskContextResponse } from "../../../api/workflows";
import { useDraftSync } from "../../../hooks/useDraftSync";
import {
  buildDraftServerSnapshot,
  buildDraftSessionIdentity,
} from "./shared/draftSession";
import type { WorkflowEditAuthority } from "./shared/useWorkflowEditAuthority";
import { requireCurrentWorkArtifact } from "./shared/currentWorkArtifact";
import { getFormJsonValue } from "../../../terminology";
import {
  DraftState,
  normalizeChatEhrLookback,
  normalizeEfficiencyQuestionnaire,
  normalizeSections,
  normalizeUtilityQuestionnaire,
} from "./workflowTypes";

type WorkflowDraftState = {
  draft: DraftState | null;
  draftSync: ReturnType<typeof useDraftSync>;
  rawFormJson: Record<string, unknown>;
  rawQuestionnaireJson: Record<string, unknown>;
};

type CaseWorkflowRawState = {
  formJson: Record<string, unknown>;
  questionnaireJson: Record<string, unknown>;
  hasManualChartPayload: boolean;
  hasChatPayload: boolean;
  manualSections: ReturnType<typeof normalizeSections>;
  chatSections: ReturnType<typeof normalizeSections>;
  chatRawText: string;
  chatLookback: ReturnType<typeof normalizeChatEhrLookback>;
  utilityQuestionnaire: ReturnType<typeof normalizeUtilityQuestionnaire>;
};

type CaseWorkflowDisplayState = {
  manualSections: ReturnType<typeof normalizeSections>;
  chatSections: ReturnType<typeof normalizeSections>;
  chatRawText: string;
  chatLookback: ReturnType<typeof normalizeChatEhrLookback>;
  utilityQuestionnaire: ReturnType<typeof normalizeUtilityQuestionnaire>;
};

type CaseWorkflowEditorState = {
  planText: string;
  manualSections: ReturnType<typeof normalizeSections>;
  chatSections: ReturnType<typeof normalizeSections>;
  chatRawText: string;
  chatLookback: ReturnType<typeof normalizeChatEhrLookback>;
  utilityQuestionnaire: ReturnType<typeof normalizeUtilityQuestionnaire>;
};

type TaskDetailRawState = {
  formJson: Record<string, unknown>;
  questionnaireJson: Record<string, unknown>;
};

type TaskDetailDisplayState = {
  utilityQuestionnaire: ReturnType<typeof normalizeUtilityQuestionnaire>;
  efficiencyQuestionnaire: ReturnType<typeof normalizeEfficiencyQuestionnaire>;
};

const EMPTY_FORM_JSON: Record<string, unknown> = Object.freeze({});
const EMPTY_QUESTIONNAIRE_JSON: Record<string, unknown> = Object.freeze({});

function taskDraftToDraftState(
  draft: TaskContextResponse["draft"] | undefined,
): DraftState | null {
  if (!draft) {
    return null;
  }
  return {
    draftVersion: draft.draft_version,
    baseFinalVersion: draft.base_final_version,
    planText: draft.plan_text,
    formJson: draft.form_json,
    questionnaireJson: draft.questionnaire_json,
  };
}

function taskFinalToDraftState(
  taskContext: TaskContextResponse | undefined,
): DraftState | null {
  if (!taskContext?.latest_final) {
    return null;
  }
  const currentWorkArtifact = requireCurrentWorkArtifact(taskContext);
  return {
    draftVersion: currentWorkArtifact.draft_version,
    baseFinalVersion: taskContext.latest_final.final_version,
    planText: taskContext.latest_final.plan_text,
    formJson: taskContext.latest_final.form_json,
    questionnaireJson: taskContext.latest_final.questionnaire_json,
  };
}

function useWorkflowDraftState(
  taskContext: TaskContextResponse | undefined,
  editAuthority?: Pick<WorkflowEditAuthority, "canSyncDraft" | "leaseIdentity">,
): WorkflowDraftState {
  const localDraftsEnabled = Boolean(taskContext && !taskContext.workflow.is_admin_view);
  const serverEditableDraftEnabled = Boolean(
    taskContext?.workflow.can_edit && !taskContext.workflow.is_admin_view,
  );
  const syncEnabled = Boolean(editAuthority?.canSyncDraft);
  const initialDraft = useMemo<DraftState | null>(
    () => taskDraftToDraftState(taskContext?.draft),
    [taskContext?.draft],
  );
  const serverDisplayDraft = useMemo<DraftState | null>(
    () => taskFinalToDraftState(taskContext) ?? initialDraft,
    [initialDraft, taskContext],
  );

  const serverIdentity = useMemo(() => {
    if (!taskContext?.task) {
      return null;
    }
    return buildDraftSessionIdentity(taskContext);
  }, [taskContext?.current_work_artifact, taskContext?.draft, taskContext?.task]);

  const serverSnapshot = useMemo(() => {
    if (!taskContext?.task) {
      return null;
    }
    return buildDraftServerSnapshot(taskContext);
  }, [taskContext?.current_work_artifact, taskContext?.draft, taskContext?.task]);

  const draftSync = useDraftSync({
    localDraftsEnabled,
    syncEnabled,
    leaseIdentity: editAuthority?.leaseIdentity ?? null,
    taskId: taskContext?.task.id,
    serverDraft: localDraftsEnabled && serverEditableDraftEnabled ? initialDraft : serverDisplayDraft,
    serverIdentity,
    serverSnapshot,
  });
  const draft = localDraftsEnabled ? draftSync.draftState : serverDisplayDraft;

  return useMemo(
    () => ({
      draftSync,
      draft,
      rawFormJson: (draft?.formJson ?? EMPTY_FORM_JSON) as Record<string, unknown>,
      rawQuestionnaireJson: (draft?.questionnaireJson ??
        EMPTY_QUESTIONNAIRE_JSON) as Record<string, unknown>,
    }),
    [draft, draftSync],
  );
}

export function useCaseWorkflowScreenState(
  taskContext: TaskContextResponse | undefined,
  editAuthority?: Pick<WorkflowEditAuthority, "canSyncDraft" | "leaseIdentity">,
) {
  const draftState = useWorkflowDraftState(taskContext, editAuthority);
  const rawDraftManualPayload = getFormJsonValue(
    draftState.rawFormJson,
    "manual_chart_review",
  ) as Record<string, unknown> | undefined;
  const rawDraftChatPayload = getFormJsonValue(
    draftState.rawFormJson,
    "chat_ehr_chart_review",
  ) as Record<string, unknown> | undefined;

  const raw = useMemo<CaseWorkflowRawState>(() => {
    return {
      formJson: draftState.rawFormJson,
      questionnaireJson: draftState.rawQuestionnaireJson,
      hasManualChartPayload:
        rawDraftManualPayload !== undefined && rawDraftManualPayload !== null,
      hasChatPayload: rawDraftChatPayload !== undefined && rawDraftChatPayload !== null,
      manualSections: normalizeSections(rawDraftManualPayload),
      chatSections: normalizeSections(rawDraftChatPayload),
      chatRawText: String(rawDraftChatPayload?.raw_text ?? ""),
      chatLookback: normalizeChatEhrLookback(
        rawDraftChatPayload?.lookback as Record<string, unknown> | undefined,
      ),
      utilityQuestionnaire: normalizeUtilityQuestionnaire(draftState.rawQuestionnaireJson),
    };
  }, [
    draftState.rawFormJson,
    draftState.rawQuestionnaireJson,
    rawDraftChatPayload,
    rawDraftManualPayload,
  ]);

  const display = useMemo<CaseWorkflowDisplayState>(() => {
    const caseArtifactManualSections = normalizeSections(
      taskContext?.case_artifact.manual_chart_review,
    );
    const caseArtifactChatStructured = taskContext?.case_artifact.chat_ehr_chart_review_structured;
    const caseArtifactChatSections = normalizeSections(caseArtifactChatStructured);
    return {
      manualSections: raw.hasManualChartPayload ? raw.manualSections : caseArtifactManualSections,
      chatSections: raw.hasChatPayload ? raw.chatSections : caseArtifactChatSections,
      chatRawText: raw.hasChatPayload
        ? raw.chatRawText
        : String(taskContext?.case_artifact.chat_ehr_chart_review_raw_text ?? ""),
      chatLookback: raw.hasChatPayload
        ? raw.chatLookback
        : normalizeChatEhrLookback(
            (caseArtifactChatStructured as Record<string, unknown> | undefined)?.lookback,
          ),
      utilityQuestionnaire: raw.utilityQuestionnaire,
    };
  }, [
    raw.chatLookback,
    raw.chatRawText,
    raw.chatSections,
    raw.hasChatPayload,
    raw.hasManualChartPayload,
    raw.manualSections,
    raw.utilityQuestionnaire,
    taskContext?.case_artifact.chat_ehr_chart_review_raw_text,
    taskContext?.case_artifact.chat_ehr_chart_review_structured,
    taskContext?.case_artifact.manual_chart_review,
  ]);

  const editor = useMemo<CaseWorkflowEditorState>(
    () => ({
      planText: draftState.draft?.planText ?? "",
      manualSections: display.manualSections,
      chatSections: display.chatSections,
      chatRawText: display.chatRawText,
      chatLookback: display.chatLookback,
      utilityQuestionnaire: display.utilityQuestionnaire,
    }),
    [display, draftState.draft?.planText],
  );

  return useMemo(
    () => ({
      draft: draftState.draft,
      draftSync: draftState.draftSync,
      raw,
      display,
      editor,
    }),
    [display, draftState.draft, draftState.draftSync, editor, raw],
  );
}

export function useTaskDetailScreenState(
  taskContext: TaskContextResponse | undefined,
  editAuthority?: Pick<WorkflowEditAuthority, "canSyncDraft" | "leaseIdentity">,
) {
  const draftState = useWorkflowDraftState(taskContext, editAuthority);
  const raw = useMemo<TaskDetailRawState>(
    () => ({
      formJson: draftState.rawFormJson,
      questionnaireJson: draftState.rawQuestionnaireJson,
    }),
    [draftState.rawFormJson, draftState.rawQuestionnaireJson],
  );
  const display = useMemo<TaskDetailDisplayState>(
    () => ({
      utilityQuestionnaire: normalizeUtilityQuestionnaire(raw.questionnaireJson),
      efficiencyQuestionnaire: normalizeEfficiencyQuestionnaire(raw.questionnaireJson),
    }),
    [raw.questionnaireJson],
  );

  return useMemo(
    () => ({
      draft: draftState.draft,
      draftSync: draftState.draftSync,
      raw,
      display,
    }),
    [display, draftState.draft, draftState.draftSync, raw],
  );
}
