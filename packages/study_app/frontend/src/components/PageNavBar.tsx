import { Fragment } from "react";

import { useNavigate } from "@tanstack/react-router";

import { navigateSameOriginAppHref } from "../appNavigation";
import { useNavigationHistory } from "../navigationHistory";
import { ChevronLeftIcon, ChevronRightIcon } from "./Icons";

export type BreadcrumbItem = {
  label: string;
  href?: string;
};

export function PageNavBar(props: {
  breadcrumbs: BreadcrumbItem[];
  beforeNavigate?: () => boolean | Promise<boolean>;
  navigationRoot?: boolean;
  showNavControls?: boolean;
}) {
  const navigate = useNavigate();
  const history = useNavigationHistory();
  const showNavControls = props.showNavControls ?? true;
  const fallbackBackHref = [...props.breadcrumbs]
    .reverse()
    .find((crumb) => crumb.href)?.href;
  const canGoBack =
    !props.navigationRoot &&
    (history.canGoBack || Boolean(fallbackBackHref));
  const navigateWhenReady = async (action: () => unknown | Promise<unknown>) => {
    if (props.beforeNavigate && !(await props.beforeNavigate())) {
      return;
    }
    await action();
  };
  const goBack = async () => {
    if (props.navigationRoot) {
      return;
    }
    if (props.beforeNavigate && !(await props.beforeNavigate())) {
      return;
    }
    if (history.canGoBack) {
      history.goBack();
      return;
    }
    if (fallbackBackHref) {
      void navigateSameOriginAppHref({
        href: fallbackBackHref,
        navigate,
      });
    }
  };

  return (
    <div className="page-nav-row">
      {showNavControls ? (
        <div className="page-nav-controls" aria-label="Page navigation controls">
          <button
            type="button"
            className="page-nav-button"
            disabled={!canGoBack}
            data-testid="page-nav-back"
            aria-label="Go back"
            onClick={() => void goBack()}
          >
            <ChevronLeftIcon />
          </button>
          <button
            type="button"
            className="page-nav-button"
            disabled={!history.canGoForward}
            data-testid="page-nav-forward"
            aria-label="Go forward"
            onClick={() => void navigateWhenReady(history.goForward)}
          >
            <ChevronRightIcon />
          </button>
        </div>
      ) : null}
      <nav className="page-path-bar" aria-label="Path">
        {props.breadcrumbs.map((crumb, index) => {
          const href = crumb.href;
          const isLast = index === props.breadcrumbs.length - 1;
          const isCurrent = isLast || !href;
          const segmentClassName = [
            "page-path-segment",
            isCurrent ? "current" : "interactive",
          ]
            .filter(Boolean)
            .join(" ");
          return (
            <Fragment key={`${crumb.label}-${index}`}>
              {index > 0 ? (
                <span className="page-path-separator" aria-hidden="true">
                  /
                </span>
              ) : null}
              {isCurrent ? (
                <span
                  className={segmentClassName}
                  aria-current="page"
                  data-testid={`page-path-segment-${index}`}
                >
                  {crumb.label}
                </span>
              ) : (
                <button
                  type="button"
                  className={segmentClassName}
                  data-testid={`page-path-segment-${index}`}
                  onClick={() =>
                    void navigateWhenReady(() =>
                      navigateSameOriginAppHref({
                        href,
                        navigate,
                      }),
                    )
                  }
                >
                  {crumb.label}
                </button>
              )}
            </Fragment>
          );
        })}
      </nav>
    </div>
  );
}
