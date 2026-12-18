import type { ComponentProps } from "react";

import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { RaterDashboardResponse } from "../../../api/workflows";
import { localBrowserStorage } from "../../../browserStorage";
import { DashboardBlocksPanel } from "./DashboardBlocksPanel";

vi.mock("../../../components/HelpTip", () => ({
  HelpTip: () => null,
}));

function counts(completed: number, pending: number, overdue = 0) {
  return { completed, pending, overdue };
}

function buildProps(): ComponentProps<typeof DashboardBlocksPanel> {
  const blocks: RaterDashboardResponse["blocks"] = [
    {
      id: "block-1",
      block_id: "BLOCK-1",
      display_label: "Block 1",
      start_at: "2030-03-03T08:00:00Z",
      end_at: "2030-03-09T07:59:59Z",
      intake_enabled: true,
      is_current_block: true,
      phase: "phase_1_active",
      pending_correction_count: 0,
      counts: {
        A: counts(2, 1),
        B: counts(1, 1),
        C: counts(1, 0),
        D: counts(0, 1),
        total: counts(4, 3),
      },
    },
    {
      id: "block-2",
      block_id: "BLOCK-2",
      display_label: "Block 2",
      start_at: "2030-03-10T08:00:00Z",
      end_at: "2030-03-16T07:59:59Z",
      intake_enabled: false,
      is_current_block: false,
      phase: "phase_2_active",
      pending_correction_count: 0,
      counts: {
        A: counts(3, 0),
        B: counts(2, 0),
        C: counts(1, 1),
        D: counts(1, 0, 1),
        total: counts(7, 1, 1),
      },
    },
  ];

  return {
    blocks,
    overallTotals: {
      A: counts(5, 1),
      B: counts(3, 1),
      C: counts(2, 1),
      D: counts(1, 1, 1),
      total: counts(11, 4, 1),
    },
    selectedBlockId: "block-2",
    onSelectBlock: vi.fn(),
    headerAction: <button type="button">Create new Anes-A case</button>,
  };
}

describe("DashboardBlocksPanel", () => {
  afterEach(() => {
    localBrowserStorage.clear();
  });

  it("renders compact cards with only the selected block expanded", () => {
    render(<DashboardBlocksPanel {...buildProps()} />);

    expect(screen.getByTestId("dashboard-block-card-block-1")).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByTestId("dashboard-block-card-block-1")).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByTestId("dashboard-block-card-block-2")).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByTestId("dashboard-block-card-block-2")).toHaveAttribute("aria-expanded", "true");
    expect(screen.queryByTestId("dashboard-block-card-details-block-1")).not.toBeInTheDocument();
    expect(screen.getByTestId("dashboard-block-card-details-block-2")).toBeInTheDocument();
    expect(screen.getByTestId("dashboard-block-overall-total-card")).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByTestId("dashboard-block-overall-total-details")).not.toBeInTheDocument();
    expect(screen.getAllByText("Current block").length).toBeGreaterThan(0);
    expect(screen.queryByText("Intake open")).not.toBeInTheDocument();
    expect(screen.queryByText("Intake paused")).not.toBeInTheDocument();
  });

  it("calls onSelectBlock when a compact card is clicked", () => {
    const props = buildProps();
    render(<DashboardBlocksPanel {...props} />);

    fireEvent.click(screen.getByTestId("dashboard-block-card-block-1"));

    expect(props.onSelectBlock).toHaveBeenCalledWith("block-1");
  });

  it("keeps overall totals visible when no blocks are available", () => {
    const props = buildProps();
    render(<DashboardBlocksPanel {...props} blocks={[]} selectedBlockId={null} />);

    expect(screen.getByText("No blocks available.")).toBeInTheDocument();
    expect(screen.getByTestId("dashboard-block-overall-total-row")).toBeInTheDocument();
    expect(screen.getByTestId("dashboard-block-overall-total-card")).toBeInTheDocument();
  });

  it("renders the desktop overall total in a table footer so it can stay pinned while rows scroll", () => {
    render(<DashboardBlocksPanel {...buildProps()} />);

    const totalRow = screen.getByTestId("dashboard-block-overall-total-row");
    expect(totalRow.closest("tfoot")).not.toBeNull();
    expect(screen.getByTestId("dashboard-blocks-table")).toContainElement(totalRow);
  });

  it("expands the overall total card on demand", () => {
    render(<DashboardBlocksPanel {...buildProps()} />);

    fireEvent.click(screen.getByTestId("dashboard-block-overall-total-card"));

    expect(screen.getByTestId("dashboard-block-overall-total-card")).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByTestId("dashboard-block-overall-total-details")).toBeInTheDocument();
  });

  it("shows completion ratios without visible percentages while preserving percent detail in titles", () => {
    render(<DashboardBlocksPanel {...buildProps()} />);

    const blockOneRow = screen.getByTestId("dashboard-block-row-block-1");
    expect(within(blockOneRow).getByText("2 / 3")).toBeInTheDocument();
    expect(within(blockOneRow).getByTitle(/Completion: 67%/)).toBeInTheDocument();
    expect(screen.queryByText(/\(67%\)|Completion: 67%/)).not.toBeInTheDocument();

    const selectedCardDetails = screen.getByTestId("dashboard-block-card-details-block-2");
    expect(within(selectedCardDetails).getByText("7 / 8")).toBeInTheDocument();
    expect(within(selectedCardDetails).getByTitle(/Completion: 88%/)).toBeInTheDocument();
    expect(screen.queryByText(/\(88%\)|Completion: 88%/)).not.toBeInTheDocument();
  });

  it("shows compact pending indicators for block rows and cards, excluding Overall Total", () => {
    const props = buildProps();
    render(<DashboardBlocksPanel {...props} />);

    expect(
      within(screen.getByTestId("dashboard-block-row-block-1")).getByLabelText(
        "3 pending tasks in this block",
      ),
    ).toHaveTextContent("3");
    expect(
      within(screen.getByTestId("dashboard-block-card-block-1")).getByLabelText(
        "3 pending tasks in this block",
      ),
    ).toHaveTextContent("3");
    expect(
      within(screen.getByTestId("dashboard-block-row-block-2")).getByLabelText(
        "1 pending task in this block",
      ),
    ).toHaveTextContent("1");
    expect(
      within(screen.getByTestId("dashboard-block-card-block-2")).getByLabelText(
        "1 pending task in this block",
      ),
    ).toHaveTextContent("1");
    expect(
      within(screen.getByTestId("dashboard-block-overall-total-row")).queryByLabelText(
        /pending .* in this block/,
      ),
    ).not.toBeInTheDocument();
    expect(
      within(screen.getByTestId("dashboard-block-overall-total-card")).queryByLabelText(
        /pending .* in this block/,
      ),
    ).not.toBeInTheDocument();
  });

  it("shows overdue indicators for block rows and cards but not Overall Total", () => {
    render(<DashboardBlocksPanel {...buildProps()} />);

    expect(within(screen.getByTestId("dashboard-block-row-block-2")).getAllByText("overdue")).toHaveLength(2);
    expect(within(screen.getByTestId("dashboard-block-card-details-block-2")).getAllByText("overdue")).toHaveLength(2);
    expect(
      within(screen.getByTestId("dashboard-block-overall-total-row")).queryByText("overdue"),
    ).not.toBeInTheDocument();

    fireEvent.click(screen.getByTestId("dashboard-block-overall-total-card"));

    expect(
      within(screen.getByTestId("dashboard-block-overall-total-details")).queryByText("overdue"),
    ).not.toBeInTheDocument();
  });

  it("omits block pending indicators when a block has no pending tasks", () => {
    const props = buildProps();
    props.blocks[0] = {
      ...props.blocks[0],
      counts: {
        ...props.blocks[0].counts,
        total: counts(4, 0),
      },
    };

    render(<DashboardBlocksPanel {...props} selectedBlockId="block-1" />);

    expect(
      within(screen.getByTestId("dashboard-block-row-block-1")).queryByLabelText(
        /pending .* in this block/,
      ),
    ).not.toBeInTheDocument();
    expect(
      within(screen.getByTestId("dashboard-block-card-block-1")).queryByLabelText(
        /pending .* in this block/,
      ),
    ).not.toBeInTheDocument();
  });

  it("lets the desktop table grow when a boundary resize expands a column", () => {
    render(<DashboardBlocksPanel {...buildProps()} />);

    const table = screen.getByRole("table") as HTMLTableElement;
    table.getBoundingClientRect = () =>
      ({
        width: 1000,
        height: 160,
        top: 0,
        left: 0,
        bottom: 160,
        right: 1000,
        x: 0,
        y: 0,
        toJSON() {
          return {};
        },
      }) as DOMRect;

    fireEvent.keyDown(screen.getByLabelText("Resize Block column"), { key: "ArrowRight" });

    expect(table.style.width).toBe("102.4%");
  });
});
