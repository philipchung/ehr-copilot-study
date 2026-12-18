import { useId, useLayoutEffect, useState } from "react";

import { ChevronDownIcon, ChevronUpIcon } from "../../components/Icons";
import type { TutorialStepDefinition } from "../../tutorialGuidance";

export function TutorialAnnotation(props: {
  previewRef: React.RefObject<HTMLDivElement | null>;
  resetKey: string;
  step: TutorialStepDefinition;
}) {
  const [expanded, setExpanded] = useState(true);
  const bodyId = useId();

  useLayoutEffect(() => {
    setExpanded(true);
  }, [props.resetKey]);

  useLayoutEffect(() => {
    let activeAnchor: HTMLElement | null = null;
    let activeAnchorObserver: ResizeObserver | null = null;
    let previewObserver: ResizeObserver | null = null;
    let previewMutationObserver: MutationObserver | null = null;
    let frameId: number | null = null;

    const clearPreviewCutout = (preview: HTMLDivElement | null) => {
      if (!preview) {
        return;
      }
      delete preview.dataset.tutorialCutoutActive;
    };

    const clearAnchors = () => {
      if (activeAnchor) {
        delete activeAnchor.dataset.tutorialActive;
        delete activeAnchor.dataset.tutorialCutoutTarget;
        activeAnchor = null;
      }
      if (activeAnchorObserver) {
        activeAnchorObserver.disconnect();
        activeAnchorObserver = null;
      }
    };

    const scheduleUpdate = () => {
      if (frameId !== null) {
        return;
      }
      frameId = window.requestAnimationFrame(() => {
        frameId = null;
        updateAnnotation();
      });
    };

    const bindActiveAnchor = (anchor: HTMLElement, enableCutout: boolean) => {
      if (anchor === activeAnchor) {
        if (enableCutout) {
          activeAnchor.dataset.tutorialCutoutTarget = "true";
        } else {
          delete activeAnchor.dataset.tutorialCutoutTarget;
        }
        return;
      }
      if (activeAnchor) {
        delete activeAnchor.dataset.tutorialActive;
        delete activeAnchor.dataset.tutorialCutoutTarget;
      }
      if (activeAnchorObserver) {
        activeAnchorObserver.disconnect();
      }
      activeAnchor = anchor;
      activeAnchor.dataset.tutorialActive = "true";
      if (enableCutout) {
        activeAnchor.dataset.tutorialCutoutTarget = "true";
      }
      activeAnchorObserver = new ResizeObserver(scheduleUpdate);
      activeAnchorObserver.observe(activeAnchor);
    };

    const updateAnnotation = () => {
      const preview = props.previewRef.current;
      if (!preview) {
        clearAnchors();
        return;
      }
      if (!previewObserver) {
        previewObserver = new ResizeObserver(scheduleUpdate);
        previewObserver.observe(preview);
      }
      if (!previewMutationObserver) {
        previewMutationObserver = new MutationObserver(scheduleUpdate);
        previewMutationObserver.observe(preview, { childList: true, subtree: true });
      }
      const anchor = preview.querySelector<HTMLElement>(`[data-tutorial-anchor="${props.step.anchorId}"]`);
      if (!anchor) {
        clearAnchors();
        clearPreviewCutout(preview);
        return;
      }

      const highlightAnchor =
        preview.querySelector<HTMLElement>(
          `[data-tutorial-anchor="${props.step.highlightAnchorId ?? props.step.anchorId}"]`,
        ) ?? anchor;

      bindActiveAnchor(highlightAnchor, Boolean(props.step.highlightAnchorId));

      if (props.step.highlightAnchorId) {
        preview.dataset.tutorialCutoutActive = "true";
      } else {
        clearPreviewCutout(preview);
      }
    };

    scheduleUpdate();
    window.addEventListener("resize", scheduleUpdate);

    return () => {
      if (frameId !== null) {
        window.cancelAnimationFrame(frameId);
      }
      clearAnchors();
      clearPreviewCutout(props.previewRef.current);
      if (previewObserver) {
        previewObserver.disconnect();
      }
      if (previewMutationObserver) {
        previewMutationObserver.disconnect();
      }
      window.removeEventListener("resize", scheduleUpdate);
    };
  }, [props.previewRef, props.step.anchorId, props.step.highlightAnchorId]);

  const annotationInstructions = props.step.tutorialInstructions ?? props.step.instructions;

  return (
    <div
      data-testid="tutorial-annotation-card"
      className={`page-card tutorial-annotation-card ${expanded ? "" : "is-collapsed"}`.trim()}
    >
      <div className="tutorial-annotation-header">
        <div className="tutorial-annotation-drag-handle">
          <div className="tutorial-annotation-eyebrow">Tutorial</div>
          <h3>{props.step.title}</h3>
        </div>
        <button
          type="button"
          className="tutorial-annotation-toggle"
          aria-controls={bodyId}
          aria-expanded={expanded}
          aria-label={expanded ? "Collapse tutorial instructions" : "Expand tutorial instructions"}
          title={expanded ? "Collapse tutorial instructions" : "Expand tutorial instructions"}
          onClick={() => setExpanded((current) => !current)}
        >
          {expanded ? <ChevronUpIcon /> : <ChevronDownIcon />}
        </button>
      </div>
      {expanded ? (
        <div id={bodyId} className="tutorial-annotation-body">
          {props.step.tutorialLead ? <p className="panel-context-label">{props.step.tutorialLead}</p> : null}
          {annotationInstructions.length ? (
            <ol className="field-hint workflow-instruction-list">
              {annotationInstructions.map((instruction) => (
                <li key={`${props.step.id}-${instruction}`}>{instruction}</li>
              ))}
            </ol>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
