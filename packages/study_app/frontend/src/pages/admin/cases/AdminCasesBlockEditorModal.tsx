import type { UseMutationResult } from "@tanstack/react-query";

import type { BlockSummary } from "../../../api/admin";
import type { SaveBlockPayload } from "../../../api/requestTypes";
import { TimeReferenceStack } from "../../../components/common/TimeReferenceStack";
import { Modal } from "../../../components/common/Modal";
import { FieldLabel } from "../../../components/common/PageScaffold";
import {
  isBlockFormValid,
  toIsoString,
  type BlockFormState,
} from "./blockForms";
import { parseBrowserLocalDateTimeInputValue } from "../../../pageUtils";

type AdminCasesBlockEditorModalProps = {
  isOpen: boolean;
  values: BlockFormState | null;
  targetLabel: string | null;
  saveMutation: UseMutationResult<BlockSummary, Error, SaveBlockPayload>;
  studyTimezone: string;
  onClose: () => void;
  onValuesChange: (updater: (current: BlockFormState | null) => BlockFormState | null) => void;
  onSaveSuccess: (saved: BlockSummary) => void;
};

export function AdminCasesBlockEditorModal(props: AdminCasesBlockEditorModalProps) {
  if (!props.isOpen || !props.values) {
    return null;
  }
  const values = props.values;
  const startTimestamp = parseBrowserLocalDateTimeInputValue(values.start_at);
  const endTimestamp = parseBrowserLocalDateTimeInputValue(values.end_at);

  return (
    <Modal
      title={`Edit Block · ${props.targetLabel ?? values.display_label}`}
      onClose={props.onClose}
      panelClassName="modal-panel-medium"
    >
      <div className="field-stack">
        <label className="field-stack">
          <FieldLabel label="Block ID" />
          <input
            value={values.block_id}
            onChange={(event) =>
              props.onValuesChange((current) =>
                current ? { ...current, block_id: event.target.value } : current,
              )
            }
          />
        </label>
        <label className="field-stack">
          <FieldLabel label="Display label" />
          <input
            value={values.display_label}
            onChange={(event) =>
              props.onValuesChange((current) =>
                current ? { ...current, display_label: event.target.value } : current,
              )
            }
          />
        </label>
        <label className="field-stack">
          <FieldLabel label="Start" />
          <input
            type="datetime-local"
            value={values.start_at}
            onChange={(event) =>
              props.onValuesChange((current) =>
                current ? { ...current, start_at: event.target.value } : current,
              )
            }
          />
        </label>
        <TimeReferenceStack
          allowDisclosure
          density="compact"
          mode="input_companion"
          studyTimeZone={props.studyTimezone}
          timestamp={startTimestamp}
        />
        <label className="field-stack">
          <FieldLabel label="End" />
          <input
            type="datetime-local"
            value={values.end_at}
            onChange={(event) =>
              props.onValuesChange((current) =>
                current ? { ...current, end_at: event.target.value } : current,
              )
            }
          />
        </label>
        <TimeReferenceStack
          allowDisclosure
          density="compact"
          mode="input_companion"
          studyTimeZone={props.studyTimezone}
          timestamp={endTimestamp}
        />
        <label className="field-stack">
          <FieldLabel label="Close grace minutes" />
          <input
            type="number"
            min={0}
            value={values.close_grace_minutes}
            onChange={(event) =>
              props.onValuesChange((current) =>
                current ? { ...current, close_grace_minutes: event.target.value } : current,
              )
            }
          />
        </label>
        <div className="field-stack">
          <FieldLabel label="Anes-A intake status" />
          <div className="panel-context-label">
            {values.intake_enabled ? "Intake open" : "Intake paused"}
          </div>
          <div className="panel-context-label">
            Intake open/pause is controlled through the explicit admin intake action so the audit trail includes a required reason.
          </div>
        </div>
        {props.saveMutation.isError ? (
          <div className="field-error">{props.saveMutation.error.message}</div>
        ) : null}
        <button
          type="button"
          className="primary-button"
          disabled={!isBlockFormValid(values) || props.saveMutation.isPending}
          onClick={async () => {
            const saved = await props.saveMutation.mutateAsync({
              block_id: values.block_id.trim(),
              display_label: values.display_label.trim(),
              start_at: toIsoString(values.start_at),
              end_at: toIsoString(values.end_at),
              close_grace_minutes: Number(values.close_grace_minutes || 0),
            });
            props.onSaveSuccess(saved);
          }}
        >
          Save changes
        </button>
      </div>
    </Modal>
  );
}
