import { useMemo, useState } from "react";

import { DashboardCompletionResolution } from "../../pages/admin/workspace";
import { StudyProgressOverviewResponse } from "../../api/admin";
import {
  CompletionTrendChart,
  type DashboardCompletionBar,
  SpecialtyDistributionChart,
  type SpecialtyDistributionBar,
  type SpecialtyDistributionMode,
  type SpecialtyDistributionSegment,
  StudySnapshotChart,
  type WorkflowProgressBar,
  WorkflowProgressChart,
} from "../../pages/admin/components/charts/AdminDashboardCharts";

function mapCompletionBars(
  buckets: StudyProgressOverviewResponse["completed_task_series"]["daily"],
): DashboardCompletionBar[] {
  return buckets.map((bucket) => ({
    key: bucket.block_id ?? `${bucket.start_at ?? bucket.label}`,
    label: bucket.label,
    tooltipLabel: bucket.label,
    counts: {
      chart_review_plan_creation: bucket.tasks.chart_review_plan_creation ?? 0,
      anes_a_eval: bucket.tasks.anes_a_eval ?? 0,
      anes_b_eval: bucket.tasks.anes_b_eval ?? 0,
      anes_c_eval: bucket.tasks.anes_c_eval ?? 0,
      anes_d_eval: bucket.tasks.anes_d_eval ?? 0,
    },
    total: bucket.total,
    startAt: bucket.start_at,
    endAt: bucket.end_at,
    blockId: bucket.block_id,
  }));
}

function mapWorkflowBars(data: StudyProgressOverviewResponse): WorkflowProgressBar[] {
  return [data.anes_a_workflow_progress, ...data.study_component_progress].map((row) => ({
    key: row.key,
    label: row.label,
    subtitle: row.subtitle,
    completed: row.completed_case_count,
    goal: row.goal_case_count,
    statusBuckets: row.status_buckets,
  }));
}

function mapSpecialtyBars(
  mode: SpecialtyDistributionMode,
  data: StudyProgressOverviewResponse,
): {
  bars: SpecialtyDistributionBar[];
  segments: SpecialtyDistributionSegment[];
} {
  const dataset =
    mode === "all_cases"
      ? data.specialty_distribution.all_cases
      : data.specialty_distribution.subset_cases;
  const orderedSpecialties = Object.entries(dataset.specialty_counts)
    .sort((left, right) => left[1] - right[1] || left[0].localeCompare(right[0]))
    .map(([specialty]) => specialty);
  return {
    bars: orderedSpecialties.map((specialty) => ({
      key: specialty,
      label: specialty,
      total: dataset.specialty_counts[specialty] ?? 0,
      counts: Object.fromEntries(
        dataset.specialty_counts_by_block.map((bucket) => [
          bucket.block_id,
          bucket.specialty_counts[specialty] ?? 0,
        ]),
      ),
    })),
    segments: dataset.specialty_counts_by_block.map((bucket) => ({
      key: bucket.block_id,
      label: bucket.label,
    })),
  };
}

export function StudyProgressPanels(props: {
  data: StudyProgressOverviewResponse;
}) {
  const [resolution, setResolution] = useState<DashboardCompletionResolution>("daily");
  const [specialtyMode, setSpecialtyMode] = useState<SpecialtyDistributionMode>("all_cases");
  const completionBars = useMemo(
    () =>
      mapCompletionBars(
        resolution === "block"
          ? props.data.completed_task_series.by_block_8
          : props.data.completed_task_series.daily,
      ),
    [props.data, resolution],
  );
  const workflowBars = useMemo(() => mapWorkflowBars(props.data), [props.data]);
  const specialtyChart = useMemo(
    () => mapSpecialtyBars(specialtyMode, props.data),
    [props.data, specialtyMode],
  );

  return (
    <div className="field-stack">
      <StudySnapshotChart
        totalCases={props.data.study_snapshot.total_case_count}
        phase1Completed={props.data.study_snapshot.phase_1_completed_case_count}
        phase1InProgress={props.data.study_snapshot.phase_1_in_progress_case_count}
        phase2Completed={props.data.study_snapshot.phase_2_completed_case_count}
        phase2InProgress={props.data.study_snapshot.phase_2_in_progress_case_count}
      />
      <WorkflowProgressChart bars={workflowBars} />
      <SpecialtyDistributionChart
        mode={specialtyMode}
        onModeChange={setSpecialtyMode}
        bars={specialtyChart.bars}
        segments={specialtyChart.segments}
        blockGroupingLabel="current assignment blocks"
      />
      <CompletionTrendChart
        resolution={resolution}
        onResolutionChange={setResolution}
        bars={completionBars}
        blockGroupingLabel="current assignment blocks"
      />
    </div>
  );
}
