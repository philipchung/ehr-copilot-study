import type {
  ChatEhrLookback,
  SectionEntry,
  UtilityQuestionnaire,
} from "../workflowTypes";

export function buildAnesAFormJsonFromEditorState(args: {
  rawFormJson: Record<string, unknown>;
  manualSections: SectionEntry[];
  chatRawText: string;
  chatLookback: ChatEhrLookback;
  chatSections: SectionEntry[];
}) {
  return {
    ...args.rawFormJson,
    manual_chart_review: {
      sections: args.manualSections,
    },
    chat_ehr_chart_review: {
      raw_text: args.chatRawText,
      lookback: args.chatLookback,
      sections: args.chatSections,
    },
  };
}

export function buildAnesAQuestionnaireJsonFromEditorState(args: {
  taskStep: string;
  utilityQuestionnaire: UtilityQuestionnaire;
}) {
  return args.taskStep === "utility_questionnaire"
    ? (args.utilityQuestionnaire as unknown as Record<string, unknown>)
    : {};
}
