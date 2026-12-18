import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { AdminWorkspaceTaskListResponse } from "../../../api/admin";
import { LivePane } from "./LivePane";

function buildLiveResponse(): AdminWorkspaceTaskListResponse {
  return {
    items: [
      {
        case_id: "CASE201",
        case_uuid: "case-uuid-201",
        case_display_name: "CASE201 · Queue Example",
        role: "B",
        case_status: "case_phase_2_active",
        participant_count: 0,
        assignment_attention_state: "clear",
        has_protocol_deviation: false,
        subset_selected: true,
        active_assignment_concern_status: null,
        in_admin_queue: true,
        queue_reason: "started_task_override_required",
        queue_entered_at: "2026-04-18T15:30:00Z",
        block_id: "block-live",
        block_label: "Block Live",
        assignment_block_id: "block-live",
        assignment_block_label: "Block Live",
        accrual_block_id: null,
        accrual_block_label: null,
        index_accrued_at: null,
        is_carry_forward: false,
        current: {
          task_id: "TASK-201",
          task_uuid: "task-uuid-201",
          workstream_id: "WS-201",
          workflow_step_id: "STEP-201",
          assignee_user_id: null,
          current_assignment_decision_id: null,
          current_work_artifact_id: null,
          assignee_display_name: null,
          status: "task_needs_reassignment",
          task_step: "task_started",
          due_at: null,
          opened_at: null,
          started_at: null,
          submitted_at: null,
          locked_at: null,
          candidate_count: 0,
          informational_only: false,
          unassignable: false,
        },
      },
    ],
    summary: {
      open_count: 1,
      locked_count: 0,
      needs_reassignment_count: 1,
      overdue_count: 0,
    },
    total: 1,
    page: 1,
    page_size: 50,
    aggregates: {
      matrix_cells: [],
      rater_summaries: [],
      task_summaries: [],
    },
    filter_options: {
      blocks: [],
      raters: [],
      statuses: [{ value: "task_needs_reassignment", label: "Needs Assignment" }],
      roles: [{ value: "B", label: "Anes-B" }],
      assignment_attention_states: [],
      task_stages: [],
    },
  } as never;
}

describe("LivePane", () => {
  it("uses current-evaluator wording for live evaluator filters", () => {
    const live = buildLiveResponse();
    live.filter_options.raters = [{ value: "user-1", label: "Jordan Patel" }];

    render(
      <LivePane
        filteredLiveRows={live.items as never}
        highlightedRowKey={null}
        live={live}
        liveCurrentPage={1}
        livePageCount={1}
        liveStepOptions={[]}
        navigateToWorkspace={vi.fn()}
        onLoadBulkReleasePreview={vi.fn()}
        onRecomputeSelectedQueue={vi.fn()}
        recomputeQueuedBlockPending={false}
        rowRefs={{ current: {} }}
        search={{}}
        selectedBlockLabel="All blocks"
        selectedBlockStatusLabel="Mixed"
        selectedTaskIdList={[]}
        selectedRowIds={new Set()}
        selectedQueuedBlockCount={0}
        selectedQueuedTaskCount={0}
        setBlockPickerOpen={vi.fn()}
        setSelectedRowIds={vi.fn()}
        toggleFocusedTask={vi.fn()}
        view="task"
        visibleLiveRows={live.items as never}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Current evaluator" }));

    expect(
      screen.getByRole("combobox", {
        name: "Filter finalized current evaluators",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText("All current evaluators")).toBeInTheDocument();
    expect(screen.queryByText("All evaluators")).not.toBeInTheDocument();
  });

  it("keeps Anes-A row selection in the read-only task role domain", () => {
    const toggleFocusedTask = vi.fn();
    const live = buildLiveResponse();
    live.items[0] = {
      ...live.items[0],
      role: "A",
    };
    live.filter_options.roles = [{ value: "A", label: "Anes-A" }];

    render(
      <LivePane
        filteredLiveRows={live.items as never}
        highlightedRowKey={null}
        live={live}
        liveCurrentPage={1}
        livePageCount={1}
        liveStepOptions={[]}
        navigateToWorkspace={vi.fn()}
        onLoadBulkReleasePreview={vi.fn()}
        onRecomputeSelectedQueue={vi.fn()}
        recomputeQueuedBlockPending={false}
        rowRefs={{ current: {} }}
        search={{ role: "A" }}
        selectedBlockLabel="All blocks"
        selectedBlockStatusLabel="Mixed"
        selectedTaskIdList={[]}
        selectedRowIds={new Set()}
        selectedQueuedBlockCount={0}
        selectedQueuedTaskCount={0}
        setBlockPickerOpen={vi.fn()}
        setSelectedRowIds={vi.fn()}
        toggleFocusedTask={toggleFocusedTask}
        view="task"
        visibleLiveRows={live.items as never}
      />,
    );

    fireEvent.click(screen.getByText("CASE201"));

    expect(toggleFocusedTask).toHaveBeenCalledWith({
      caseId: "CASE201",
      role: "A",
      taskId: "TASK-201",
    });
    expect(screen.queryByText(/No assignment block filter is applied/)).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "All-block Live Tasks" })).toBeInTheDocument();
    expect(screen.getByText("1 task(s) · Block Live")).toBeInTheDocument();
  });

  it("renders queue metadata for queued rows", () => {
    render(
      <LivePane
        filteredLiveRows={buildLiveResponse().items as never}
        highlightedRowKey={null}
        live={buildLiveResponse()}
        liveCurrentPage={1}
        livePageCount={1}
        liveStepOptions={[]}
        navigateToWorkspace={vi.fn()}
        onLoadBulkReleasePreview={vi.fn()}
        onRecomputeSelectedQueue={vi.fn()}
        recomputeQueuedBlockPending={false}
        rowRefs={{ current: {} }}
        search={{ admin_queue: "yes" }}
        selectedBlockLabel="Block Live"
        selectedBlockStatusLabel="Phase 2 Active"
        selectedTaskIdList={[]}
        selectedRowIds={new Set()}
        selectedQueuedBlockCount={0}
        selectedQueuedTaskCount={0}
        setBlockPickerOpen={vi.fn()}
        setSelectedRowIds={vi.fn()}
        toggleFocusedTask={vi.fn()}
        view="task"
        visibleLiveRows={buildLiveResponse().items as never}
      />,
    );

    expect(screen.getByText("In Queue")).toBeInTheDocument();
    expect(screen.getByText("Started-task override required")).toBeInTheDocument();
    expect(screen.getByText(/Queued /)).toBeInTheDocument();
  });

  it("lets the admin queue filter switch between yes, no, and unset", () => {
    const navigateToWorkspace = vi.fn();
    render(
      <LivePane
        filteredLiveRows={buildLiveResponse().items as never}
        highlightedRowKey={null}
        live={buildLiveResponse()}
        liveCurrentPage={1}
        livePageCount={1}
        liveStepOptions={[]}
        navigateToWorkspace={navigateToWorkspace}
        onLoadBulkReleasePreview={vi.fn()}
        onRecomputeSelectedQueue={vi.fn()}
        recomputeQueuedBlockPending={false}
        rowRefs={{ current: {} }}
        search={{ admin_queue: "yes" }}
        selectedBlockLabel="Block Live"
        selectedBlockStatusLabel="Phase 2 Active"
        selectedTaskIdList={[]}
        selectedRowIds={new Set()}
        selectedQueuedBlockCount={0}
        selectedQueuedTaskCount={0}
        setBlockPickerOpen={vi.fn()}
        setSelectedRowIds={vi.fn()}
        toggleFocusedTask={vi.fn()}
        view="task"
        visibleLiveRows={buildLiveResponse().items as never}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Admin queue" }));
    const select = screen.getByRole("combobox", {
      name: "Filter live tasks by admin queue state",
    });

    fireEvent.change(select, {
      target: { value: "no" },
    });
    fireEvent.change(select, {
      target: { value: "" },
    });
    fireEvent.change(select, {
      target: { value: "yes" },
    });

    expect(navigateToWorkspace).toHaveBeenCalledTimes(3);

    const firstUpdate = navigateToWorkspace.mock.calls[0]?.[0];
    expect(
      typeof firstUpdate === "function"
        ? firstUpdate({ admin_queue: "yes", page: 3 })
        : null,
    ).toEqual({
      admin_queue: "no",
      page: 1,
    });

    const secondUpdate = navigateToWorkspace.mock.calls[1]?.[0];
    expect(
      typeof secondUpdate === "function"
        ? secondUpdate({ admin_queue: "no", page: 3 })
        : null,
    ).toEqual({
      admin_queue: undefined,
      page: 1,
    });

    const thirdUpdate = navigateToWorkspace.mock.calls[2]?.[0];
    expect(
      typeof thirdUpdate === "function"
        ? thirdUpdate({ admin_queue: undefined, page: 3 })
        : null,
    ).toEqual({
      admin_queue: "yes",
      page: 1,
    });
  });

  it("offers selected queued tasks for block recompute", () => {
    const onRecomputeSelectedQueue = vi.fn();
    render(
      <LivePane
        filteredLiveRows={buildLiveResponse().items as never}
        highlightedRowKey={null}
        live={buildLiveResponse()}
        liveCurrentPage={1}
        livePageCount={1}
        liveStepOptions={[]}
        navigateToWorkspace={vi.fn()}
        onLoadBulkReleasePreview={vi.fn()}
        onRecomputeSelectedQueue={onRecomputeSelectedQueue}
        recomputeQueuedBlockPending={false}
        rowRefs={{ current: {} }}
        search={{ admin_queue: "yes" }}
        selectedBlockLabel="Block Live"
        selectedBlockStatusLabel="Phase 2 Active"
        selectedTaskIdList={["TASK-201"]}
        selectedRowIds={new Set(["task-uuid-201"])}
        selectedQueuedBlockCount={1}
        selectedQueuedTaskCount={1}
        setBlockPickerOpen={vi.fn()}
        setSelectedRowIds={vi.fn()}
        toggleFocusedTask={vi.fn()}
        view="task"
        visibleLiveRows={buildLiveResponse().items as never}
      />,
    );

    expect(screen.getByText("1 selected row(s) are in the admin queue.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Recompute selected block" }));

    expect(onRecomputeSelectedQueue).toHaveBeenCalledTimes(1);
  });

  it("stores live row selection by task UUID while bulk release receives command task IDs", () => {
    const setSelectedRowIds = vi.fn();
    const onLoadBulkReleasePreview = vi.fn();
    render(
      <LivePane
        filteredLiveRows={buildLiveResponse().items as never}
        highlightedRowKey={null}
        live={buildLiveResponse()}
        liveCurrentPage={1}
        livePageCount={1}
        liveStepOptions={[]}
        navigateToWorkspace={vi.fn()}
        onLoadBulkReleasePreview={onLoadBulkReleasePreview}
        onRecomputeSelectedQueue={vi.fn()}
        recomputeQueuedBlockPending={false}
        rowRefs={{ current: {} }}
        search={{}}
        selectedBlockLabel="All blocks"
        selectedBlockStatusLabel="Mixed"
        selectedBulkReleaseTargets={[
          {
            assignee_user_id: "user-201",
            assignment_decision_id: "assignment-201",
            authority_key: "authority-201",
            task_id: "TASK-201",
            task_uuid: "task-uuid-201",
            task_work_artifact_id: "artifact-201",
            role: "B",
          },
        ]}
        selectedTaskIdList={["TASK-201"]}
        selectedRowIds={new Set(["task-uuid-201"])}
        selectedQueuedBlockCount={0}
        selectedQueuedTaskCount={0}
        setBlockPickerOpen={vi.fn()}
        setSelectedRowIds={setSelectedRowIds}
        toggleFocusedTask={vi.fn()}
        view="task"
        visibleLiveRows={buildLiveResponse().items as never}
      />,
    );

    fireEvent.click(screen.getByRole("checkbox"));
    const selectionUpdater = setSelectedRowIds.mock.calls[0]?.[0];
    expect(typeof selectionUpdater).toBe("function");
    expect(selectionUpdater(new Set())).toEqual(new Set(["task-uuid-201"]));
    expect(selectionUpdater(new Set(["TASK-201"]))).toEqual(
      new Set(["TASK-201", "task-uuid-201"]),
    );

    fireEvent.click(screen.getByRole("button", { name: "Bulk release" }));
    expect(onLoadBulkReleasePreview).toHaveBeenCalledWith([
      {
        assignee_user_id: "user-201",
        assignment_decision_id: "assignment-201",
        authority_key: "authority-201",
        task_id: "TASK-201",
        task_uuid: "task-uuid-201",
        task_work_artifact_id: "artifact-201",
        role: "B",
      },
    ]);
  });

  it("blocks bulk release when selected rows include Anes-A", () => {
    const onLoadBulkReleasePreview = vi.fn();
    render(
      <LivePane
        filteredLiveRows={buildLiveResponse().items as never}
        highlightedRowKey={null}
        live={buildLiveResponse()}
        liveCurrentPage={1}
        livePageCount={1}
        liveStepOptions={[]}
        navigateToWorkspace={vi.fn()}
        onLoadBulkReleasePreview={onLoadBulkReleasePreview}
        onRecomputeSelectedQueue={vi.fn()}
        recomputeQueuedBlockPending={false}
        rowRefs={{ current: {} }}
        search={{}}
        selectedBlockLabel="All blocks"
        selectedBlockStatusLabel="Mixed"
        selectedTaskIdList={["TASK-201"]}
        selectedRowIds={new Set(["task-uuid-201"])}
        selectedQueuedBlockCount={0}
        selectedQueuedTaskCount={0}
        selectedTasksIncludeNonMutableRole
        setBlockPickerOpen={vi.fn()}
        setSelectedRowIds={vi.fn()}
        toggleFocusedTask={vi.fn()}
        view="task"
        visibleLiveRows={buildLiveResponse().items as never}
      />,
    );

    expect(
      screen.getByText("Bulk release is only available for Anes-B, Anes-C, and Anes-D tasks."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Bulk release" })).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Bulk release" }));
    expect(onLoadBulkReleasePreview).not.toHaveBeenCalled();
  });

  it("blocks bulk release when selected rows include non-releasable statuses", () => {
    const onLoadBulkReleasePreview = vi.fn();
    render(
      <LivePane
        filteredLiveRows={buildLiveResponse().items as never}
        highlightedRowKey={null}
        live={buildLiveResponse()}
        liveCurrentPage={1}
        livePageCount={1}
        liveStepOptions={[]}
        navigateToWorkspace={vi.fn()}
        onLoadBulkReleasePreview={onLoadBulkReleasePreview}
        onRecomputeSelectedQueue={vi.fn()}
        recomputeQueuedBlockPending={false}
        rowRefs={{ current: {} }}
        search={{}}
        selectedBlockLabel="All blocks"
        selectedBlockStatusLabel="Mixed"
        selectedTaskIdList={["TASK-201"]}
        selectedRowIds={new Set(["task-uuid-201"])}
        selectedQueuedBlockCount={0}
        selectedQueuedTaskCount={0}
        selectedTasksIncludeDisabledReleaseAction
        setBlockPickerOpen={vi.fn()}
        setSelectedRowIds={vi.fn()}
        toggleFocusedTask={vi.fn()}
        view="task"
        visibleLiveRows={buildLiveResponse().items as never}
      />,
    );

    expect(
      screen.getByText(
        "Bulk release is only available when every selected task can be released.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Bulk release" })).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Bulk release" }));
    expect(onLoadBulkReleasePreview).not.toHaveBeenCalled();
  });

  it("blocks bulk release visibly when selected rows are missing lifecycle authority", () => {
    const onLoadBulkReleasePreview = vi.fn();
    render(
      <LivePane
        filteredLiveRows={buildLiveResponse().items as never}
        highlightedRowKey={null}
        live={buildLiveResponse()}
        liveCurrentPage={1}
        livePageCount={1}
        liveStepOptions={[]}
        navigateToWorkspace={vi.fn()}
        onLoadBulkReleasePreview={onLoadBulkReleasePreview}
        onRecomputeSelectedQueue={vi.fn()}
        recomputeQueuedBlockPending={false}
        rowRefs={{ current: {} }}
        search={{}}
        selectedBlockLabel="All blocks"
        selectedBlockStatusLabel="Mixed"
        selectedTaskIdList={[]}
        selectedRowIds={new Set(["task-uuid-201"])}
        selectedQueuedBlockCount={0}
        selectedQueuedTaskCount={0}
        selectedTasksIncludeMissingLifecycleAuthority
        setBlockPickerOpen={vi.fn()}
        setSelectedRowIds={vi.fn()}
        toggleFocusedTask={vi.fn()}
        view="task"
        visibleLiveRows={buildLiveResponse().items as never}
      />,
    );

    expect(
      screen.getByText(
        "Some selected rows are missing lifecycle release authority. Refresh live tasks before using bulk release.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Bulk release" })).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Bulk release" }));
    expect(onLoadBulkReleasePreview).not.toHaveBeenCalled();
  });

  it("shows stale-live warning and disables bulk release while live authority is stale", () => {
    const onLoadBulkReleasePreview = vi.fn();
    render(
      <LivePane
        filteredLiveRows={buildLiveResponse().items as never}
        highlightedRowKey={null}
        live={buildLiveResponse()}
        liveCurrentPage={1}
        livePageCount={1}
        liveStaleErrorMessage="Live task authority is stale."
        liveStepOptions={[]}
        navigateToWorkspace={vi.fn()}
        onLoadBulkReleasePreview={onLoadBulkReleasePreview}
        onRecomputeSelectedQueue={vi.fn()}
        recomputeQueuedBlockPending={false}
        rowRefs={{ current: {} }}
        search={{}}
        selectedBlockLabel="All blocks"
        selectedBlockStatusLabel="Mixed"
        selectedBulkReleaseTargets={[
          {
            assignee_user_id: "user-201",
            assignment_decision_id: "assignment-201",
            authority_key: "authority-201",
            task_id: "TASK-201",
            task_uuid: "task-uuid-201",
            task_work_artifact_id: "artifact-201",
            role: "B",
          },
        ]}
        selectedTaskIdList={["TASK-201"]}
        selectedRowIds={new Set(["task-uuid-201"])}
        selectedQueuedBlockCount={0}
        selectedQueuedTaskCount={0}
        setBlockPickerOpen={vi.fn()}
        setSelectedRowIds={vi.fn()}
        toggleFocusedTask={vi.fn()}
        view="task"
        visibleLiveRows={buildLiveResponse().items as never}
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent("Live task authority is stale.");
    expect(screen.getByText("Refresh live tasks before using bulk release.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Bulk release" })).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Bulk release" }));
    expect(onLoadBulkReleasePreview).not.toHaveBeenCalled();
  });

  it("blocks bulk release when selection contains rows hidden by the current view", () => {
    const onLoadBulkReleasePreview = vi.fn();
    render(
      <LivePane
        filteredLiveRows={buildLiveResponse().items as never}
        highlightedRowKey={null}
        live={buildLiveResponse()}
        liveCurrentPage={1}
        livePageCount={1}
        liveStepOptions={[]}
        navigateToWorkspace={vi.fn()}
        onLoadBulkReleasePreview={onLoadBulkReleasePreview}
        onRecomputeSelectedQueue={vi.fn()}
        recomputeQueuedBlockPending={false}
        rowRefs={{ current: {} }}
        search={{}}
        selectedBlockLabel="All blocks"
        selectedBlockStatusLabel="Mixed"
        selectedTaskIdList={["TASK-201"]}
        selectedRowIds={new Set(["task-uuid-201", "hidden-task-uuid"])}
        selectedQueuedBlockCount={0}
        selectedQueuedTaskCount={0}
        selectedTasksIncludeHiddenRows
        setBlockPickerOpen={vi.fn()}
        setSelectedRowIds={vi.fn()}
        toggleFocusedTask={vi.fn()}
        view="task"
        visibleLiveRows={buildLiveResponse().items as never}
      />,
    );

    expect(
      screen.getByText(
        "Some selected rows are no longer visible. Clear the selection and select the current rows before using bulk release.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Bulk release" })).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Bulk release" }));
    expect(onLoadBulkReleasePreview).not.toHaveBeenCalled();
  });

  it("refreshes live filter menu options when the live payload changes", () => {
    const firstLive = buildLiveResponse();
    const nextLive = {
      ...firstLive,
      filter_options: {
        ...firstLive.filter_options,
        roles: [
          ...firstLive.filter_options.roles,
          { value: "C", label: "Anes-C" },
        ],
      },
    };
    const { rerender } = render(
      <LivePane
        filteredLiveRows={firstLive.items as never}
        highlightedRowKey={null}
        live={firstLive}
        liveCurrentPage={1}
        livePageCount={1}
        liveStepOptions={[]}
        navigateToWorkspace={vi.fn()}
        onLoadBulkReleasePreview={vi.fn()}
        onRecomputeSelectedQueue={vi.fn()}
        recomputeQueuedBlockPending={false}
        rowRefs={{ current: {} }}
        search={{}}
        selectedBlockLabel="Block Live"
        selectedBlockStatusLabel="Phase 2 Active"
        selectedTaskIdList={[]}
        selectedRowIds={new Set()}
        selectedQueuedBlockCount={0}
        selectedQueuedTaskCount={0}
        setBlockPickerOpen={vi.fn()}
        setSelectedRowIds={vi.fn()}
        toggleFocusedTask={vi.fn()}
        view="task"
        visibleLiveRows={firstLive.items as never}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Task" }));
    expect(screen.getByRole("option", { name: "Anes-B" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "Anes-C" })).not.toBeInTheDocument();

    rerender(
      <LivePane
        filteredLiveRows={nextLive.items as never}
        highlightedRowKey={null}
        live={nextLive as AdminWorkspaceTaskListResponse}
        liveCurrentPage={1}
        livePageCount={1}
        liveStepOptions={[]}
        navigateToWorkspace={vi.fn()}
        onLoadBulkReleasePreview={vi.fn()}
        onRecomputeSelectedQueue={vi.fn()}
        recomputeQueuedBlockPending={false}
        rowRefs={{ current: {} }}
        search={{}}
        selectedBlockLabel="Block Live"
        selectedBlockStatusLabel="Phase 2 Active"
        selectedTaskIdList={[]}
        selectedRowIds={new Set()}
        selectedQueuedBlockCount={0}
        selectedQueuedTaskCount={0}
        setBlockPickerOpen={vi.fn()}
        setSelectedRowIds={vi.fn()}
        toggleFocusedTask={vi.fn()}
        view="task"
        visibleLiveRows={nextLive.items as never}
      />,
    );

    expect(screen.getByRole("option", { name: "Anes-C" })).toBeInTheDocument();
  });
});
