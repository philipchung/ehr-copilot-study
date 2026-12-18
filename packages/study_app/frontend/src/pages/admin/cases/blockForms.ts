import type { BlockSummary } from "../../../api/admin";
import {
  formatBrowserLocalDateTimeInputValue,
  parseBrowserLocalDateTimeInputValue,
} from "../../../pageUtils";

export type BlockFormState = {
  block_id: string;
  display_label: string;
  start_at: string;
  end_at: string;
  intake_enabled: boolean;
  close_grace_minutes: string;
};

export function toLocalInputValue(value: string) {
  return formatBrowserLocalDateTimeInputValue(value);
}

export function toIsoString(value: string) {
  return parseBrowserLocalDateTimeInputValue(value) ?? "";
}

export function blockToForm(block: BlockSummary): BlockFormState {
  return {
    block_id: block.block_id,
    display_label: block.display_label,
    start_at: toLocalInputValue(block.start_at),
    end_at: toLocalInputValue(block.end_at),
    intake_enabled: block.intake_enabled,
    close_grace_minutes: String(block.close_grace_minutes),
  };
}

export function isBlockFormValid(value: BlockFormState) {
  return Boolean(
    value.block_id.trim() &&
      value.display_label.trim() &&
      value.start_at &&
      value.end_at &&
      Number.isFinite(Number(value.close_grace_minutes)),
  );
}
