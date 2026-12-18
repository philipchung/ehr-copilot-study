import { useRef } from "react";

import { Modal } from "../../../../components/common/Modal";
import type { ValidationFeedback } from "../../../../components/common/PageScaffold";
import { useToast } from "../../../../components/common/ToastProvider";
import { copyTextToClipboard } from "../../../../copyTextToClipboard";
import { AnestheticPlanDrawer } from "../AnestheticPlanDrawer";
import {
  INITIAL_ANESTHETIC_PLAN_DRAWER_HELP,
  UPDATED_ANESTHETIC_PLAN_DRAWER_HELP,
  UPDATED_ANESTHETIC_PLAN_REFERENCE_HELP,
} from "../anestheticPlanDrawerCopy";

type AnesAPlanDrawerMode =
  | "initial_plan"
  | "updated_plan"
  | "updated_plan_reference";

type AnesAPlanDrawerProps = {
  actionDisabled?: boolean;
  actionHelp?: string;
  actionPending?: boolean;
  actionVisible?: boolean;
  dataFocusFallbackOrder?: number;
  dataFocusFieldId?: string;
  editable?: boolean;
  expanded: boolean;
  heightRatio: number;
  invalid?: boolean;
  mode: AnesAPlanDrawerMode;
  onAction?: () => void | Promise<void>;
  onChange?: (next: string) => void;
  onEngage?: () => void;
  onHeightRatioChange: (nextRatio: number) => void;
  onToggle: () => void;
  onToggleHeightPreset: () => void;
  shortcutMaximized: boolean;
  validation?: ValidationFeedback;
  value: string;
};

const ANES_A_PLAN_DRAWER_COPY: Record<
  AnesAPlanDrawerMode,
  {
    actionHelp?: string;
    actionLabel?: string;
    actionPendingLabel?: string;
    actionTestId?: string;
    dataFocusFallbackOrder?: number;
    dataFocusFieldId?: string;
    help: string;
    textareaTestId?: string;
    title: string;
    tutorialAnchorId: string;
  }
> = {
  initial_plan: {
    actionHelp:
      "Submission will finalize the Manual Chart Review and Anesthetic Plan. These will no longer be editable before ChatEHR Chart Review.",
    actionLabel: "Submit Manual Chart Review & Plan",
    actionPendingLabel: "Submitting Manual Chart Review & Plan...",
    actionTestId: "manual-chart-review-complete",
    dataFocusFallbackOrder: 1000,
    dataFocusFieldId: "manual_chart_review.plan",
    help: INITIAL_ANESTHETIC_PLAN_DRAWER_HELP,
    textareaTestId: "initial-plan-textarea",
    title: "Anesthetic Plan",
    tutorialAnchorId: "anes-a-initial-plan-drawer",
  },
  updated_plan: {
    actionHelp:
      "Submission will finalize the ChatEHR Chart Review and Updated Anesthetic Plan steps. These steps will no longer be editable.",
    actionLabel: "Submit Updated Anesthetic Plan",
    actionPendingLabel: "Submitting Updated Anesthetic Plan...",
    actionTestId: "updated-plan-complete",
    dataFocusFallbackOrder: 0,
    dataFocusFieldId: "updated_plan.plan",
    help: UPDATED_ANESTHETIC_PLAN_DRAWER_HELP,
    textareaTestId: "updated-plan-textarea",
    title: "Updated Anesthetic Plan",
    tutorialAnchorId: "anes-a-updated-plan-drawer",
  },
  updated_plan_reference: {
    help: UPDATED_ANESTHETIC_PLAN_REFERENCE_HELP,
    title: "Updated Anesthetic Plan",
    tutorialAnchorId: "anes-a-updated-plan-drawer",
  },
};

export function AnesAPlanDrawerPresentation(props: AnesAPlanDrawerProps) {
  const copy = ANES_A_PLAN_DRAWER_COPY[props.mode];
  const actionVisible = props.actionVisible ?? Boolean(props.onAction);

  return (
    <AnestheticPlanDrawer
      title={copy.title}
      help={copy.help}
      tutorialAnchorId={copy.tutorialAnchorId}
      value={props.value}
      expanded={props.expanded}
      editable={props.editable}
      invalid={props.invalid}
      onToggle={props.onToggle}
      onEngage={props.onEngage}
      onChange={props.onChange}
      actionLabel={actionVisible ? copy.actionLabel : undefined}
      actionHelp={props.actionHelp ?? copy.actionHelp}
      actionTestId={copy.actionTestId}
      textareaTestId={copy.textareaTestId}
      actionDisabled={props.actionDisabled}
      actionPending={props.actionPending}
      actionPendingLabel={copy.actionPendingLabel}
      onAction={props.onAction}
      dataFocusFieldId={props.dataFocusFieldId ?? copy.dataFocusFieldId}
      dataFocusFallbackOrder={
        props.dataFocusFallbackOrder ?? copy.dataFocusFallbackOrder
      }
      validation={props.validation}
      heightRatio={props.heightRatio}
      shortcutMaximized={props.shortcutMaximized}
      onHeightRatioChange={props.onHeightRatioChange}
      onToggleHeightPreset={props.onToggleHeightPreset}
    />
  );
}

export function ChatEhrRawDataModal(props: {
  canEdit: boolean;
  onApplyChatEhrParse?: () => void;
  onClose: () => void;
  onEngage?: () => void | Promise<void>;
  onRawTextChange?: (value: string) => void;
  rawText: string;
}) {
  return (
    <Modal
      title="ChatEHR Raw Data"
      onClose={props.onClose}
      wide
      actionLabel={props.canEdit ? "Auto-parse ChatEHR" : undefined}
      onAction={props.canEdit ? props.onApplyChatEhrParse : undefined}
      initialFocusSelector={
        props.canEdit
          ? '[data-modal-initial-focus="chat-ehr-raw-text"]'
          : undefined
      }
    >
      <textarea
        className="modal-textarea"
        data-modal-initial-focus={props.canEdit ? "chat-ehr-raw-text" : undefined}
        data-testid="chat-ehr-raw-text"
        rows={20}
        readOnly={!props.canEdit}
        value={props.rawText}
        onFocus={() => {
          if (props.canEdit) {
            void props.onEngage?.();
          }
        }}
        onChange={(event) => {
          if (!props.canEdit) {
            return;
          }
          props.onRawTextChange?.(event.target.value);
        }}
      />
    </Modal>
  );
}

export function StudyPromptModal(props: {
  copyAvailable?: boolean;
  copyText?: string;
  copyUnavailableMessage?: string;
  errorMessage?: string;
  onClose: () => void;
  successMessage?: string;
  text: string;
}) {
  const toast = useToast();
  const promptTextareaRef = useRef<HTMLTextAreaElement>(null);
  const copyText = props.copyText ?? props.text;
  const copyAvailable = props.copyAvailable ?? true;

  return (
    <Modal
      title="Study Prompt"
      onClose={props.onClose}
      wide
      actionLabel="Copy to Clipboard"
      onAction={() => {
        if (!copyAvailable) {
          toast.error(
            props.copyUnavailableMessage ??
              "Unable to copy the study prompt. Text is selected for manual copy.",
          );
          return;
        }
        void copyTextToClipboard(copyText).then((copied) => {
          promptTextareaRef.current?.focus();
          promptTextareaRef.current?.select();
          if (copied) {
            toast.success(
              props.successMessage ??
                "Study prompt copied. Text is selected for manual copy if needed.",
            );
            return;
          }
          toast.error(
            props.errorMessage ??
              "Unable to copy the study prompt. Text is selected for manual copy.",
          );
        });
      }}
    >
      <textarea
        ref={promptTextareaRef}
        className="modal-textarea"
        rows={20}
        readOnly
        value={props.text}
      />
    </Modal>
  );
}
