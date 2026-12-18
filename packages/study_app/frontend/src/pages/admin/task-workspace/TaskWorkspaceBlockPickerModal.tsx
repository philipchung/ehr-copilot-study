import type { BlockSummary } from "../../../api/admin";
import { Modal } from "../../../components/common/Modal";
import { InlineHelpLabel } from "../../../components/common/PageScaffold";
import { formatBlockRange, humanizeAdminBlockPhase } from "../../../pageUtils";
import { countedTerm } from "../../../studyTerminology";
import { helpForBlockPhase } from "../../../lifecycleHelp";
import type { AdminCasesWorkspaceState } from "../useAdminCasesWorkspace";
import { blockModeForPhase } from "./derivedData";
import type { BlockPickerGroup } from "./useAdminTaskWorkspaceViewModel";

export function TaskWorkspaceBlockPickerModal(props: {
  blockPickerGroups: BlockPickerGroup[];
  onViewIntakeHistory: (block: BlockSummary) => void;
  searchBlockId: string | undefined;
  setBlockPickerOpen: (value: boolean) => void;
  workspace: AdminCasesWorkspaceState;
}) {
  return (
    <Modal title="Select Block" onClose={() => props.setBlockPickerOpen(false)}>
      <div className="field-stack">
        {props.blockPickerGroups.map((group) =>
          group.blocks.length ? (
            <div key={group.key} className="field-stack">
              <div className="field-stack">
                <h3>
                  <InlineHelpLabel
                    label={group.title}
                    help={helpForBlockPhase(group.blocks[0]?.phase)}
                    helpLabel={`${group.title} help`}
                  />
                </h3>
                <p className="panel-context-label">{group.description}</p>
              </div>
              <div className="assignment-block-picker-grid">
                {group.blocks.map((block) => {
                  const nextMode = blockModeForPhase(block.phase);
                  const blockPhaseLabel = humanizeAdminBlockPhase({
                    phase: block.phase,
                  });
                  const focusBadge =
                    block.id === props.workspace.currentPhase1BlockId
                      ? "Current Phase 1"
                      : block.id === props.workspace.assignmentPreviewBlockId
                        ? "Current Phase 2 Queue"
                        : block.phase === "phase_2_active"
                          ? "Phase 2 Active"
                          : null;
                  return (
                    <div
                      key={block.id}
                      className={`page-card field-stack${
                        block.id === props.searchBlockId ? " selected-summary-card" : ""
                      }`}
                    >
                      <button
                        type="button"
                        className="assignment-block-picker-card assignment-block-picker-select"
                        aria-label={`Select ${block.display_label}`}
                        onClick={() => {
                          void props.workspace.selectBlock(block.id);
                          props.setBlockPickerOpen(false);
                        }}
                      >
                        <div className="assignment-block-picker-heading">
                          <strong>{block.display_label}</strong>
                          {focusBadge ? (
                            <span className="assignment-preview-status-badge status-assigned">
                              {focusBadge}
                            </span>
                          ) : null}
                        </div>
                        <span className="panel-context-label assignment-block-picker-range">
                          {formatBlockRange(block.start_at, block.end_at)}
                        </span>
                        <span className="panel-context-label assignment-block-picker-phase">
                          {blockPhaseLabel}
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
                        {nextMode === "preview" ? (
                          <span className="panel-context-label assignment-block-picker-summary">
                            {block.preview_finalized_case_count} finalized Anes-A cases ·{" "}
                            {countedTerm(block.preview_unassignable_count, "unassignable row")}
                          </span>
                        ) : (
                          <span className="panel-context-label assignment-block-picker-summary">
                            {countedTerm(
                              block.preview_warning_count,
                              "planner warning",
                              "planner warnings",
                            )}{" "}
                            · evaluator tasks already live
                          </span>
                        )}
                      </button>
                      <button
                        type="button"
                        className="ghost-button assignment-block-picker-action"
                        aria-label={`View intake history for ${block.display_label}`}
                        onClick={() => props.onViewIntakeHistory(block)}
                      >
                        View Intake History
                      </button>
                    </div>
                  );
                })}
              </div>
            </div>
          ) : null,
        )}
      </div>
    </Modal>
  );
}
