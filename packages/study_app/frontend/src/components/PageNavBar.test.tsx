import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { PageNavBar } from "./PageNavBar";

const { navigateMock } = vi.hoisted(() => ({
  navigateMock: vi.fn(async () => undefined),
}));
const historyMock = vi.hoisted(() => ({
  canGoBack: false,
  canGoForward: false,
  goBack: vi.fn(),
  goForward: vi.fn(),
}));

vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => navigateMock,
}));

vi.mock("../navigationHistory", () => ({
  useNavigationHistory: () => historyMock,
}));

describe("PageNavBar", () => {
  beforeEach(() => {
    navigateMock.mockClear();
    historyMock.canGoBack = false;
    historyMock.canGoForward = false;
    historyMock.goBack.mockClear();
    historyMock.goForward.mockClear();
  });

  it("navigates breadcrumb hrefs through same-origin app navigation", () => {
    render(
      <PageNavBar
        breadcrumbs={[
          { label: "Admin Dashboard", href: `${window.location.origin}/admin` },
          { label: "Cases" },
        ]}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Admin Dashboard" }));

    expect(navigateMock).toHaveBeenCalledWith({ href: "/admin" });
  });

  it("blocks external breadcrumb hrefs", () => {
    render(
      <PageNavBar
        breadcrumbs={[
          { label: "External", href: "https://example.test/admin" },
          { label: "Cases" },
        ]}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "External" }));

    expect(navigateMock).not.toHaveBeenCalled();
  });

  it("uses the nearest linked breadcrumb as a back fallback when app history cannot go back", async () => {
    render(
      <PageNavBar
        breadcrumbs={[
          { label: "Task Dashboard", href: "/" },
          { label: "Case", href: "/cases/00004100" },
          { label: "Anes-C Evaluation" },
        ]}
      />,
    );

    const backButton = screen.getByRole("button", { name: "Go back" });
    expect(backButton).toBeEnabled();

    fireEvent.click(backButton);

    expect(historyMock.goBack).not.toHaveBeenCalled();
    await waitFor(() => expect(navigateMock).toHaveBeenCalledWith({ href: "/cases/00004100" }));
  });

  it("prefers app history when it can go back", () => {
    historyMock.canGoBack = true;

    render(
      <PageNavBar
        breadcrumbs={[
          { label: "Task Dashboard", href: "/" },
          { label: "Case" },
        ]}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Go back" }));

    expect(historyMock.goBack).toHaveBeenCalledTimes(1);
    expect(navigateMock).not.toHaveBeenCalled();
  });

  it("disables Back at a navigation root and keeps Forward available", () => {
    historyMock.canGoBack = true;
    historyMock.canGoForward = true;

    render(<PageNavBar breadcrumbs={[{ label: "Cases" }]} navigationRoot />);

    expect(screen.getByRole("button", { name: "Go back" })).toBeDisabled();
    const forwardButton = screen.getByRole("button", { name: "Go forward" });
    expect(forwardButton).toBeEnabled();
    fireEvent.click(forwardButton);
    expect(historyMock.goForward).toHaveBeenCalledTimes(1);
  });

  it.each([true, false])("applies the navigation guard to breadcrumb navigation (%s)", async allowed => {
    const beforeNavigate = vi.fn().mockResolvedValue(allowed);
    render(<PageNavBar breadcrumbs={[{ label: "Cases", href: "/cases" }, { label: "Case" }]} beforeNavigate={beforeNavigate} />);

    fireEvent.click(screen.getByRole("button", { name: "Cases" }));

    await waitFor(() => expect(beforeNavigate).toHaveBeenCalledTimes(1));
    if (allowed) expect(navigateMock).toHaveBeenCalledWith({ href: "/cases" });
    else expect(navigateMock).not.toHaveBeenCalled();
  });

  it.each([true, false])("applies the navigation guard to back fallback navigation (%s)", async allowed => {
    const beforeNavigate = vi.fn().mockResolvedValue(allowed);
    render(<PageNavBar breadcrumbs={[{ label: "Cases", href: "/cases" }, { label: "Case" }]} beforeNavigate={beforeNavigate} />);

    fireEvent.click(screen.getByRole("button", { name: "Go back" }));

    await waitFor(() => expect(beforeNavigate).toHaveBeenCalledTimes(1));
    if (allowed) expect(navigateMock).toHaveBeenCalledWith({ href: "/cases" });
    else expect(navigateMock).not.toHaveBeenCalled();
  });

  it.each([true, false])("applies the navigation guard to forward history (%s)", async allowed => {
    historyMock.canGoForward = true;
    const beforeNavigate = vi.fn().mockResolvedValue(allowed);
    render(<PageNavBar breadcrumbs={[{ label: "Cases" }]} beforeNavigate={beforeNavigate} />);

    fireEvent.click(screen.getByRole("button", { name: "Go forward" }));

    await waitFor(() => expect(beforeNavigate).toHaveBeenCalledTimes(1));
    expect(historyMock.goForward).toHaveBeenCalledTimes(allowed ? 1 : 0);
  });
});
