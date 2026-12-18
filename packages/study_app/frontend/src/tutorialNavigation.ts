import type { HistoryState, ParsedHistoryState } from "@tanstack/history";
import type { NonNullableUpdater } from "@tanstack/router-core";

export type TutorialRouteState = {
  tutorialReturnHref?: string;
};

export function isTutorialPath(pathname: string) {
  return pathname === "/tutorial" || pathname.startsWith("/tutorial/");
}

export function tutorialReturnHrefFromState(state: unknown): string | null {
  if (!state || typeof state !== "object") {
    return null;
  }
  const href = (state as TutorialRouteState).tutorialReturnHref;
  if (typeof href !== "string" || !href.trim()) {
    return null;
  }
  const pathname = pathnameFromHref(href);
  if (!pathname || isTutorialPath(pathname)) {
    return null;
  }
  return href;
}

export function tutorialReturnHrefForLocation(args: {
  pathname: string;
  href: string;
  state?: unknown;
}) {
  const preservedReturnHref = tutorialReturnHrefFromState(args.state);
  if (preservedReturnHref) {
    return preservedReturnHref;
  }
  if (!args.href || isTutorialPath(args.pathname)) {
    return null;
  }
  return args.href;
}

export function tutorialRouteStateUpdater(
  tutorialReturnHref: string | null,
): NonNullableUpdater<ParsedHistoryState, HistoryState> | undefined {
  if (!tutorialReturnHref) {
    return undefined;
  }
  return (previous: ParsedHistoryState) => ({
    ...previous,
    tutorialReturnHref,
  });
}

function pathnameFromHref(href: string) {
  try {
    const base =
      typeof window !== "undefined" && window.location.origin
        ? window.location.origin
        : "http://localhost";
    return new URL(href, base).pathname;
  } catch {
    return null;
  }
}
