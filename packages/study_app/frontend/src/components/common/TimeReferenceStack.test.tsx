import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { TimeReferenceStack } from "./TimeReferenceStack";

function mockBrowserTimeZone(timeZone: string) {
  return vi
    .spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions")
    .mockReturnValue({
      calendar: "gregory",
      locale: "en-US",
      numberingSystem: "latn",
      timeZone,
    } as Intl.ResolvedDateTimeFormatOptions);
}

describe("TimeReferenceStack", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows only the study-time companion in input mode by default", () => {
    mockBrowserTimeZone("America/New_York");
    const { container } = render(
      <TimeReferenceStack
        allowDisclosure
        density="compact"
        displayTimeZone="UTC"
        mode="input_companion"
        studyTimeZone="America/Los_Angeles"
        timestamp="2030-07-15T18:30:00Z"
      />,
    );

    const companionLabels = Array.from(
      container.querySelectorAll(".time-reference-companion .panel-context-label"),
    ).map((element) => element.textContent);

    expect(companionLabels).toEqual(["Study Time"]);
    expect(screen.getByText("All references")).toBeInTheDocument();
  });

  it("keeps UTC behind disclosure in input mode", () => {
    mockBrowserTimeZone("America/New_York");
    render(
      <TimeReferenceStack
        allowDisclosure
        density="compact"
        mode="input_companion"
        studyTimeZone="America/Los_Angeles"
        timestamp="2030-07-15T18:30:00Z"
      />,
    );

    expect(screen.getByText("All references")).toBeInTheDocument();
    fireEvent.click(screen.getByText("All references"));
    expect(screen.getByText("UTC")).toBeInTheDocument();
    expect(screen.getByText("Local")).toBeInTheDocument();
  });

  it("collapses the companion when browser local already matches study time", () => {
    mockBrowserTimeZone("America/Los_Angeles");
    const { container } = render(
      <TimeReferenceStack
        allowDisclosure
        density="compact"
        mode="input_companion"
        studyTimeZone="America/Los_Angeles"
        timestamp="2030-07-15T18:30:00Z"
      />,
    );

    expect(container.querySelector(".time-reference-companion")).toBeNull();
    expect(screen.getByText("All references")).toBeInTheDocument();
  });
});
