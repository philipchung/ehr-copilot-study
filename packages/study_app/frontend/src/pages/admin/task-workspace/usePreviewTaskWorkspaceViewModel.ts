import { useMemo } from "react";

import {
  resolveAdminTaskWorkspacePublishGate,
  type AdminAssignmentPlan,
} from "../../../api/admin";
import type { AdminCasesSearch } from "../workspace";
import { formatDateLabel, roleLabel } from "../../../pageUtils";
import { countedTerm } from "../../../studyTerminology";
import {
  humanizePreviewChangeValue,
  humanizePreviewStatus,
  previewAssigneeBucketLabel,
  previewAssigneeBucketUserId,
  previewCandidateCountFilterValue,
  previewChangeValue,
  subsetStateValue,
  UNASSIGNED_PREVIEW_RATER_FILTER,
} from "./derivedData";
import { buildPreviewRaterOptions } from "./taskWorkspaceViewModelShared";
import type {
  DraftIssueFocusState,
  PreviewMatrixRow,
  PreviewRaterSummary,
} from "./taskWorkspaceTypes";

export function usePreviewTaskWorkspaceViewModel(args: {
  activeDraftIssueScope: DraftIssueFocusState | null;
  preview: AdminAssignmentPlan;
  search: AdminCasesSearch;
}) {
  const previewRows = args.preview.task_rows;
  const issueFocusedRows = useMemo(() => {
    if (!args.activeDraftIssueScope || args.search.view !== "task") {
      return previewRows;
    }
    const rowKeys = new Set(
      args.activeDraftIssueScope.affectedRows.map(
        (row) => `${row.case_id}:${row.task_key}:${row.role}:${row.task_id ?? ""}`,
      ),
    );
    return previewRows.filter((row) =>
      rowKeys.has(`${row.case_id}:${row.task_key}:${row.role ?? ""}:${row.task_id ?? ""}`),
    );
  }, [args.activeDraftIssueScope, args.search.view, previewRows]);

  const previewRaterOptions = useMemo(
    () => buildPreviewRaterOptions(previewRows, { planned: true }),
    [previewRows],
  );
  const previewCurrentRaterOptions = useMemo(
    () => buildPreviewRaterOptions(previewRows, { planned: false }),
    [previewRows],
  );
  const previewDateOptions = useMemo(
    () =>
      Array.from(
        new Set(
          previewRows.map((row) => formatDateLabel(row.procedure_date)),
        ),
      ).sort(),
    [previewRows],
  );
  const previewSpecialtyOptions = useMemo(
    () => Array.from(new Set(previewRows.map((row) => row.surgical_specialty))).sort(),
    [previewRows],
  );
  const previewCandidateOptions = useMemo(
    () =>
      Array.from(
        new Set(
          previewRows
            .map((row) => previewCandidateCountFilterValue(row))
            .filter((count): count is string => count !== null),
        ),
      ).sort((left, right) => Number(left) - Number(right)),
    [previewRows],
  );
  const previewChangeOptions = useMemo(
    () =>
      Array.from(new Set(previewRows.map((row) => previewChangeValue(row)))).map((value) => ({
        value,
        label: humanizePreviewChangeValue(value),
      })),
    [previewRows],
  );
  const previewStatusOptions = useMemo(
    () =>
      Array.from(new Set(previewRows.map((row) => row.status).filter(Boolean)))
        .sort()
        .map((value) => ({ value, label: humanizePreviewStatus(value) })),
    [previewRows],
  );

  const filteredPreviewRows = useMemo(
    () =>
      (args.activeDraftIssueScope && args.search.view === "task"
        ? issueFocusedRows
        : previewRows
      ).filter((row) => {
        if (row.role && !["B", "C", "D"].includes(row.role)) {
          return false;
        }
        if (args.activeDraftIssueScope && args.search.view === "task") {
          return true;
        }
        if (args.search.role && row.role !== args.search.role) {
          return false;
        }
        if (args.search.case_id && row.case_id !== args.search.case_id) {
          return false;
        }
        if (args.search.rater_user_id) {
          if (
            previewAssigneeBucketUserId(row, { planned: true }) !== args.search.rater_user_id
          ) {
            return false;
          }
        }
        if (args.search.current_rater_user_id) {
          if (
            previewAssigneeBucketUserId(row, { planned: false }) !==
            args.search.current_rater_user_id
          ) {
            return false;
          }
        }
        if (args.search.status && row.status !== args.search.status) {
          return false;
        }
        if (
          args.search.procedure_date &&
          formatDateLabel(row.procedure_date) !== args.search.procedure_date
        ) {
          return false;
        }
        if (args.search.specialty && row.surgical_specialty !== args.search.specialty) {
          return false;
        }
        if (
          args.search.procedure_query &&
          !row.procedure_name.toLowerCase().includes(args.search.procedure_query.toLowerCase())
        ) {
          return false;
        }
        if (
          args.search.candidate_count &&
          previewCandidateCountFilterValue(row) !== args.search.candidate_count
        ) {
          return false;
        }
        if (
          args.search.subset_state &&
          subsetStateValue(row.subset_selected) !== args.search.subset_state
        ) {
          return false;
        }
        if (args.search.change && previewChangeValue(row) !== args.search.change) {
          return false;
        }
        if (args.search.changed_only && !row.is_changed_from_current) {
          return false;
        }
        if (args.search.unassignable_only && !row.is_unassignable) {
          return false;
        }
        return true;
      }),
    [args.activeDraftIssueScope, args.search, issueFocusedRows, previewRows],
  );

  const previewMatrix = useMemo<PreviewMatrixRow[]>(() => {
    const counts = new Map<string, PreviewMatrixRow>();
    for (const row of previewRows) {
      if (!row.role || !["B", "C", "D"].includes(row.role)) {
        continue;
      }
      const userId = previewAssigneeBucketUserId(row, { planned: true });
      const label = previewAssigneeBucketLabel(row, { planned: true });
      if (!userId || !label) {
        continue;
      }
      const entry = counts.get(userId) ?? {
        userId,
        label,
        B: 0,
        C: 0,
        D: 0,
        warnings: 0,
        unassignable: 0,
      };
      entry[row.role as "B" | "C" | "D"] += 1;
      if (row.is_unassignable) {
        entry.unassignable += 1;
      }
      counts.set(userId, entry);
    }
    return Array.from(counts.values()).sort((left, right) => {
      if (left.userId === UNASSIGNED_PREVIEW_RATER_FILTER) {
        return 1;
      }
      if (right.userId === UNASSIGNED_PREVIEW_RATER_FILTER) {
        return -1;
      }
      return left.label.localeCompare(right.label);
    });
  }, [previewRows]);

  const previewTaskSummaries = useMemo(
    () =>
      (["B", "C", "D"] as const).map((role) => {
        const rows = previewRows.filter((row) => row.role === role);
        return {
          role,
          label: roleLabel(role),
          totalCount: rows.length,
          changedCount: rows.filter((row) => row.is_changed_from_current).length,
          unassignableCount: rows.filter((row) => row.is_unassignable).length,
        };
      }),
    [previewRows],
  );

  const previewRaterSummaries = useMemo<PreviewRaterSummary[]>(
    () =>
      previewMatrix.map((row) => ({
        userId: row.userId,
        label: row.label,
        totalCount: row.B + row.C + row.D,
        byRole: { B: row.B, C: row.C, D: row.D },
        unassignableCount: row.unassignable,
      })),
    [previewMatrix],
  );

  const publishGate = resolveAdminTaskWorkspacePublishGate(args.preview.publish_preview);
  const publishBlockerCount = publishGate.blockerCount;
  const publishWarningCount =
    args.preview.publish_preview?.warning_count ??
    args.preview.publish_preview?.warnings.length ??
    0;

  return {
    activeDraftIssueScope: args.activeDraftIssueScope,
    filteredPreviewRows,
    previewCandidateOptions,
    previewChangeOptions,
    previewCurrentRaterOptions,
    previewDateOptions,
    previewMatrix,
    previewRaterOptions,
    previewRaterSummaries,
    previewSpecialtyOptions,
    previewStatusOptions,
    previewTaskSummaries,
    previewUnassignableCases: args.preview.preview?.unassignable_cases ?? [],
    publishBlockingSummary: publishGate.status === "requires_confirmation"
      ? countedTerm(
          args.preview.publish_preview?.confirmation_required_count ?? 0,
          "confirmation needed",
        )
      : publishGate.status === "partially_publishable"
        ? countedTerm(
            args.preview.publish_preview?.queued_without_confirmation_count ?? 0,
            "row staying queued",
          )
        : publishBlockerCount
      ? countedTerm(publishBlockerCount, "blocking item")
      : publishWarningCount
        ? countedTerm(publishWarningCount, "warning")
        : "Ready to publish",
  };
}
