import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ChatEhrLookbackField } from "./ChatEhrLookbackField";
import { WorkflowDataFocusProvider } from "./shared/workflowDataFocus";
import type { ChatEhrLookback } from "./workflowTypes";

function renderLookbackField(overrides?: {
  disabled?: boolean;
  withDataFocus?: boolean;
  value?: Partial<ChatEhrLookback>;
}) {
  const onChange = vi.fn();
  const onEngage = vi.fn();
  const value: ChatEhrLookback = {
    option: null,
    custom_start_date: "",
    custom_end_date: "",
    ...overrides?.value,
  };

  const node = (
    <ChatEhrLookbackField
      value={value}
      onChange={onChange}
      onEngage={onEngage}
      disabled={overrides?.disabled}
      dataFocusFieldPrefix={overrides?.withDataFocus ? "chat_ehr_chart_review.lookback" : undefined}
      dataFocusFallbackOrderBase={-200}
    />
  );
  render(
    overrides?.withDataFocus ? (
      <WorkflowDataFocusProvider
        scope={{ surface: "case-workflow", entityId: "case-test", view: "chat_ehr_chart_review" }}
      >
        {node}
      </WorkflowDataFocusProvider>
    ) : node,
  );

  return { onChange, onEngage, value };
}

describe("ChatEhrLookbackField", () => {
  it("selects the focused lookback checkbox when pressing Enter", () => {
    const { onChange, onEngage, value } = renderLookbackField();
    const sixMonths = screen.getByTestId("chat-ehr-lookback-6_months");

    sixMonths.focus();
    fireEvent.keyDown(sixMonths, { key: "Enter" });

    expect(onEngage).toHaveBeenCalledTimes(1);
    expect(onChange).toHaveBeenCalledWith({
      ...value,
      option: "6_months",
    });
  });

  it("clears the focused selected lookback checkbox when pressing Enter", () => {
    const { onChange, value } = renderLookbackField({
      value: { option: "1_year" },
    });
    const oneYear = screen.getByTestId("chat-ehr-lookback-1_year");

    oneYear.focus();
    fireEvent.keyDown(oneYear, { key: "Enter" });

    expect(onChange).toHaveBeenCalledWith({
      ...value,
      option: null,
    });
  });

  it("does not select a disabled lookback checkbox when pressing Enter", () => {
    const { onChange, onEngage } = renderLookbackField({ disabled: true });
    const sixMonths = screen.getByTestId("chat-ehr-lookback-6_months");

    fireEvent.keyDown(sixMonths, { key: "Enter" });

    expect(onEngage).not.toHaveBeenCalled();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("moves between lookback checkboxes with arrow keys when workflow data focus is available", () => {
    renderLookbackField({ withDataFocus: true });
    const oneYear = screen.getByTestId("chat-ehr-lookback-1_year");
    const sixMonths = screen.getByTestId("chat-ehr-lookback-6_months");

    oneYear.focus();
    fireEvent.keyDown(oneYear, { key: "ArrowRight" });

    expect(sixMonths).toHaveFocus();
  });
});
