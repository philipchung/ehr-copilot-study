import type { UseMutationResult } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { BlockSummary } from "../../../api/admin";
import type { SaveBlockPayload } from "../../../api/requestTypes";
import { AdminCasesBlockEditorModal } from "./AdminCasesBlockEditorModal";
import { toIsoString } from "./blockForms";

vi.mock("../../../components/common/Modal", () => ({
  Modal: (props: { children?: ReactNode; title: string }) => (
    <section>
      <h1>{props.title}</h1>
      {props.children}
    </section>
  ),
}));

function createSaveMutation(): UseMutationResult<
  BlockSummary,
  Error,
  SaveBlockPayload
> {
  return {
    error: null,
    isError: false,
    isPending: false,
    mutateAsync: vi.fn(),
  } as unknown as UseMutationResult<BlockSummary, Error, SaveBlockPayload>;
}

describe("AdminCasesBlockEditorModal", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows study-time companions with hidden audit references for block timing fields", () => {
    vi.spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions").mockReturnValue({
      calendar: "gregory",
      locale: "en-US",
      numberingSystem: "latn",
      timeZone: "America/New_York",
    } as Intl.ResolvedDateTimeFormatOptions);

    render(
      <AdminCasesBlockEditorModal
        isOpen
        studyTimezone="America/Los_Angeles"
        targetLabel="Block 1"
        values={{
          block_id: "block-1",
          display_label: "Block 1",
          start_at: "2030-06-15T08:45",
          end_at: "2030-06-15T17:15",
          intake_enabled: false,
          close_grace_minutes: "30",
        }}
        saveMutation={createSaveMutation()}
        onClose={vi.fn()}
        onValuesChange={vi.fn()}
        onSaveSuccess={vi.fn()}
      />,
    );

    expect(screen.getAllByText("Study Time")).toHaveLength(2);
    expect(screen.getAllByText("All references")).toHaveLength(2);
    expect(screen.getAllByDisplayValue("2030-06-15T08:45")).toHaveLength(1);
    expect(screen.getAllByDisplayValue("2030-06-15T17:15")).toHaveLength(1);
    expect(screen.getByText("Anes-A intake status")).toBeInTheDocument();
    expect(screen.getByText("Intake paused")).toBeInTheDocument();
  });

  it("does not submit read-only intake status when saving block metadata", async () => {
    const saveMutation = createSaveMutation();
    saveMutation.mutateAsync = vi.fn().mockResolvedValue({
      id: "block-1",
      block_id: "block-1",
      display_label: "Block 1",
      start_at: "2030-06-15T15:45:00Z",
      end_at: "2030-06-16T00:15:00Z",
      intake_enabled: false,
      close_grace_minutes: 30,
      phase: "phase_1_active",
    } satisfies Partial<BlockSummary>);

    render(
      <AdminCasesBlockEditorModal
        isOpen
        studyTimezone="America/Los_Angeles"
        targetLabel="Block 1"
        values={{
          block_id: "block-1",
          display_label: "Block 1",
          start_at: "2030-06-15T08:45",
          end_at: "2030-06-15T17:15",
          intake_enabled: false,
          close_grace_minutes: "30",
        }}
        saveMutation={saveMutation}
        onClose={vi.fn()}
        onValuesChange={vi.fn()}
        onSaveSuccess={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() => {
      expect(saveMutation.mutateAsync).toHaveBeenCalledWith({
        block_id: "block-1",
        display_label: "Block 1",
        start_at: toIsoString("2030-06-15T08:45"),
        end_at: toIsoString("2030-06-15T17:15"),
        close_grace_minutes: 30,
      });
    });
  });
});
