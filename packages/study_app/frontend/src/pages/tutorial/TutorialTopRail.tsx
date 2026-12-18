import { ChevronLeftIcon, ChevronRightIcon, SignOutIcon } from "../../components/Icons";
import {
  type TutorialSectionId,
  type TutorialStepDefinition,
  type TutorialStepId,
  firstTutorialStepId,
  nextTutorialLocation,
  previousTutorialLocation,
  tutorialSequence,
} from "../../tutorialGuidance";

type TutorialTopRailProps = {
  currentStep: TutorialStepDefinition;
  next: ReturnType<typeof nextTutorialLocation>;
  previous: ReturnType<typeof previousTutorialLocation>;
  sectionId: TutorialSectionId;
  onExit: () => void;
  onNavigate: (sectionId: TutorialSectionId, stepId: TutorialStepId) => void;
};

export function TutorialTopRail(props: TutorialTopRailProps) {
  const sequence = tutorialSequence();
  const currentIndex = sequence.findIndex(
    (candidate) =>
      candidate.sectionId === props.sectionId && candidate.stepId === props.currentStep.id,
  );
  const progressLabel = currentIndex >= 0 ? `Step ${currentIndex + 1} of ${sequence.length}` : null;
  const currentLocation = currentIndex >= 0 ? sequence[currentIndex] : sequence[0];
  const currentLocationValue = `${currentLocation.sectionId}:${currentLocation.stepId}`;

  return (
    <div className="page-card page-card-fill tutorial-top-rail" data-testid="tutorial-top-rail">
      <div className="tutorial-top-rail-actions">
        <div className="tutorial-top-rail-primary">
          <span className="tutorial-top-rail-badge">Tutorial</span>
          {progressLabel ? <span className="tutorial-top-rail-progress">{progressLabel}</span> : null}
        </div>
        <div className="tutorial-top-rail-step-wrap">
          <select
            className="tutorial-step-picker"
            aria-label="Tutorial Step"
            value={currentLocationValue}
            onChange={(event) => {
              const nextLocation = sequence.find(
                (candidate) => `${candidate.sectionId}:${candidate.stepId}` === event.target.value,
              );
              if (!nextLocation) {
                return;
              }
              props.onNavigate(nextLocation.sectionId, nextLocation.stepId);
            }}
          >
            {sequence.map((candidate, index) => {
              const optionValue = `${candidate.sectionId}:${candidate.stepId}`;
              const optionLabel = index === 0 ? "Task Dashboard" : candidate.step.title;
              return (
                <option key={optionValue} value={optionValue}>
                  {optionLabel}
                </option>
              );
            })}
          </select>
        </div>
        <div className="tutorial-top-rail-button-group">
          <button
            type="button"
            className="ghost-button icon-button tutorial-top-rail-icon-button"
            aria-label="Start from beginning"
            title="Start from beginning"
            onClick={() => props.onNavigate("dashboard", firstTutorialStepId("dashboard"))}
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="m15 6.5-5.5 5.5L15 17.5" />
              <path d="m9 6.5-5.5 5.5L9 17.5" />
            </svg>
          </button>
          <button
            type="button"
            className="ghost-button icon-button tutorial-top-rail-icon-button"
            aria-label="Back"
            title="Back"
            disabled={!props.previous}
            onClick={() =>
              props.previous ? props.onNavigate(props.previous.sectionId, props.previous.stepId) : undefined
            }
          >
            <ChevronLeftIcon />
          </button>
          <button
            type="button"
            className="ghost-button icon-button tutorial-top-rail-icon-button"
            aria-label="Next"
            title="Next"
            disabled={!props.next}
            onClick={() => (props.next ? props.onNavigate(props.next.sectionId, props.next.stepId) : undefined)}
          >
            <ChevronRightIcon />
          </button>
          <button
            type="button"
            className="ghost-button icon-button tutorial-top-rail-icon-button"
            aria-label="Exit Tutorial"
            title="Exit Tutorial"
            onClick={props.onExit}
          >
            <SignOutIcon />
          </button>
        </div>
      </div>
    </div>
  );
}
