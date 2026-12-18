import { PauseCircleIcon, PlayCircleIcon } from "../../../components/Icons";
import { HelpTip } from "../../../components/HelpTip";
import { useTaskTimer } from "../../../hooks/useTaskTimer";
import { formatDuration } from "../../../pageUtils";

export function TimerPanel(props: {
  title?: string;
  timer: ReturnType<typeof useTaskTimer>;
  offline: boolean;
  interactive?: boolean;
  tutorialAnchorId?: string;
}) {
  return (
    <div
      className="page-card compact-panel timer-panel"
      data-tutorial-anchor={props.tutorialAnchorId}
    >
      <h3 className="inline-help timer-panel-header">
        <span>{props.title ?? "Timing"}</span>
        <HelpTip text="Total Time is wall-clock time since task was opened. Active Time pauses after 30 seconds without Study App activity, after 30 seconds away from the window or hidden tab, when the view closes, or when manually paused." />
      </h3>
      <div className="compact-metrics-grid timer-panel-grid">
        <div className="compact-metric">
          <span className="compact-metric-label">Total Time</span>
          <strong>{formatDuration(props.timer.rawElapsedSeconds)}</strong>
        </div>
        <div className="compact-metric timer-metric-with-control">
          <div className="compact-metric-body">
            <span className="compact-metric-label">Active Time</span>
            <strong>{formatDuration(props.timer.systemActiveSeconds)}</strong>
          </div>
          {props.interactive === false ? null : (
            <button
              type="button"
              className="timer-icon-button"
              aria-label={
                props.timer.isRunning
                  ? "Pause active timer"
                  : "Resume active timer"
              }
              onFocus={(event) => {
                event.stopPropagation();
              }}
              onKeyDown={(event) => {
                event.stopPropagation();
              }}
              onPointerDown={(event) => {
                event.stopPropagation();
              }}
              onClick={() =>
                props.timer.isRunning
                  ? void props.timer.pause({ reason: "manual_pause" })
                  : void props.timer.resume({ reason: "manual_resume" })
              }
            >
              {props.timer.isRunning ? <PauseCircleIcon /> : <PlayCircleIcon />}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
