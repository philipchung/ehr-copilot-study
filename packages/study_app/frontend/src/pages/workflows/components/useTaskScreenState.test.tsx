import { renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { TaskContextResponse } from "../../../api/workflows";
import { CHART_REVIEW_SECTIONS } from "../../../studyConfig";
import { useCaseWorkflowScreenState, useTaskDetailScreenState } from "./useTaskScreenState";

const { useDraftSyncMock } = vi.hoisted(() => ({
  useDraftSyncMock: vi.fn(),
}));

vi.mock("../../../hooks/useDraftSync", () => ({
  useDraftSync: useDraftSyncMock,
}));

function buildSections(prefix: string) {
  return CHART_REVIEW_SECTIONS.map((section) => ({
    key: section.key,
    label: section.label,
    entry: {
      value: `${prefix} ${section.label}`,
      explicit_blank: false,
    },
  }));
}

function buildContext(): TaskContextResponse {
  return {
    case_artifact: {
      chat_ehr_chart_review_raw_text: "Artifact raw text",
      chat_ehr_chart_review_structured: {
        lookback: {
          option: "7_days",
          custom_start_date: "",
          custom_end_date: "",
        },
        sections: buildSections("Artifact"),
      },
      manual_chart_review: {
        sections: buildSections("Manual artifact"),
      },
    },
    case: {
      id: "CASE-1",
      case_id: "CASE-1",
      procedure_name: "Appendectomy",
      procedure_date: "2030-03-15",
    },
    current_work_artifact: {
      draft_version: 2,
      final_version: 0,
      id: "artifact-1",
      raw_elapsed_seconds: 0,
      system_active_seconds: 0,
      task_step: "chat_ehr_chart_review",
      timer_state: "not_started",
      opened_at: null,
      questionnaire_started_at: null,
      started_at: null,
      submitted_at: null,
      locked_at: null,
    },
    draft: {
      base_final_version: 0,
      draft_version: 2,
      form_json: {
        chat_ehr_chart_review: {
          raw_text: "",
          lookback: {
            option: null,
            custom_start_date: null,
            custom_end_date: null,
          },
          sections: [
            {
              key: CHART_REVIEW_SECTIONS[0]?.key ?? "patient_info",
              label: CHART_REVIEW_SECTIONS[0]?.label ?? "Patient Info",
              entry: { value: "", explicit_blank: false },
            },
          ],
        },
      },
      plan_text: "Draft plan",
      questionnaire_json: {},
    },
    final_history: [],
    latest_final: null,
    task: {
      draft_version: 2,
      final_version: 0,
      id: "TASK-A-1",
      status: "task_in_progress",
      task_step: "chat_ehr_chart_review",
      assignee_user_id: "22222222-2222-2222-2222-222222222222",
    },
    workflow: {
      can_edit: true,
      is_admin_view: false,
      steps: [],
    },
  } as unknown as TaskContextResponse;
}

const editAuthority = {
  canSyncDraft: true,
  leaseIdentity: {
    client_device_id: "device-test",
    client_session_id: "session-test",
    tab_instance_id: "tab-test",
    task_work_artifact_id: "artifact-1",
  },
};

describe("useCaseWorkflowScreenState", () => {
  beforeEach(() => {
    useDraftSyncMock.mockReset();
    useDraftSyncMock.mockImplementation(({ serverDraft }) => ({
      clearLocalDraft: vi.fn(async () => undefined),
      conflict: null,
      draftState: serverDraft,
      flushDraft: vi.fn(async () => undefined),
    }));
  });

  it("separates raw, display, and editor ChatEHR state for present blank drafts", () => {
    const { result } = renderHook(() =>
      useCaseWorkflowScreenState(buildContext(), editAuthority),
    );

    expect(useDraftSyncMock).toHaveBeenCalledWith(
      expect.objectContaining({ localDraftsEnabled: true, syncEnabled: true }),
    );
    expect(result.current.raw.hasChatPayload).toBe(true);
    expect(result.current.raw.chatRawText).toBe("");
    expect(result.current.display.chatRawText).toBe("");
    expect(result.current.editor.chatRawText).toBe("");
    expect(result.current.display.chatLookback).toEqual({
      option: null,
      custom_start_date: "",
      custom_end_date: "",
    });
    expect(result.current.raw.chatSections[0]?.entry.value).toBe("");
    expect(result.current.display.chatSections[0]?.entry.value).toBe("");
    expect(result.current.editor.chatSections[0]?.entry.value).toBe("");
  });

  it("falls back to artifact display only when the draft subtree is absent", () => {
    const context = buildContext();
    context.draft = null;
    useDraftSyncMock.mockImplementation(() => ({
      clearLocalDraft: vi.fn(async () => undefined),
      conflict: null,
      draftState: null,
      flushDraft: vi.fn(async () => undefined),
    }));

    const { result } = renderHook(() => useCaseWorkflowScreenState(context));

    expect(result.current.raw.hasChatPayload).toBe(false);
    expect(result.current.display.chatRawText).toBe("Artifact raw text");
    expect(result.current.display.chatSections[0]?.entry.value).toBe(
      `Artifact ${CHART_REVIEW_SECTIONS[0]?.label ?? "Patient Info"}`,
    );
    expect(result.current.editor.chatSections[0]?.entry.value).toBe(
      `Artifact ${CHART_REVIEW_SECTIONS[0]?.label ?? "Patient Info"}`,
    );
  });

  it("disables local drafts and displays latest final state for admin views", () => {
    const context = buildContext();
    context.workflow.can_edit = true;
    context.workflow.is_admin_view = true;
    context.latest_final = {
      final_version: 4,
      form_json: {
        chat_ehr_chart_review: {
          raw_text: "Final raw text",
          lookback: {
            option: "1_day",
            custom_start_date: "",
            custom_end_date: "",
          },
          sections: buildSections("Final"),
        },
      },
      id: "final-1",
      lock_reason: "submitted",
      plan_text: "Final plan",
      questionnaire_json: {
        near_miss: true,
      },
      submitted_at: "2030-03-16T00:00:00Z",
      submitted_by_user_id: "33333333-3333-3333-3333-333333333333",
      supersedes_final_id: null,
      task_id: "TASK-A-1",
      task_uuid: "task-uuid-1",
      task_work_artifact_id: null,
    };
    useDraftSyncMock.mockImplementation(() => ({
      clearLocalDraft: vi.fn(async () => undefined),
      conflict: null,
      draftState: {
        draftVersion: 2,
        baseFinalVersion: 0,
        planText: "Local dirty plan",
        formJson: {
          chat_ehr_chart_review: {
            raw_text: "Local dirty raw text",
            sections: buildSections("Local"),
          },
        },
        questionnaireJson: {},
      },
      flushDraft: vi.fn(async () => undefined),
    }));

    const { result } = renderHook(() => useCaseWorkflowScreenState(context));

    expect(useDraftSyncMock).toHaveBeenCalledWith(
      expect.objectContaining({
        localDraftsEnabled: false,
        syncEnabled: false,
        serverDraft: expect.objectContaining({
          baseFinalVersion: 4,
          planText: "Final plan",
        }),
      }),
    );
    expect(result.current.draft?.planText).toBe("Final plan");
    expect(result.current.display.chatRawText).toBe("Final raw text");
    expect(result.current.display.chatSections[0]?.entry.value).toBe(
      `Final ${CHART_REVIEW_SECTIONS[0]?.label ?? "Patient Info"}`,
    );
    expect(result.current.editor.planText).toBe("Final plan");
  });

  it("keeps local draft visibility but disables sync when editing is not allowed", () => {
    const context = buildContext();
    context.workflow.can_edit = false;
    context.workflow.is_admin_view = false;

    renderHook(() => useCaseWorkflowScreenState(context));

    expect(useDraftSyncMock).toHaveBeenCalledWith(
      expect.objectContaining({
        localDraftsEnabled: true,
        syncEnabled: false,
      }),
    );
  });

  it("uses latest final as the clean display draft when non-admin sync is disabled", () => {
    const context = buildContext();
    context.workflow.can_edit = false;
    context.workflow.is_admin_view = false;
    context.draft = null;
    context.latest_final = {
      final_version: 5,
      form_json: {
        chat_ehr_chart_review: {
          raw_text: "Readonly final raw text",
          sections: buildSections("Readonly final"),
        },
      },
      id: "final-readonly-1",
      lock_reason: "submitted",
      plan_text: "Readonly final plan",
      questionnaire_json: {},
      submitted_at: "2030-03-16T00:00:00Z",
      submitted_by_user_id: "33333333-3333-3333-3333-333333333333",
      supersedes_final_id: null,
      task_id: "TASK-A-1",
      task_uuid: "task-uuid-1",
      task_work_artifact_id: null,
    };

    const { result } = renderHook(() => useCaseWorkflowScreenState(context));

    expect(useDraftSyncMock).toHaveBeenCalledWith(
      expect.objectContaining({
        localDraftsEnabled: true,
        syncEnabled: false,
        serverDraft: expect.objectContaining({
          baseFinalVersion: 5,
          planText: "Readonly final plan",
        }),
      }),
    );
    expect(result.current.draft?.planText).toBe("Readonly final plan");
    expect(result.current.display.chatRawText).toBe("Readonly final raw text");
  });
});

describe("useTaskDetailScreenState", () => {
  beforeEach(() => {
    useDraftSyncMock.mockReset();
  });

  it("keeps empty raw questionnaire references stable for read-only tasks without drafts", () => {
    const context = buildContext();
    context.workflow.can_edit = false;
    context.workflow.is_admin_view = false;
    context.draft = null;
    useDraftSyncMock.mockImplementation(() => ({
      clearLocalDraft: vi.fn(async () => undefined),
      conflict: null,
      draftState: null,
      flushDraft: vi.fn(async () => undefined),
    }));

    const { result, rerender } = renderHook(() => useTaskDetailScreenState(context));
    const initialRawQuestionnaireJson = result.current.raw.questionnaireJson;
    const initialUtilityQuestionnaire = result.current.display.utilityQuestionnaire;
    const initialEfficiencyQuestionnaire = result.current.display.efficiencyQuestionnaire;

    rerender();

    expect(result.current.raw.questionnaireJson).toBe(initialRawQuestionnaireJson);
    expect(result.current.display.utilityQuestionnaire).toBe(initialUtilityQuestionnaire);
    expect(result.current.display.efficiencyQuestionnaire).toBe(initialEfficiencyQuestionnaire);
  });
});
