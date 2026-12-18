import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { PlanLockConfirmationModal } from "./PlanLockConfirmationModal";

function renderModal(
  props: Partial<Parameters<typeof PlanLockConfirmationModal>[0]> = {},
) {
  return render(
    <PlanLockConfirmationModal
      message="Submitting will lock this plan."
      onCancel={vi.fn()}
      onConfirm={vi.fn()}
      {...props}
    />,
  );
}

describe("PlanLockConfirmationModal", () => {
  it("renders the default finality title, prompt, and cancel label", () => {
    renderModal();

    expect(screen.getByRole("heading", { name: "Submit Anesthetic Plan" })).toBeInTheDocument();
    expect(screen.getByText("Submitting will lock this plan.")).toBeInTheDocument();
    expect(screen.getByText("Are you certain that you are ready to proceed?")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "No" })).toBeEnabled();
  });

  it("keeps the default confirm label when no label props are provided", () => {
    renderModal({ pending: true });

    expect(screen.getByRole("button", { name: "Yes" })).toBeDisabled();
  });

  it("uses the pending confirm label while confirmation is pending", () => {
    renderModal({
      confirmLabel: "Submit plan",
      pending: true,
      pendingConfirmLabel: "Submitting...",
    });

    expect(screen.getByRole("button", { name: "Submitting..." })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Submit plan" })).not.toBeInTheDocument();
  });

  it("can hide the final confirmation prompt when the caller provides no prompt", () => {
    renderModal({
      confirmationPrompt: null,
      message: "Submitting will permanently lock this plan.",
    });

    expect(screen.getByText("Submitting will permanently lock this plan.")).toBeInTheDocument();
    expect(screen.queryByText("Are you certain that you are ready to proceed?")).not.toBeInTheDocument();
  });

  it("renders a custom confirmation prompt when provided", () => {
    renderModal({ confirmationPrompt: "Submit this finalized plan?" });

    expect(screen.getByText("Submit this finalized plan?")).toBeInTheDocument();
    expect(screen.queryByText("Are you certain that you are ready to proceed?")).not.toBeInTheDocument();
  });

  it("supports custom finality title and cancel labels", () => {
    renderModal({
      cancelLabel: "Keep editing",
      title: "Finalize Plan",
    });

    expect(screen.getByRole("heading", { name: "Finalize Plan" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Keep editing" })).toBeEnabled();
  });
});
