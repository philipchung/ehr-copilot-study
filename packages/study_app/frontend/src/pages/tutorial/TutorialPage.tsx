import { useEffect, useMemo, useRef } from "react";

import { useLocation, useNavigate, useParams, useSearch } from "@tanstack/react-router";

import { LoadingState } from "../../components/common/PageScaffold";
import { SessionVerificationErrorState } from "../../components/common/SessionVerificationErrorState";
import { useProtectedPage } from "../../hooks/useProtectedPage";
import {
  type TutorialSectionId,
  type TutorialStepId,
  firstTutorialStepId,
  isTutorialSectionId,
  nextTutorialLocation,
  previousTutorialLocation,
  sanitizeTutorialSearch,
  tutorialStep,
} from "../../tutorialGuidance";
import {
  tutorialReturnHrefForLocation,
  tutorialReturnHrefFromState,
  tutorialRouteStateUpdater,
} from "../../tutorialNavigation";
import { TutorialAnnotation } from "./TutorialAnnotation";
import { TutorialPreview } from "./TutorialPreview";
import { TutorialTopRail } from "./TutorialTopRail";
import { useTutorialPreviewReset } from "./useTutorialPreviewReset";

export function TutorialPage() {
  const auth = useProtectedPage();
  const navigate = useNavigate();
  const { sectionId: rawSectionId } = useParams({ from: "/tutorial/$sectionId" });
  const search = useSearch({ from: "/tutorial/$sectionId" });
  const location = useLocation({
    select: (current) => ({
      pathname: current.pathname,
      href: current.href,
      state: current.state,
    }),
  });
  const previewRef = useRef<HTMLDivElement | null>(null);
  const tutorialReturnHref = tutorialReturnHrefFromState(location.state);
  const tutorialStateReturnHref =
    tutorialReturnHref ?? tutorialReturnHrefForLocation(location);
  const tutorialRouteState = useMemo(
    () => tutorialRouteStateUpdater(tutorialStateReturnHref),
    [tutorialStateReturnHref],
  );

  useEffect(() => {
    if (rawSectionId && !isTutorialSectionId(rawSectionId)) {
      void navigate({
        to: "/tutorial/$sectionId",
        params: { sectionId: "dashboard" },
        search: { step: firstTutorialStepId("dashboard") },
        replace: true,
      });
    }
  }, [navigate, rawSectionId]);

  const sectionId = isTutorialSectionId(rawSectionId) ? rawSectionId : "dashboard";
  const currentStep = tutorialStep(sectionId, search.step);
  const previous = previousTutorialLocation(sectionId, currentStep.id);
  const next = nextTutorialLocation(sectionId, currentStep.id);
  const previewKey = `${sectionId}:${currentStep.id}`;

  useTutorialPreviewReset({
    isAuthenticated: auth.isAuthenticated,
    isLoading: auth.isLoading,
    previewKey,
    previewRef,
  });

  if (auth.isLoading) {
    return <LoadingState label="tutorial" />;
  }
  if (auth.isError) {
    return <SessionVerificationErrorState onRetry={auth.refetch} />;
  }
  if (!auth.isAuthenticated) {
    return null;
  }

  const navigateToStep = (nextSectionId: TutorialSectionId, nextStepId: TutorialStepId) => {
    void navigate({
      to: "/tutorial/$sectionId",
      params: { sectionId: nextSectionId },
      search: sanitizeTutorialSearch({ step: nextStepId }),
      ...(tutorialRouteState ? { state: tutorialRouteState } : {}),
    });
  };

  return (
    <div className="tutorial-route-shell">
      <TutorialTopRail
        currentStep={currentStep}
        next={next}
        previous={previous}
        sectionId={sectionId}
        onExit={() => void (tutorialReturnHref ? navigate({ href: tutorialReturnHref }) : navigate({ to: "/" }))}
        onNavigate={navigateToStep}
      />
      <TutorialAnnotation previewRef={previewRef} resetKey={previewKey} step={currentStep} />
      <div ref={previewRef} className="tutorial-preview-surface" data-testid="tutorial-preview-surface">
        <div key={previewKey} className="tutorial-preview-page">
          <TutorialPreview sectionId={sectionId} step={currentStep} onNavigate={navigateToStep} />
        </div>
      </div>
    </div>
  );
}
