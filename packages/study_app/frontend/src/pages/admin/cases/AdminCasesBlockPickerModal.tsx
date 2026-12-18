import { useMemo } from "react";

import type { AdminCasesSearch } from "../workspace";
import type { BlockSummary } from "../../../api/admin";
import { Modal } from "../../../components/common/Modal";
import { InlineHelpLabel } from "../../../components/common/PageScaffold";
import {
  helpForBlockPhase,
} from "../../../lifecycleHelp";
import {
  formatBlockRange,
  humanizeAdminBlockPhase,
} from "../../../pageUtils";

type AdminCasesBlockPickerModalProps = {
  isOpen: boolean;
  blocks: BlockSummary[];
  search: AdminCasesSearch;
  onClose: () => void;
  onNavigateAllBlocks: () => void;
  onNavigatePhase: (phase: NonNullable<AdminCasesSearch["block_phase"]>) => void;
  onSelectBlock: (blockId: string) => void;
  onViewIntakeHistory: (block: BlockSummary) => void;
  onModifyBlock: (block: BlockSummary) => void;
};

export function AdminCasesBlockPickerModal(props: AdminCasesBlockPickerModalProps) {
  const blockPickerGroups = useMemo(
    () => [
      {
        key: "phase-1",
        title: "Phase 1 - Anes-A Window",
        blocks: props.blocks.filter((block) => block.phase === "phase_1_active"),
      },
      {
        key: "phase-2-queue",
        title: "Phase 2 - Queue",
        blocks: props.blocks.filter((block) => block.phase === "phase_2_queue"),
      },
      {
        key: "phase-2-active",
        title: "Phase 2 - Active",
        blocks: props.blocks.filter((block) => block.phase === "phase_2_active"),
      },
      {
        key: "complete",
        title: "Complete",
        blocks: props.blocks.filter((block) => block.phase === "complete"),
      },
    ],
    [props.blocks],
  );

  if (!props.isOpen) {
    return null;
  }

  return (
    <Modal title="Select Block" onClose={props.onClose}>
      <div className="field-stack">
        {props.search.workspace !== "planner" ? (
          <>
            <button
              type="button"
              className={`page-card field-stack assignment-block-picker-card${
                props.search.block_scope === "all" ? " selected-summary-card" : ""
              }`}
              onClick={props.onNavigateAllBlocks}
            >
              <strong>All blocks</strong>
              <span className="panel-context-label">Whole live case set across all blocks.</span>
            </button>
            <div className="assignment-block-picker-grid">
              {(["phase_1_active", "phase_2_queue", "phase_2_active", "complete"] as const).map((phase) => (
                <button
                  key={phase}
                  type="button"
                  className={`page-card field-stack assignment-block-picker-card${
                    props.search.block_scope === "phase" && props.search.block_phase === phase
                      ? " selected-summary-card"
                      : ""
                  }`}
                  onClick={() => props.onNavigatePhase(phase)}
                >
                  <strong>{humanizeAdminBlockPhase({ phase })}</strong>
                  <span className="panel-context-label">Browse matching cases across blocks.</span>
                </button>
              ))}
            </div>
          </>
        ) : null}
        {blockPickerGroups.map((group) =>
          group.blocks.length ? (
            <div key={group.key} className="field-stack">
              <InlineHelpLabel
                label={<h3>{group.title}</h3>}
                help={helpForBlockPhase(group.blocks[0]?.phase)}
                helpLabel={`${group.title} help`}
              />
              <div className="assignment-block-picker-grid">
                {group.blocks.map((block) => (
                  <div
                    key={block.id}
                    className={`page-card field-stack assignment-block-picker-card${
                      block.id === props.search.block_id ? " selected-summary-card" : ""
                    }`}
                  >
                    <button
                      type="button"
                      className="assignment-block-picker-select"
                      aria-label={`Select ${block.display_label}`}
                      onClick={() => props.onSelectBlock(block.id)}
                    >
                      <strong>{block.display_label}</strong>
                      <span className="panel-context-label">{block.block_id}</span>
                      <span className="panel-context-label">
                        {formatBlockRange(block.start_at, block.end_at)}
                      </span>
                      <span className="panel-context-label">
                        {humanizeAdminBlockPhase({
                          phase: block.phase,
                        })}
                      </span>
                      {block.phase === "phase_1_active" ? (
                        <div className="block-cell">
                          <span
                            className={`mini-status-pill ${block.intake_enabled ? "intake-open-pill" : "intake-paused-pill"}`}
                          >
                            {block.intake_enabled ? "Intake open" : "Intake paused"}
                          </span>
                        </div>
                      ) : null}
                    </button>
                    <button
                      type="button"
                      className="ghost-button assignment-block-picker-action"
                      aria-label={`View intake history for ${block.display_label}`}
                      onClick={() => props.onViewIntakeHistory(block)}
                    >
                      View Intake History
                    </button>
                    <button
                      type="button"
                      className="ghost-button assignment-block-picker-action"
                      aria-label={`Edit ${block.display_label}`}
                      onClick={() => props.onModifyBlock(block)}
                    >
                      Edit Block
                    </button>
                  </div>
                ))}
              </div>
            </div>
          ) : null,
        )}
      </div>
    </Modal>
  );
}
