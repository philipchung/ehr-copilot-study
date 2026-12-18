import {
  type CSSProperties,
  type MouseEvent as ReactMouseEvent,
  useEffect,
  useRef,
  useState,
} from "react";

import { DashboardCompletionResolution } from "../../workspace";
import { ProgressPanelCard } from "../../../../components/progress/ProgressPanelCard";
import {
  ADMIN_TASK_BUCKET_KEYS,
  type AdminTaskBucketKey,
  adminTaskLabel,
  formatCompactDateLabel,
} from "../../../../pageUtils";
import {
  CHART_TOOLTIP_MAX_WIDTH_PX,
  CHART_TOOLTIP_VIEWPORT_PADDING_PX,
  resolveChartTooltipFocusPosition,
  resolveChartTooltipPosition,
} from "./chartTooltipPosition";

export type DashboardCompletionBar = {
  key: string;
  label: string;
  tooltipLabel: string;
  counts: Record<AdminTaskBucketKey, number>;
  total: number;
  startAt?: string | null;
  endAt?: string | null;
  blockId?: string | null;
};

export type StudyProgressStatusBucket = {
  key: string;
  label: string;
  count: number;
};

export type WorkflowProgressBar = {
  key: string;
  label: string;
  subtitle: string;
  completed: number;
  goal: number;
  statusBuckets: StudyProgressStatusBucket[];
};

export type SpecialtyDistributionSegment = {
  key: string;
  label: string;
};

export type SpecialtyDistributionBar = {
  key: string;
  label: string;
  total: number;
  counts: Record<string, number>;
};

export type SpecialtyDistributionMode = "all_cases" | "subset_cases";

type StudySnapshotSlice = {
  key: string;
  label: string;
  value: number;
  color: string;
};

type ChartTooltipState = {
  title: string;
  lines: string[];
  x: number;
  y: number;
};

const chartTooltipContainerStyle = {
  "--dashboard-chart-tooltip-max-width": `${CHART_TOOLTIP_MAX_WIDTH_PX}px`,
  "--dashboard-chart-tooltip-safe-inset": `${CHART_TOOLTIP_VIEWPORT_PADDING_PX}px`,
} as CSSProperties;

function buildAxisTickLabels(maxValue: number) {
  if (maxValue <= 2) {
    return [String(maxValue), "", "", "", "0"];
  }
  const values = [1, 0.75, 0.5, 0.25, 0].map((value) => Math.round(maxValue * value));
  return values.map((value, index) => {
    if (
      index > 0 &&
      index < values.length - 1 &&
      (value === values[index - 1] || value === values[index + 1])
    ) {
      return "";
    }
    return String(value);
  });
}

function chartTaskColor(taskKey: AdminTaskBucketKey) {
  switch (taskKey) {
    case "chart_review_plan_creation":
      return "var(--chart-task-chart-review)";
    case "anes_a_eval":
      return "var(--chart-task-a)";
    case "anes_b_eval":
      return "var(--chart-task-b)";
    case "anes_c_eval":
      return "var(--chart-task-c)";
    case "anes_d_eval":
      return "var(--chart-task-d)";
  }
}

function chartWorkflowStatusColor(statusKey: string) {
  switch (statusKey) {
    case "completed":
    case "complete":
      return "var(--chart-completed)";
    case "in_progress":
      return "var(--chart-assigned)";
    case "phase_1_in_progress":
      return "var(--chart-task-chart-review)";
    case "ready_for_anes_b":
    case "awaiting_anes_a_eval":
    case "waiting_for_anes_c":
    case "waiting_for_anes_d":
      return "color-mix(in srgb, var(--chart-assigned) 65%, var(--panel-bg))";
    case "anes_a_eval_in_progress":
      return "var(--chart-task-a)";
    case "anes_b_assigned":
    case "anes_c_assigned":
    case "anes_d_assigned":
      return "color-mix(in srgb, var(--chart-assigned) 82%, white 18%)";
    case "anes_b_in_progress":
      return "var(--chart-task-b)";
    case "anes_c_in_progress":
      return "var(--chart-task-c)";
    case "anes_d_in_progress":
      return "var(--chart-task-d)";
    default:
      return "var(--chart-assigned)";
  }
}

function chartBlockColor(index: number) {
  const palette = [
    "hsl(18 70% 64%)",
    "hsl(42 72% 60%)",
    "hsl(86 56% 58%)",
    "hsl(145 46% 56%)",
    "hsl(196 62% 60%)",
    "hsl(228 68% 68%)",
    "hsl(274 54% 66%)",
    "hsl(330 56% 64%)",
  ];
  return palette[index % palette.length];
}

function clampedPercentage(value: number, total: number) {
  if (total <= 0) {
    return 0;
  }
  return Math.max(0, Math.min(100, (value / total) * 100));
}

function formatCompactDate(value: string | null | undefined) {
  return formatCompactDateLabel(value);
}

function formatCompactDateRange(startAt: string | null | undefined, endAt: string | null | undefined) {
  const startLabel = formatCompactDate(startAt);
  const endLabel = formatCompactDate(endAt);
  if (startLabel && endLabel) {
    return startLabel === endLabel ? startLabel : `${startLabel} - ${endLabel}`;
  }
  return startLabel ?? endLabel;
}

function polarPoint(centerX: number, centerY: number, radius: number, angle: number) {
  return {
    x: centerX + radius * Math.cos(angle),
    y: centerY + radius * Math.sin(angle),
  };
}

function describeDonutPath(
  centerX: number,
  centerY: number,
  innerRadius: number,
  outerRadius: number,
  startAngle: number,
  endAngle: number,
) {
  const sweep = endAngle - startAngle;
  if (sweep >= Math.PI * 2 - 0.0001) {
    const outerStart = polarPoint(centerX, centerY, outerRadius, -Math.PI / 2);
    const outerMid = polarPoint(centerX, centerY, outerRadius, Math.PI / 2);
    const innerStart = polarPoint(centerX, centerY, innerRadius, -Math.PI / 2);
    const innerMid = polarPoint(centerX, centerY, innerRadius, Math.PI / 2);
    return [
      `M ${outerStart.x} ${outerStart.y}`,
      `A ${outerRadius} ${outerRadius} 0 1 1 ${outerMid.x} ${outerMid.y}`,
      `A ${outerRadius} ${outerRadius} 0 1 1 ${outerStart.x} ${outerStart.y}`,
      `M ${innerStart.x} ${innerStart.y}`,
      `A ${innerRadius} ${innerRadius} 0 1 0 ${innerMid.x} ${innerMid.y}`,
      `A ${innerRadius} ${innerRadius} 0 1 0 ${innerStart.x} ${innerStart.y}`,
    ].join(" ");
  }

  const largeArcFlag = sweep > Math.PI ? 1 : 0;
  const outerStart = polarPoint(centerX, centerY, outerRadius, startAngle);
  const outerEnd = polarPoint(centerX, centerY, outerRadius, endAngle);
  const innerEnd = polarPoint(centerX, centerY, innerRadius, endAngle);
  const innerStart = polarPoint(centerX, centerY, innerRadius, startAngle);

  return [
    `M ${outerStart.x} ${outerStart.y}`,
    `A ${outerRadius} ${outerRadius} 0 ${largeArcFlag} 1 ${outerEnd.x} ${outerEnd.y}`,
    `L ${innerEnd.x} ${innerEnd.y}`,
    `A ${innerRadius} ${innerRadius} 0 ${largeArcFlag} 0 ${innerStart.x} ${innerStart.y}`,
    "Z",
  ].join(" ");
}

function ChartTooltip(props: { tooltip: ChartTooltipState | null }) {
  const tooltip = props.tooltip;
  if (!tooltip) {
    return null;
  }
  return (
    <div className="dashboard-chart-tooltip" style={{ left: `${tooltip.x}px`, top: `${tooltip.y}px` }}>
      <strong>{tooltip.title}</strong>
      {tooltip.lines.map((line) => (
        <div key={`${tooltip.title}-${line}`}>{line}</div>
      ))}
    </div>
  );
}

export function CompletionTrendChart(props: {
  resolution: DashboardCompletionResolution;
  onResolutionChange: (value: DashboardCompletionResolution) => void;
  bars: DashboardCompletionBar[];
  blockGroupingLabel?: string;
}) {
  const plotRef = useRef<HTMLDivElement | null>(null);
  const hasAutoScrolledDailyRef = useRef(false);
  const [tooltip, setTooltip] = useState<ChartTooltipState | null>(null);
  const maxTotal = Math.max(1, ...props.bars.map((bar) => bar.total));
  const axisLabels = buildAxisTickLabels(maxTotal);

  useEffect(() => {
    if (props.resolution !== "daily") {
      hasAutoScrolledDailyRef.current = false;
      return;
    }
    if (!plotRef.current || hasAutoScrolledDailyRef.current || props.bars.length === 0) {
      return;
    }
    requestAnimationFrame(() => {
      plotRef.current?.scrollTo({
        left: plotRef.current.scrollWidth,
        behavior: "auto",
      });
      hasAutoScrolledDailyRef.current = true;
    });
  }, [props.bars, props.resolution]);

  const showTooltip = (event: ReactMouseEvent<HTMLButtonElement>, bar: DashboardCompletionBar) => {
    const position = resolveChartTooltipPosition(plotRef.current, event);
    if (!position) {
      return;
    }
    setTooltip({
      title: bar.tooltipLabel,
      lines: [
        ...ADMIN_TASK_BUCKET_KEYS.map((taskKey) => `${adminTaskLabel(taskKey)}: ${bar.counts[taskKey]}`),
        `Total: ${bar.total}`,
      ],
      x: position.x,
      y: position.y,
    });
  };

  return (
    <ProgressPanelCard
      title="Completed Tasks Over Time"
      className="dashboard-chart-card"
      controls={
        <div className="filter-chip-row" role="group" aria-label="Completion trend resolution">
          <button
            type="button"
            className={`filter-chip${props.resolution === "daily" ? " active" : ""}`}
            onClick={() => props.onResolutionChange("daily")}
          >
            By Day
          </button>
          <button
            type="button"
            className={`filter-chip${props.resolution === "block" ? " active" : ""}`}
            onClick={() => props.onResolutionChange("block")}
          >
            By Block
          </button>
        </div>
      }
    >
      <div className="dashboard-chart-legend" aria-label="Task legend">
        {ADMIN_TASK_BUCKET_KEYS.map((taskKey) => (
          <span key={`completion-legend-${taskKey}`} className="dashboard-chart-legend-item">
            <span
              className="dashboard-chart-legend-swatch"
              style={{ background: chartTaskColor(taskKey) }}
              aria-hidden="true"
            />
            {adminTaskLabel(taskKey)}
          </span>
        ))}
      </div>
      {props.bars.length ? (
        <div className="dashboard-chart-shell">
          <div className="dashboard-chart-axis">
            {axisLabels.map((label, index) => (
              <span key={`completion-tick-${index}`}>{label}</span>
            ))}
          </div>
          <div
            ref={plotRef}
            className="dashboard-chart-plot"
            style={chartTooltipContainerStyle}
          >
            <div className="dashboard-chart-guides" aria-hidden="true">
              {[0, 1, 2, 3].map((index) => (
                <span key={`completion-guide-${index}`} />
              ))}
            </div>
            <div
              className={`dashboard-chart-bars ${
                props.resolution === "daily"
                  ? "dashboard-chart-bars-daily"
                  : "dashboard-chart-bars-block"
              }`}
            >
              {props.bars.map((bar) => (
                <div key={bar.key} className="dashboard-chart-column">
                  <button
                    type="button"
                    className="dashboard-chart-bar dashboard-chart-bar-stacked"
                    aria-label={`Completed tasks for ${bar.tooltipLabel}. Total ${bar.total}.`}
                    onMouseEnter={(event) => showTooltip(event, bar)}
                    onMouseMove={(event) => showTooltip(event, bar)}
                    onMouseLeave={() => setTooltip(null)}
                    onFocus={() => {
                      const position = resolveChartTooltipFocusPosition(plotRef.current);
                      setTooltip({
                        title: bar.tooltipLabel,
                        lines: [
                          ...ADMIN_TASK_BUCKET_KEYS.map(
                            (taskKey) => `${adminTaskLabel(taskKey)}: ${bar.counts[taskKey]}`,
                          ),
                          `Total: ${bar.total}`,
                        ],
                        x: position.x,
                        y: position.y,
                      });
                    }}
                    onBlur={() => setTooltip(null)}
                  >
                    {bar.total > 0 ? (
                      ADMIN_TASK_BUCKET_KEYS.map((taskKey) =>
                        bar.counts[taskKey] > 0 ? (
                          <span
                            key={`${bar.key}-${taskKey}`}
                            className="dashboard-chart-segment"
                            style={{
                              height: `${(bar.counts[taskKey] / maxTotal) * 100}%`,
                              background: chartTaskColor(taskKey),
                            }}
                          />
                        ) : null,
                      )
                    ) : (
                      <span className="dashboard-chart-empty-bar" />
                    )}
                  </button>
                  {props.resolution === "block" ? (
                    <span className="dashboard-chart-label-stack">
                      <span className="dashboard-chart-label">{bar.label}</span>
                      {formatCompactDateRange(bar.startAt, bar.endAt) ? (
                        <span className="dashboard-chart-sublabel">
                          {formatCompactDateRange(bar.startAt, bar.endAt)}
                        </span>
                      ) : null}
                    </span>
                  ) : (
                    <span className="dashboard-chart-label">{bar.label}</span>
                  )}
                </div>
              ))}
            </div>
            <ChartTooltip tooltip={tooltip} />
          </div>
        </div>
      ) : (
        <div className="panel-empty-state">No completed tasks yet.</div>
      )}
    </ProgressPanelCard>
  );
}

export function SpecialtyDistributionChart(props: {
  mode: SpecialtyDistributionMode;
  onModeChange: (value: SpecialtyDistributionMode) => void;
  bars: SpecialtyDistributionBar[];
  segments: SpecialtyDistributionSegment[];
  blockGroupingLabel?: string;
}) {
  const plotRef = useRef<HTMLDivElement | null>(null);
  const [tooltip, setTooltip] = useState<ChartTooltipState | null>(null);
  const maxTotal = Math.max(1, ...props.bars.map((bar) => bar.total));

  const tooltipLinesForBar = (bar: SpecialtyDistributionBar) => [
    ...props.segments.map((segment) => `${segment.label}: ${bar.counts[segment.key] ?? 0}`),
    `Total: ${bar.total}`,
  ];

  const showTooltip = (
    event: ReactMouseEvent<HTMLButtonElement>,
    bar: SpecialtyDistributionBar,
  ) => {
    const position = resolveChartTooltipPosition(plotRef.current, event);
    if (!position) {
      return;
    }
    setTooltip({
      title: bar.label,
      lines: tooltipLinesForBar(bar),
      x: position.x,
      y: position.y,
    });
  };

  return (
    <ProgressPanelCard
      title="Case Surgical Specialty"
      className="dashboard-chart-card specialty-chart-card"
      controls={
        <div className="filter-chip-row" role="group" aria-label="Specialty scope">
          <button
            type="button"
            className={`filter-chip${props.mode === "all_cases" ? " active" : ""}`}
            onClick={() => props.onModeChange("all_cases")}
          >
            All Cases
          </button>
          <button
            type="button"
            className={`filter-chip${props.mode === "subset_cases" ? " active" : ""}`}
            onClick={() => props.onModeChange("subset_cases")}
          >
            Subset Cases
          </button>
        </div>
      }
    >
      <div className="dashboard-chart-legend" aria-label="Block legend">
        {props.segments.map((segment, index) => (
          <span key={`specialty-legend-${segment.key}`} className="dashboard-chart-legend-item">
            <span
              className="dashboard-chart-legend-swatch"
              style={{ background: chartBlockColor(index) }}
              aria-hidden="true"
            />
            {segment.label}
          </span>
        ))}
      </div>
      {props.bars.length ? (
        <div
          ref={plotRef}
          className="specialty-chart-shell"
          style={chartTooltipContainerStyle}
        >
          <div className="specialty-chart-scale-row" aria-hidden="true">
            <span />
            <div className="specialty-chart-scale">
              <span>0</span>
              <span>{Math.round(maxTotal / 2)}</span>
              <span>{maxTotal}</span>
            </div>
            <span />
          </div>
          <div className="specialty-chart-list">
            {props.bars.map((bar) => (
              <div key={bar.key} className="specialty-chart-row">
                <span className="specialty-chart-row-label">{bar.label}</span>
                <button
                  type="button"
                  className="specialty-chart-track"
                  aria-label={`${bar.label} total cases: ${bar.total}`}
                  onMouseEnter={(event) => showTooltip(event, bar)}
                  onMouseMove={(event) => showTooltip(event, bar)}
                  onMouseLeave={() => setTooltip(null)}
                  onFocus={() => {
                    const position = resolveChartTooltipFocusPosition(plotRef.current);
                    setTooltip({
                      title: bar.label,
                      lines: tooltipLinesForBar(bar),
                      x: position.x,
                      y: position.y,
                    });
                  }}
                  onBlur={() => setTooltip(null)}
                >
                  {bar.total > 0 ? (
                    <span
                      className="specialty-chart-track-fill"
                      style={{ width: `${clampedPercentage(bar.total, maxTotal)}%` }}
                    >
                      {props.segments.map((segment, index) =>
                        (bar.counts[segment.key] ?? 0) > 0 ? (
                          <span
                            key={`${bar.key}-${segment.key}`}
                            className="specialty-chart-track-segment"
                            style={{
                              width: `${clampedPercentage(bar.counts[segment.key] ?? 0, bar.total)}%`,
                              background: chartBlockColor(index),
                            }}
                          />
                        ) : null,
                      )}
                    </span>
                  ) : (
                    <span className="dashboard-chart-empty-bar specialty-chart-empty-bar" />
                  )}
                </button>
                <strong className="specialty-chart-row-total">{bar.total}</strong>
              </div>
            ))}
          </div>
          <ChartTooltip tooltip={tooltip} />
        </div>
      ) : (
        <div className="panel-empty-state">No specialty counts available yet.</div>
      )}
    </ProgressPanelCard>
  );
}

export function StudySnapshotChart(props: {
  totalCases: number;
  phase1Completed: number;
  phase1InProgress: number;
  phase2Completed: number;
  phase2InProgress: number;
}) {
  const chartSize = 300;
  const center = chartSize / 2;
  const phase1Total = props.phase1Completed + props.phase1InProgress;
  const phase2Total = props.phase2Completed + props.phase2InProgress;
  const phase1Slices: StudySnapshotSlice[] = [
    {
      key: "phase-1-completed",
      label: "Completed",
      value: props.phase1Completed,
      color: "var(--chart-completed)",
    },
    {
      key: "phase-1-in-progress",
      label: "In Progress",
      value: props.phase1InProgress,
      color: "var(--chart-task-chart-review)",
    },
  ];
  const phase2Slices: StudySnapshotSlice[] = [
    {
      key: "phase-2-completed",
      label: "Completed",
      value: props.phase2Completed,
      color: "var(--chart-task-b)",
    },
    {
      key: "phase-2-in-progress",
      label: "In Progress",
      value: props.phase2InProgress,
      color: "var(--chart-task-c)",
    },
  ];

  const buildRingSegments = (
    total: number,
    slices: StudySnapshotSlice[],
    innerRadius: number,
    outerRadius: number,
  ) => {
    let angleCursor = -Math.PI / 2;
    return slices
      .filter((slice) => slice.value > 0 && total > 0)
      .map((slice) => {
        const sweep = (slice.value / total) * Math.PI * 2;
        const startAngle = angleCursor;
        const endAngle = angleCursor + sweep;
        angleCursor = endAngle;
        return {
          ...slice,
          path: describeDonutPath(center, center, innerRadius, outerRadius, startAngle, endAngle),
        };
      });
  };

  const phase1Segments = buildRingSegments(phase1Total, phase1Slices, 110, 132);
  const phase2Segments = buildRingSegments(phase2Total, phase2Slices, 76, 98);

  const breakdownGroups = [
    {
      key: "phase-1",
      label: "Phase 1",
      ringLabel: "Outer ring",
      total: phase1Total,
      slices: phase1Slices,
    },
    {
      key: "phase-2",
      label: "Phase 2",
      ringLabel: "Inner ring",
      total: phase2Total,
      slices: phase2Slices,
    },
  ];

  return (
    <ProgressPanelCard
      title="Study Snapshot"
      className="dashboard-chart-card study-snapshot-chart-card"
    >
      <div className="study-snapshot-pie-layout">
        <div className="study-snapshot-pie-shell">
          <svg
            className="study-snapshot-pie-svg"
            viewBox={`0 0 ${chartSize} ${chartSize}`}
            role="img"
            aria-label={`Study snapshot. Total cases ${props.totalCases}. Phase 1 completed ${props.phase1Completed}, in progress ${props.phase1InProgress}. Phase 2 completed ${props.phase2Completed}, in progress ${props.phase2InProgress}.`}
          >
            <circle
              cx={center}
              cy={center}
              r={121}
              fill="none"
              stroke="color-mix(in srgb, var(--field-border) 58%, transparent)"
              strokeWidth={22}
            />
            <circle
              cx={center}
              cy={center}
              r={87}
              fill="none"
              stroke="color-mix(in srgb, var(--field-border) 58%, transparent)"
              strokeWidth={22}
            />
            {phase1Segments.map((segment) => (
              <path key={segment.key} d={segment.path} fill={segment.color} fillRule="evenodd" />
            ))}
            {phase2Segments.map((segment) => (
              <path key={segment.key} d={segment.path} fill={segment.color} fillRule="evenodd" />
            ))}
            <circle
              cx={center}
              cy={center}
              r={60}
              fill="color-mix(in srgb, var(--panel-bg) 96%, black 4%)"
              stroke="color-mix(in srgb, var(--panel-border) 70%, transparent)"
              strokeWidth={1}
            />
            <text x={center} y={145} textAnchor="middle" className="study-snapshot-pie-center-label">
              TOTAL CASES
            </text>
            <text x={center} y={168} textAnchor="middle" className="study-snapshot-pie-center-value">
              {props.totalCases}
            </text>
          </svg>
        </div>
        <div className="study-snapshot-breakdown-grid">
          {breakdownGroups.map((group) => (
            <section key={group.key} className="study-snapshot-breakdown-card">
              <div className="study-snapshot-breakdown-header">
                <strong>{group.label}</strong>
                <span>
                  {group.ringLabel} · {group.total} total
                </span>
              </div>
              <div className="study-snapshot-breakdown-list">
                {group.slices.map((slice) => (
                  <div key={slice.key} className="study-snapshot-breakdown-item">
                    <span
                      className="dashboard-chart-legend-swatch"
                      style={{ background: slice.color }}
                      aria-hidden="true"
                    />
                    <div className="study-snapshot-breakdown-copy">
                      <span>{slice.label}</span>
                      <span>{Math.round(clampedPercentage(slice.value, group.total))}%</span>
                    </div>
                    <strong>{slice.value}</strong>
                  </div>
                ))}
              </div>
            </section>
          ))}
        </div>
      </div>
    </ProgressPanelCard>
  );
}

export function WorkflowProgressChart(props: {
  bars: WorkflowProgressBar[];
}) {
  const plotRef = useRef<HTMLDivElement | null>(null);
  const [tooltip, setTooltip] = useState<ChartTooltipState | null>(null);
  const rowTotals = props.bars.map((bar) =>
    bar.statusBuckets.reduce((total, bucket) => total + bucket.count, 0),
  );
  const maxValue = Math.max(1, ...rowTotals);

  const showTooltip = (
    event: ReactMouseEvent<HTMLDivElement>,
    bar: WorkflowProgressBar,
    totalCount: number,
  ) => {
    const position = resolveChartTooltipPosition(plotRef.current, event);
    if (!position) {
      return;
    }
    setTooltip({
      title: bar.label,
      lines: [
        bar.subtitle,
        ...bar.statusBuckets.map((bucket) => `${bucket.label}: ${bucket.count}`),
        `Completed: ${bar.completed} / ${bar.goal}`,
        `Tracked cases: ${totalCount}`,
      ],
      x: position.x,
      y: position.y,
    });
  };

  return (
    <ProgressPanelCard
      title="Study Component Completion"
      className="dashboard-chart-card"
    >
      <div
        ref={plotRef}
        className="workflow-chart-shell"
        style={chartTooltipContainerStyle}
      >
        <div className="workflow-chart-list">
          {props.bars.map((bar) => {
            const totalCount = bar.statusBuckets.reduce((total, bucket) => total + bucket.count, 0);
            const visibleBuckets = bar.statusBuckets.filter((bucket) => bucket.count > 0);
            return (
              <div
                key={bar.key}
                className="workflow-chart-item"
                tabIndex={0}
                onMouseEnter={(event) => showTooltip(event, bar, totalCount)}
                onMouseMove={(event) => showTooltip(event, bar, totalCount)}
                onMouseLeave={() => setTooltip(null)}
                onFocus={() => {
                  const position = resolveChartTooltipFocusPosition(plotRef.current);
                  setTooltip({
                    title: bar.label,
                    lines: [
                      bar.subtitle,
                      ...bar.statusBuckets.map((bucket) => `${bucket.label}: ${bucket.count}`),
                      `Completed: ${bar.completed} / ${bar.goal}`,
                      `Tracked cases: ${totalCount}`,
                    ],
                    x: position.x,
                    y: position.y,
                  });
                }}
                onBlur={() => setTooltip(null)}
              >
                <div className="workflow-chart-item-header">
                  <div className="workflow-chart-meta">
                    <span className="workflow-chart-label">{bar.label}</span>
                    <span className="workflow-chart-detail">{bar.subtitle}</span>
                  </div>
                  <strong className="workflow-chart-total">
                    {bar.completed} / {bar.goal}
                  </strong>
                </div>
                <div className="workflow-chart-scale-row" aria-hidden="true">
                  <span>0</span>
                  <span>{Math.round(maxValue / 2)}</span>
                  <span>{maxValue}</span>
                </div>
                <div className="workflow-chart-row">
                  <div className="workflow-chart-track">
                    {totalCount > 0 ? (
                      <div
                        className="workflow-chart-track-fill"
                        style={{ width: `${clampedPercentage(totalCount, maxValue)}%` }}
                      >
                        {bar.statusBuckets.map((bucket) =>
                          bucket.count > 0 ? (
                            <span
                              key={`${bar.key}-${bucket.key}`}
                              className="workflow-chart-segment-button"
                              style={{
                                width: `${clampedPercentage(bucket.count, totalCount)}%`,
                                background: chartWorkflowStatusColor(bucket.key),
                              }}
                            />
                          ) : null,
                        )}
                      </div>
                    ) : (
                      <span className="dashboard-chart-empty-bar specialty-chart-empty-bar" />
                    )}
                  </div>
                </div>
                <div
                  className="dashboard-chart-legend workflow-chart-item-legend"
                  aria-label={`${bar.label} status legend`}
                >
                  {(visibleBuckets.length ? visibleBuckets : bar.statusBuckets).map((bucket) => (
                    <span key={`${bar.key}-legend-${bucket.key}`} className="dashboard-chart-legend-item">
                      <span
                        className="dashboard-chart-legend-swatch"
                        style={{ background: chartWorkflowStatusColor(bucket.key) }}
                        aria-hidden="true"
                      />
                      {bucket.label}
                    </span>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
        <ChartTooltip tooltip={tooltip} />
      </div>
    </ProgressPanelCard>
  );
}
