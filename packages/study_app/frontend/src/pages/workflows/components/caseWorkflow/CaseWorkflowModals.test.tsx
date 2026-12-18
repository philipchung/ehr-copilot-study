import { fireEvent, render, screen } from "@testing-library/react";
import type { ComponentProps, ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { CaseWorkflowModals } from "./CaseWorkflowModals";
import type { CaseParticipantsController } from "./useCaseParticipants";

vi.mock("../../../../components/common/Modal", () => ({
  Modal: (props: {
    actionLabel?: string;
    children?: ReactNode;
    initialFocusSelector?: string;
    onAction?: () => void;
    onClose?: () => void;
    title: string;
  }) => (
    <div
      aria-label={props.title}
      data-initial-focus-selector={props.initialFocusSelector ?? ""}
      role="dialog"
    >
      {props.actionLabel && props.onAction ? (
        <button type="button" onClick={props.onAction}>
          {props.actionLabel}
        </button>
      ) : null}
      {props.children}
    </div>
  ),
}));

vi.mock("../../../../components/common/ToastProvider", () => ({
  useToast: () => ({
    error: vi.fn(),
    info: vi.fn(),
    success: vi.fn(),
  }),
}));

function buildParticipants(): CaseParticipantsController {
  return {
    activeParticipantsSorted: [],
    addParticipantMutation: {
      isError: false,
      isPending: false,
      mutateAsync: vi.fn(async () => undefined),
    },
    availableRaters: [],
    caseOwnerUserId: null,
    participantRemovalReason: "",
    participantRemovalTarget: null,
    participantsQuery: {
      isError: false,
      isLoading: false,
    },
    ratersQuery: {
      isLoading: false,
    },
    removeParticipantMutation: {
      isError: false,
      isPending: false,
      mutateAsync: vi.fn(async () => undefined),
    },
    selectedParticipantUserId: "",
    setParticipantRemovalReason: vi.fn(),
    setParticipantRemovalTarget: vi.fn(),
    setSelectedParticipantUserId: vi.fn(),
  } as unknown as CaseParticipantsController;
}

function buildProps(
  overrides: Partial<ComponentProps<typeof CaseWorkflowModals>> = {},
): ComponentProps<typeof CaseWorkflowModals> {
  return {
    caseOptionsOpen: false,
    canEditActiveStep: true,
    chatRawModalMode: "edit",
    chatRawText: "Editable raw ChatEHR text",
    closeCaseOptions: vi.fn(),
    engage: vi.fn(async () => undefined),
    isAdminView: false,
    modalRawText: "Read-only raw ChatEHR text",
    onApplyChatEhrParse: vi.fn(),
    onChatRawModalClose: vi.fn(),
    onChatRawTextChange: vi.fn(),
    onParticipantRemovalCancel: vi.fn(),
    onPromptModalClose: vi.fn(),
    participantHelpText: "Participant help",
    participants: buildParticipants(),
    promptModalOpen: false,
    studyPromptText: "Study prompt",
    ...overrides,
  };
}

describe("CaseWorkflowModals", () => {
  it("keeps raw ChatEHR editable only when the edit modal has live edit authority", () => {
    const engage = vi.fn(async () => undefined);
    const onApplyChatEhrParse = vi.fn();
    const onChatRawTextChange = vi.fn();

    render(
      <CaseWorkflowModals
        {...buildProps({
          engage,
          onApplyChatEhrParse,
          onChatRawTextChange,
        })}
      />,
    );

    const dialog = screen.getByRole("dialog", { name: "ChatEHR Raw Data" });
    expect(dialog).toHaveAttribute(
      "data-initial-focus-selector",
      '[data-modal-initial-focus="chat-ehr-raw-text"]',
    );
    const rawTextarea = screen.getByTestId("chat-ehr-raw-text") as HTMLTextAreaElement;
    expect(rawTextarea.readOnly).toBe(false);

    fireEvent.focus(rawTextarea);
    fireEvent.change(rawTextarea, { target: { value: "Updated raw text" } });
    fireEvent.click(screen.getByRole("button", { name: "Auto-parse ChatEHR" }));

    expect(engage).toHaveBeenCalledTimes(1);
    expect(onChatRawTextChange).toHaveBeenCalledWith("Updated raw text");
    expect(onApplyChatEhrParse).toHaveBeenCalledTimes(1);
  });

  it("makes an open raw ChatEHR edit modal read-only after edit authority is lost", () => {
    const engage = vi.fn(async () => undefined);
    const onApplyChatEhrParse = vi.fn();
    const onChatRawTextChange = vi.fn();

    render(
      <CaseWorkflowModals
        {...buildProps({
          canEditActiveStep: false,
          engage,
          onApplyChatEhrParse,
          onChatRawTextChange,
        })}
      />,
    );

    const dialog = screen.getByRole("dialog", { name: "ChatEHR Raw Data" });
    expect(dialog).toHaveAttribute("data-initial-focus-selector", "");
    expect(screen.queryByRole("button", { name: "Auto-parse ChatEHR" })).not.toBeInTheDocument();
    const rawTextarea = screen.getByTestId("chat-ehr-raw-text") as HTMLTextAreaElement;
    expect(rawTextarea).toHaveValue("Editable raw ChatEHR text");
    expect(rawTextarea.readOnly).toBe(true);

    fireEvent.focus(rawTextarea);
    fireEvent.change(rawTextarea, { target: { value: "Ignored raw text" } });

    expect(engage).not.toHaveBeenCalled();
    expect(onChatRawTextChange).not.toHaveBeenCalled();
    expect(onApplyChatEhrParse).not.toHaveBeenCalled();
  });
});
