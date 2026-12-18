import { Link, useLocation } from "@tanstack/react-router";
import { useMemo } from "react";

import { SideDrawer } from "../common/SideDrawer";
import {
  type HelpSurfaceId,
  type TutorialSectionId,
  type TutorialStepId,
  firstTutorialStepId,
  helpSurface,
  tutorialStepsForHelpSurface,
} from "../../tutorialGuidance";
import {
  tutorialReturnHrefForLocation,
  tutorialRouteStateUpdater,
} from "../../tutorialNavigation";

export function HelpDrawer(props: {
  open: boolean;
  onToggle: () => void;
  surfaceId: HelpSurfaceId;
  tutorialSectionId: TutorialSectionId;
  tutorialStepId?: TutorialStepId;
  title?: string;
}) {
  const surface = helpSurface(props.surfaceId);
  const steps = tutorialStepsForHelpSurface(
    props.surfaceId,
    props.tutorialSectionId,
  );
  const location = useLocation({
    select: (current) => ({
      pathname: current.pathname,
      href: current.href,
      state: current.state,
    }),
  });
  const tutorialReturnHref = tutorialReturnHrefForLocation(location);
  const tutorialEntryState = useMemo(
    () => tutorialRouteStateUpdater(tutorialReturnHref),
    [tutorialReturnHref],
  );

  return (
    <SideDrawer
      title={props.title ?? surface.title}
      handleLabel="Help"
      open={props.open}
      registerHandleAsStudyAppTabStop
      trapFocusWhenOpen
      onToggle={props.onToggle}
    >
      <div className="field-stack help-drawer-body">
        {steps.map((step) => (
          <section key={step.id} className="field-stack help-drawer-step">
            {steps.length > 1 ? <h4>{step.title}</h4> : null}
            {step.helpLead ? (
              <p className="panel-context-label help-drawer-step-lead">
                {step.helpLead}
              </p>
            ) : null}
            <ol className="field-hint workflow-instruction-list">
              {step.instructions.map((instruction) => (
                <li key={`${step.id}-${instruction}`}>{instruction}</li>
              ))}
            </ol>
          </section>
        ))}
        <Link
          to="/tutorial/$sectionId"
          params={{ sectionId: props.tutorialSectionId }}
          search={{
            step:
              props.tutorialStepId ??
              firstTutorialStepId(props.tutorialSectionId),
          }}
          state={tutorialEntryState}
          className="nav-link compact-action-link help-drawer-tutorial-link"
        >
          Open matching Tutorial section
        </Link>
      </div>
    </SideDrawer>
  );
}
