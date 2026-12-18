import { fireEvent, render, screen } from "@testing-library/react";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PageLayout } from "./PageScaffold";

vi.mock("../PageNavBar", () => ({
  PageNavBar: (props: { breadcrumbs: Array<{ label: string }>; navigationRoot?: boolean; showNavControls?: boolean }) => (
    <div data-testid="mock-page-nav" data-navigation-root={props.navigationRoot ? "true" : "false"}>
      {props.showNavControls !== false ? <div>Nav controls</div> : null}
      <div>{props.breadcrumbs.map((crumb) => crumb.label).join(" / ")}</div>
    </div>
  ),
}));

class ResizeObserverMock {
  observe = vi.fn();
  disconnect = vi.fn();
}

const originalInnerWidth = window.innerWidth;
const originalScrollY = window.scrollY;
const originalResizeObserver = globalThis.ResizeObserver;

function setViewportWidth(width: number) {
  Object.defineProperty(window, "innerWidth", {
    configurable: true,
    value: width,
  });
}

function setScrollPosition(top: number) {
  Object.defineProperty(window, "scrollY", {
    configurable: true,
    value: top,
  });
}

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverMock);
  setViewportWidth(1280);
  setScrollPosition(0);
});

afterEach(() => {
  Object.defineProperty(window, "innerWidth", {
    configurable: true,
    value: originalInnerWidth,
  });
  Object.defineProperty(window, "scrollY", {
    configurable: true,
    value: originalScrollY,
  });
  if (originalResizeObserver) {
    vi.stubGlobal("ResizeObserver", originalResizeObserver);
    return;
  }
  vi.unstubAllGlobals();
});

describe("PageLayout", () => {
  it("renders badges above the title by default", () => {
    const { container } = render(
      <PageLayout
        title="Case Title"
        description="Anes-A Workflow · Case ID 00004100 · Task ID 00004101"
        badges={["Completed", "Server Synced"]}
      />,
    );

    const header = container.querySelector("header");
    expect(header?.querySelector(":scope > .status-chip-row")).not.toBeNull();
    expect(container.querySelector(".page-header-subtitle-badges")).toBeNull();
    expect(screen.getByText("Completed", { exact: true })).toBeVisible();
    expect(screen.getByText("Server Synced", { exact: true })).toBeVisible();
  });

  it("renders badges inline with the subtitle when requested", () => {
    const handleSyncClick = vi.fn();
    const { container } = render(
      <PageLayout
        title="Case Title"
        description="Anes-A Workflow · Case ID 00004100 · Task ID 00004101"
        badgePlacement="subtitle-inline"
        badges={[
          "Completed",
          {
            label: "Server Synced",
            onClick: handleSyncClick,
            testId: "sync-status-badge",
          },
        ]}
      />,
    );

    const header = container.querySelector("header");
    expect(header?.querySelector(":scope > .status-chip-row")).toBeNull();

    const subtitleRow = container.querySelector(".page-header-subtitle-row");
    expect(subtitleRow).not.toBeNull();
    expect(subtitleRow?.querySelector(".page-header-description")?.textContent).toBe(
      "Anes-A Workflow · Case ID 00004100 · Task ID 00004101",
    );
    expect(subtitleRow?.querySelector(".page-header-subtitle-badges")).not.toBeNull();

    fireEvent.click(screen.getByTestId("sync-status-badge"));
    expect(handleSyncClick).toHaveBeenCalledTimes(1);
  });

  it("renders badges inline with the title when requested", () => {
    const { container } = render(
      <PageLayout
        title="Create Case"
        badgePlacement="title-inline"
        badges={["Draft Saved Locally"]}
      />,
    );

    const header = container.querySelector("header");
    expect(header?.querySelector(":scope > .status-chip-row")).toBeNull();
    expect(container.querySelector(".page-header-subtitle-badges")).toBeNull();

    const titleInline = container.querySelector(".page-header-title-inline");
    expect(titleInline?.querySelector("h2")?.textContent).toBe("Create Case");
    expect(titleInline?.querySelector(".page-header-title-badges")).not.toBeNull();
    expect(screen.getByText("Draft Saved Locally", { exact: true })).toBeVisible();
  });

  it("applies lifecycle tones to header badges", () => {
    render(
      <PageLayout
        title="Case Title"
        description="Anes-A Workflow · Case ID 00004100 · Task ID 00004101"
        badgePlacement="subtitle-inline"
        badges={[{ label: "In Progress", tone: "assigned" }]}
      />,
    );

    expect(screen.getByText("In Progress", { exact: true })).toHaveClass("status-assigned");
  });

  it("opts bounded layouts into the inner scroll structure used by workflow pages", () => {
    const { container } = render(
      <PageLayout
        title="Case Title"
        boundedScroll
        footerContent={<div data-testid="bounded-footer">Footer actions</div>}
      >
        <div data-testid="bounded-content">Workflow content</div>
      </PageLayout>,
    );

    const shell = container.querySelector("section");
    expect(shell).toHaveClass("page-layout-shell");

    const body = shell?.querySelector(":scope > .page-layout-body");
    expect(body).not.toBeNull();
    expect(screen.getByTestId("bounded-content").parentElement).toBe(body);
    expect(shell?.querySelector(":scope > .page-layout-footer")).not.toBeNull();
    expect(screen.getByTestId("bounded-footer").closest(".page-layout-footer")).not.toBeNull();
  });

  it("keeps normal dashboard and new-case style layouts out of the bounded scroll policy", () => {
    const { container } = render(
      <PageLayout
        title="Task Dashboard"
        breadcrumbs={[{ label: "Task Dashboard" }]}
        headerActions={<button type="button">Clear All Fields</button>}
        wide
        drawerInset
        footerContent={<div data-testid="normal-footer">Footer actions</div>}
      >
        <div data-testid="normal-content">Dashboard content</div>
      </PageLayout>,
    );

    const layout = container.querySelector("section");
    expect(layout).not.toHaveClass("page-layout-shell");
    expect(container.querySelector(".page-layout-body")).toBeNull();
    expect(container.querySelector(".page-layout-footer")).toBeNull();
    expect(screen.getByTestId("normal-content").parentElement).toBe(layout);
    expect(screen.getByTestId("normal-footer").parentElement).toBe(layout);
  });

  it("resets bounded layout scroll when the scroll reset key changes", () => {
    const originalScrollTo = HTMLElement.prototype.scrollTo;
    const scrollToMock = vi.fn(function (
      this: HTMLElement,
      options?: ScrollToOptions | number,
      _y?: number,
    ) {
      if (typeof options === "object" && options !== null) {
        this.scrollTop = options.top ?? this.scrollTop;
        this.scrollLeft = options.left ?? this.scrollLeft;
      }
    });
    Object.defineProperty(HTMLElement.prototype, "scrollTo", {
      configurable: true,
      value: scrollToMock,
    });
    try {
      const { container, rerender } = render(
        <PageLayout title="Case Title" boundedScroll scrollResetKey="manual-chart-review">
          <div style={{ height: "2400px" }}>Tall content</div>
        </PageLayout>,
      );

      const body = container.querySelector(".page-layout-body") as HTMLDivElement | null;
      expect(body).not.toBeNull();
      if (!body) {
        return;
      }

      body.scrollTop = 240;
      rerender(
        <PageLayout title="Case Title" boundedScroll scrollResetKey="chat-ehr-chart-review">
          <div style={{ height: "2400px" }}>Tall content</div>
        </PageLayout>,
      );

      expect(body.scrollTop).toBe(0);
      expect(scrollToMock).toHaveBeenCalled();
    } finally {
      Object.defineProperty(HTMLElement.prototype, "scrollTo", {
        configurable: true,
        value: originalScrollTo,
      });
    }
  });

  it("does not opt into preserved mobile bounded scroll unless explicitly requested", () => {
    const { container } = render(
      <PageLayout title="Case Title" boundedScroll>
        <div>Tall content</div>
      </PageLayout>,
    );

    const shell = container.querySelector(".page-layout-shell");
    expect(shell?.className).not.toContain("page-layout-preserve-mobile-scroll");
  });

  it("adds the preserved mobile bounded-scroll class when requested", () => {
    const { container } = render(
      <PageLayout title="Case Title" boundedScroll preserveBoundedScrollOnMobile>
        <div>Tall content</div>
      </PageLayout>,
    );

    const shell = container.querySelector(".page-layout-shell");
    expect(shell?.className).toContain("page-layout-preserve-mobile-scroll");
  });

  it("collapses the workflow header after window scrolling past the threshold", () => {
    render(
      <PageLayout
        title="Case Title"
        description="Anes-A Workflow · Case ID 00004100 · Task ID 00004101"
        badges={["In Progress"]}
        stickyHeaderContent={<div>Workflow roadmap</div>}
        workflowCompactHeader={{
          title: "EB · 4/13 · Cardiothoracic & Vascular Surgery",
          statusContent: <div>Manual Chart Review & Plan</div>,
          badges: ["Server Synced"],
        }}
      />,
    );

    expect(screen.getByTestId("page-header-expanded")).toBeInTheDocument();
    expect(screen.queryByTestId("page-header-compact")).not.toBeInTheDocument();

    setScrollPosition(48);
    fireEvent.scroll(window);

    expect(screen.queryByTestId("page-header-expanded")).not.toBeInTheDocument();
    expect(screen.getByTestId("page-header-compact")).toBeInTheDocument();
    expect(screen.getByText("Server Synced", { exact: true })).toBeVisible();
  });

  it("keeps the full breadcrumb path in the compact header", () => {
    render(
      <PageLayout
        title="Case F0000100"
        breadcrumbs={[
          { label: "Task Dashboard", href: "/" },
          { label: "Cases", href: "/cases" },
          { label: "Case F0000100" },
        ]}
        stickyHeaderContent={<div>Case details</div>}
        workflowCompactHeader={{ title: "Case F0000100" }}
      />,
    );

    setScrollPosition(48);
    fireEvent.scroll(window);

    expect(screen.getByTestId("page-header-compact")).toHaveTextContent(
      "Task Dashboard / Cases / Case F0000100",
    );
  });

  it("forwards the navigation-root setting to both header modes", () => {
    render(
      <PageLayout
        title="Cases"
        breadcrumbs={[{ label: "Cases" }]}
        navigationRoot
        stickyHeaderContent={<div>Filters</div>}
        workflowCompactHeader={{ title: "Cases" }}
      />,
    );

    expect(screen.getByTestId("mock-page-nav")).toHaveAttribute(
      "data-navigation-root",
      "true",
    );

    setScrollPosition(48);
    fireEvent.scroll(window);

    expect(screen.getByTestId("mock-page-nav")).toHaveAttribute(
      "data-navigation-root",
      "true",
    );
  });

  it("keeps workflow header actions available after the header compacts", () => {
    render(
      <PageLayout
        title="Case Title"
        headerActions={<button type="button">Skip Case</button>}
        stickyHeaderContent={<div>Workflow roadmap</div>}
        workflowCompactHeader={{
          title: "EB · 4/13 · Cardiothoracic & Vascular Surgery",
          statusContent: <div>Manual Chart Review & Plan</div>,
        }}
      />,
    );

    setScrollPosition(48);
    fireEvent.scroll(window);

    const compactHeader = screen.getByTestId("page-header-compact");
    expect(compactHeader).toBeInTheDocument();
    expect(compactHeader).toContainElement(screen.getByRole("button", { name: "Skip Case" }));
  });

  it("re-expands the workflow header when scrolling back near the top", () => {
    render(
      <PageLayout
        title="Case Title"
        stickyHeaderContent={<div>Workflow roadmap</div>}
        workflowCompactHeader={{
          title: "EB · 4/13 · Cardiothoracic & Vascular Surgery",
          statusContent: <div>Manual Chart Review & Plan</div>,
        }}
      />,
    );

    setScrollPosition(48);
    fireEvent.scroll(window);
    expect(screen.getByTestId("page-header-compact")).toBeInTheDocument();

    setScrollPosition(8);
    fireEvent.scroll(window);

    expect(screen.getByTestId("page-header-expanded")).toBeInTheDocument();
    expect(screen.queryByTestId("page-header-compact")).not.toBeInTheDocument();
  });

  it("shows the full header from Details while mid-scroll and re-collapses on the next qualifying scroll", () => {
    render(
      <PageLayout
        title="Case Title"
        stickyHeaderContent={<div>Workflow roadmap</div>}
        workflowCompactHeader={{
          title: "EB · 4/13 · Cardiothoracic & Vascular Surgery",
          statusContent: <div>Manual Chart Review & Plan</div>,
        }}
      />,
    );

    setScrollPosition(72);
    fireEvent.scroll(window);
    fireEvent.click(screen.getByTestId("page-header-details-button"));

    expect(screen.getByTestId("page-header-expanded")).toBeInTheDocument();

    setScrollPosition(74);
    fireEvent.scroll(window);

    expect(screen.getByTestId("page-header-compact")).toBeInTheDocument();
  });

  it("supports controlled workflow header mode while preserving the existing transition rules", () => {
    const onWorkflowHeaderModeChange = vi.fn();
    const { rerender } = render(
      <PageLayout
        title="Case Title"
        stickyHeaderContent={<div>Workflow roadmap</div>}
        workflowCompactHeader={{
          title: "EB · 4/13 · Cardiothoracic & Vascular Surgery",
          statusContent: <div>Manual Chart Review & Plan</div>,
        }}
        workflowHeaderControl={{
          mode: "collapsed",
          onModeChange: onWorkflowHeaderModeChange,
        }}
      />,
    );

    expect(screen.getByTestId("page-header-compact")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("page-header-details-button"));
    expect(onWorkflowHeaderModeChange).toHaveBeenLastCalledWith("expanded-by-user");

    rerender(
      <PageLayout
        title="Case Title"
        stickyHeaderContent={<div>Workflow roadmap</div>}
        workflowCompactHeader={{
          title: "EB · 4/13 · Cardiothoracic & Vascular Surgery",
          statusContent: <div>Updated status</div>,
        }}
        workflowHeaderControl={{
          mode: "expanded-by-user",
          onModeChange: onWorkflowHeaderModeChange,
        }}
      />,
    );

    expect(screen.getByTestId("page-header-expanded")).toBeInTheDocument();

    setScrollPosition(72);
    fireEvent.scroll(window);
    expect(onWorkflowHeaderModeChange).toHaveBeenLastCalledWith("collapsed");
  });

  it("re-expands the workflow header from an upward wheel gesture at the top while forceCompact is active", () => {
    const { rerender } = render(
      <PageLayout
        title="Case Title"
        stickyHeaderContent={<div>Workflow roadmap</div>}
        workflowCompactHeader={{
          title: "EB · 4/13 · Cardiothoracic & Vascular Surgery",
          statusContent: <div>Manual Chart Review & Plan</div>,
          forceCompact: false,
        }}
      />,
    );

    rerender(
      <PageLayout
        title="Case Title"
        stickyHeaderContent={<div>Workflow roadmap</div>}
        workflowCompactHeader={{
          title: "EB · 4/13 · Cardiothoracic & Vascular Surgery",
          statusContent: <div>Manual Chart Review & Plan</div>,
          forceCompact: true,
        }}
      />,
    );

    expect(screen.getByTestId("page-header-compact")).toBeInTheDocument();

    fireEvent.wheel(window, { deltaY: -48 });

    expect(screen.getByTestId("page-header-expanded")).toBeInTheDocument();

    setScrollPosition(18);
    fireEvent.scroll(window);

    expect(screen.getByTestId("page-header-compact")).toBeInTheDocument();
  });

  it("collapses the workflow header from bounded body scrolling", () => {
    const { container } = render(
      <PageLayout
        title="Case Title"
        stickyHeaderContent={<div>Workflow roadmap</div>}
        boundedScroll
        workflowCompactHeader={{
          title: "EB · 4/13 · Cardiothoracic & Vascular Surgery",
          statusContent: <div>Manual Chart Review & Plan</div>,
        }}
      >
        <div style={{ height: "2400px" }}>Tall content</div>
      </PageLayout>,
    );

    const body = container.querySelector(".page-layout-body") as HTMLDivElement | null;
    expect(body).not.toBeNull();
    if (!body) {
      return;
    }

    body.scrollTop = 72;
    fireEvent.scroll(body);

    expect(screen.getByTestId("page-header-compact")).toBeInTheDocument();
  });

  it("re-expands the workflow header from an upward bounded-scroll wheel gesture while forceCompact is active", () => {
    const { container, rerender } = render(
      <PageLayout
        title="Case Title"
        stickyHeaderContent={<div>Workflow roadmap</div>}
        boundedScroll
        workflowCompactHeader={{
          title: "EB · 4/13 · Cardiothoracic & Vascular Surgery",
          statusContent: <div>Manual Chart Review & Plan</div>,
          forceCompact: false,
        }}
      >
        <div style={{ height: "2400px" }}>Tall content</div>
      </PageLayout>,
    );

    const body = container.querySelector(".page-layout-body") as HTMLDivElement | null;
    expect(body).not.toBeNull();
    if (!body) {
      return;
    }

    rerender(
      <PageLayout
        title="Case Title"
        stickyHeaderContent={<div>Workflow roadmap</div>}
        boundedScroll
        workflowCompactHeader={{
          title: "EB · 4/13 · Cardiothoracic & Vascular Surgery",
          statusContent: <div>Manual Chart Review & Plan</div>,
          forceCompact: true,
        }}
      >
        <div style={{ height: "2400px" }}>Tall content</div>
      </PageLayout>,
    );

    expect(screen.getByTestId("page-header-compact")).toBeInTheDocument();

    fireEvent.wheel(body, { deltaY: -48 });

    expect(screen.getByTestId("page-header-expanded")).toBeInTheDocument();

    body.scrollTop = 18;
    fireEvent.scroll(body);

    expect(screen.getByTestId("page-header-compact")).toBeInTheDocument();
  });

  it("keeps the workflow header compact while forceCompact is active after mount", () => {
    const { rerender } = render(
      <PageLayout
        title="Case Title"
        stickyHeaderContent={<div>Workflow roadmap</div>}
        workflowCompactHeader={{
          title: "EB · 4/13 · Cardiothoracic & Vascular Surgery",
          statusContent: <div>Manual Chart Review & Plan</div>,
          forceCompact: false,
        }}
      />,
    );

    expect(screen.getByTestId("page-header-expanded")).toBeInTheDocument();

    rerender(
      <PageLayout
        title="Case Title"
        stickyHeaderContent={<div>Workflow roadmap</div>}
        workflowCompactHeader={{
          title: "EB · 4/13 · Cardiothoracic & Vascular Surgery",
          statusContent: <div>Manual Chart Review & Plan</div>,
          forceCompact: true,
        }}
      />,
    );

    expect(screen.getByTestId("page-header-compact")).toBeInTheDocument();
    expect(screen.queryByTestId("page-header-expanded")).not.toBeInTheDocument();
  });

  it("re-expands the workflow header when scrolling back to the top while forceCompact is active", () => {
    const { rerender } = render(
      <PageLayout
        title="Case Title"
        stickyHeaderContent={<div>Workflow roadmap</div>}
        workflowCompactHeader={{
          title: "EB · 4/13 · Cardiothoracic & Vascular Surgery",
          statusContent: <div>Manual Chart Review & Plan</div>,
          forceCompact: false,
        }}
      />,
    );

    setScrollPosition(72);
    fireEvent.scroll(window);
    rerender(
      <PageLayout
        title="Case Title"
        stickyHeaderContent={<div>Workflow roadmap</div>}
        workflowCompactHeader={{
          title: "EB · 4/13 · Cardiothoracic & Vascular Surgery",
          statusContent: <div>Manual Chart Review & Plan</div>,
          forceCompact: true,
        }}
      />,
    );

    expect(screen.getByTestId("page-header-compact")).toBeInTheDocument();

    setScrollPosition(8);
    fireEvent.scroll(window);

    expect(screen.getByTestId("page-header-expanded")).toBeInTheDocument();
  });
});
