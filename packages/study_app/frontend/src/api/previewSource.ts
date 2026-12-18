import type { AdminAssignmentPlanSelectionSource } from "./assignmentPlanTypes";

export type { AdminAssignmentPlanSelectionSource };

export type AdminPreviewSourceParams = {
  accepted_version_id?: string | null;
  plan_selection?: AdminAssignmentPlanSelectionSource | string | null;
};

export type AdminPreviewSource =
  | { accepted_version_id?: undefined; plan_selection: "working_draft" }
  | { accepted_version_id?: undefined; plan_selection: "latest_saved" }
  | { accepted_version_id: string; plan_selection: "accepted_version" };

export type AdminPreviewSourceKey =
  | { accepted_version_id: null; plan_selection: "working_draft" }
  | { accepted_version_id: null; plan_selection: "latest_saved" }
  | { accepted_version_id: string; plan_selection: "accepted_version" }
  | {
      accepted_version_id: string | null;
      invalid_reason: string;
      plan_selection: "invalid";
      requested_plan_selection: AdminAssignmentPlanSelectionSource | string | null | undefined;
    };

export type AdminAssignmentPlanQuerySelection =
  | { source: "working_draft" }
  | { source: "latest_saved" }
  | { acceptedVersionId: string; source: "accepted_version" }
  | { acceptedVersionId?: string | null; source: string };

const ADMIN_ASSIGNMENT_PLAN_SELECTION_SOURCE_RECORD = {
  accepted_version: true,
  latest_saved: true,
  working_draft: true,
} satisfies Record<AdminAssignmentPlanSelectionSource, true>;

const ADMIN_ASSIGNMENT_PLAN_SELECTION_SOURCES = new Set(
  Object.keys(
    ADMIN_ASSIGNMENT_PLAN_SELECTION_SOURCE_RECORD,
  ) as AdminAssignmentPlanSelectionSource[],
);

function isAdminAssignmentPlanSelectionSource(
  value: string,
): value is AdminAssignmentPlanSelectionSource {
  return ADMIN_ASSIGNMENT_PLAN_SELECTION_SOURCES.has(
    value as AdminAssignmentPlanSelectionSource,
  );
}

function cleanAcceptedVersionId(acceptedVersionId: string | null | undefined) {
  const cleaned = acceptedVersionId?.trim();
  return cleaned ? cleaned : undefined;
}

export function normalizeAdminPreviewSource(
  params?: AdminPreviewSourceParams | null,
): AdminPreviewSource {
  const planSelection = params?.plan_selection ?? "working_draft";
  const acceptedVersionId = cleanAcceptedVersionId(params?.accepted_version_id);

  if (!isAdminAssignmentPlanSelectionSource(planSelection)) {
    throw new Error("Unsupported planner preview source.");
  }

  if (planSelection === "accepted_version") {
    if (!acceptedVersionId) {
      throw new Error(
        "Accepted-version preview source requires accepted_version_id.",
      );
    }
    return {
      accepted_version_id: acceptedVersionId,
      plan_selection: "accepted_version",
    };
  }

  if (acceptedVersionId) {
    throw new Error(
      "accepted_version_id requires plan_selection=accepted_version.",
    );
  }

  return { plan_selection: planSelection };
}

export function normalizeAdminPreviewSourceKey(
  params?: AdminPreviewSourceParams | null,
): AdminPreviewSourceKey {
  const planSelection = params?.plan_selection ?? "working_draft";
  const acceptedVersionId = cleanAcceptedVersionId(params?.accepted_version_id);

  if (!isAdminAssignmentPlanSelectionSource(planSelection)) {
    return {
      accepted_version_id: acceptedVersionId ?? null,
      invalid_reason: "Unsupported planner preview source.",
      plan_selection: "invalid",
      requested_plan_selection: planSelection,
    };
  }

  if (planSelection === "accepted_version") {
    if (!acceptedVersionId) {
      return {
        accepted_version_id: null,
        invalid_reason: "Accepted-version preview source requires accepted_version_id.",
        plan_selection: "invalid",
        requested_plan_selection: planSelection,
      };
    }
    return {
      accepted_version_id: acceptedVersionId,
      plan_selection: "accepted_version",
    };
  }

  if (acceptedVersionId) {
    return {
      accepted_version_id: acceptedVersionId,
      invalid_reason: "accepted_version_id requires plan_selection=accepted_version.",
      plan_selection: "invalid",
      requested_plan_selection: planSelection,
    };
  }

  return { accepted_version_id: null, plan_selection: planSelection };
}

export function previewSourceQueryParams(source: AdminPreviewSourceParams | null | undefined) {
  return normalizeAdminPreviewSource(source);
}

export function normalizeAdminAssignmentPlanQuerySelection(
  selection?: AdminAssignmentPlanQuerySelection | string | null,
): AdminPreviewSource {
  if (typeof selection === "string") {
    return normalizeAdminPreviewSource({
      accepted_version_id: selection,
      plan_selection: "accepted_version",
    });
  }
  if (!selection || selection.source === "working_draft") {
    if (cleanAcceptedVersionId((selection as { acceptedVersionId?: string | null } | null)?.acceptedVersionId)) {
      throw new Error(
        "accepted_version_id requires plan_selection=accepted_version.",
      );
    }
    return { plan_selection: "working_draft" };
  }
  if (selection.source === "latest_saved") {
    if (cleanAcceptedVersionId((selection as { acceptedVersionId?: string | null }).acceptedVersionId)) {
      throw new Error(
        "accepted_version_id requires plan_selection=accepted_version.",
      );
    }
    return { plan_selection: "latest_saved" };
  }
  if (selection.source !== "accepted_version") {
    throw new Error("Unsupported planner preview source.");
  }
  return normalizeAdminPreviewSource({
    accepted_version_id: selection.acceptedVersionId,
    plan_selection: "accepted_version",
  });
}

export function adminAssignmentPlanSelectionKey(
  selection?: AdminAssignmentPlanQuerySelection | null,
) {
  if (typeof selection === "string") {
    return normalizeAdminPreviewSourceKey({
      accepted_version_id: selection,
      plan_selection: "accepted_version",
    });
  }
  if (!selection) {
    return normalizeAdminPreviewSourceKey({ plan_selection: "working_draft" });
  }
  if ("acceptedVersionId" in selection) {
    return normalizeAdminPreviewSourceKey({
      accepted_version_id: selection.acceptedVersionId,
      plan_selection: selection.source,
    });
  }
  return normalizeAdminPreviewSourceKey({ plan_selection: selection.source });
}
