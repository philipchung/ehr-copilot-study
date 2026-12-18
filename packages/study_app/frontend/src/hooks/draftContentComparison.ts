import { stableJsonEqual } from "../stableJson";
import type { DraftState } from "../pages/workflows/components/workflowTypes";

export type DraftContentConflictClassification =
  | {
      kind: "no_content_metadata_drift" | "same_content_metadata_drift" | "local_empty";
      resolution: "adopt_server";
    }
  | {
      kind: "server_missing" | "server_empty";
      resolution: "rebase_local";
    }
  | {
      kind: "content_conflict";
      resolution: "manual_conflict";
    };

const NON_CONTENT_KEYS = new Set([
  "cached_value",
  "display_label",
  "displayLabel",
  "helper_text",
  "helperText",
  "initial_plan_snapshot",
  "label",
  "placeholder",
  "title",
  "updated_plan_snapshot",
]);

function isNonContentKey(key: string | undefined) {
  return (
    key !== undefined &&
    (NON_CONTENT_KEYS.has(key) ||
      key === "metadata" ||
      key.endsWith("_metadata") ||
      key.endsWith("Metadata"))
  );
}

function keyedObjectSortValue(value: unknown): string | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return null;
  }
  const key = (value as Record<string, unknown>).key;
  return typeof key === "string" ? key : null;
}

function sortKeyedObjectsWhenSafe(items: unknown[]) {
  const keyedItems = items.map((item) => ({
    item,
    key: keyedObjectSortValue(item),
  }));
  if (keyedItems.some(({ key }) => key === null)) {
    return items;
  }
  const safeKeyedItems = keyedItems as Array<{ item: unknown; key: string }>;
  const keys = safeKeyedItems.map(({ key }) => key);
  if (new Set(keys).size !== keys.length) {
    return items;
  }
  return [...safeKeyedItems]
    .sort((left, right) => left.key.localeCompare(right.key))
    .map(({ item }) => item);
}

function normalizeStructuredDraftContent(value: unknown, key?: string): unknown {
  if (value === null || value === undefined || value === "") {
    return undefined;
  }
  if (isNonContentKey(key)) {
    return undefined;
  }
  if (key === "explicit_blank" && value === false) {
    return undefined;
  }
  if (typeof value === "boolean" || typeof value === "number") {
    return value;
  }
  if (Array.isArray(value)) {
    const normalizedItems = value
      .map((item) => normalizeStructuredDraftContent(item))
      .filter((item) => item !== undefined);
    return normalizedItems.length > 0
      ? sortKeyedObjectsWhenSafe(normalizedItems)
      : undefined;
  }
  if (typeof value === "object") {
    const source = value as Record<string, unknown>;
    const normalizedEntries = Object.entries(source).flatMap(([childKey, childValue]) => {
      if (childKey === "key") {
        return [];
      }
      const normalizedValue = normalizeStructuredDraftContent(childValue, childKey);
      return normalizedValue === undefined ? [] : [[childKey, normalizedValue] as const];
    });
    if (normalizedEntries.length === 0) {
      return undefined;
    }
    return {
      ...(typeof source.key === "string" ? { key: source.key } : {}),
      ...Object.fromEntries(normalizedEntries),
    };
  }
  return value;
}

function normalizedStructuredDraftContent(value: unknown) {
  return normalizeStructuredDraftContent(value) ?? {};
}

function normalizedFormDraftContent(formJson: DraftState["formJson"]) {
  return normalizedStructuredDraftContent(formJson);
}

export function draftHasAuthoredContent(draft: DraftState) {
  return (
    draft.planText.trim() !== "" ||
    normalizeStructuredDraftContent(normalizedFormDraftContent(draft.formJson)) !== undefined ||
    normalizeStructuredDraftContent(draft.questionnaireJson) !== undefined
  );
}

export function sameDraftContent(left: DraftState, right: DraftState) {
  return (
    left.planText === right.planText &&
    stableJsonEqual(
      normalizedFormDraftContent(left.formJson),
      normalizedFormDraftContent(right.formJson),
    ) &&
    stableJsonEqual(
      normalizedStructuredDraftContent(left.questionnaireJson),
      normalizedStructuredDraftContent(right.questionnaireJson),
    )
  );
}

export function classifyDraftContentConflict(
  localDraft: DraftState,
  serverDraft: DraftState | null,
): DraftContentConflictClassification {
  const localHasContent = draftHasAuthoredContent(localDraft);
  if (!serverDraft) {
    return localHasContent
      ? { kind: "server_missing", resolution: "rebase_local" }
      : { kind: "no_content_metadata_drift", resolution: "adopt_server" };
  }

  const serverHasContent = draftHasAuthoredContent(serverDraft);
  if (!localHasContent && !serverHasContent) {
    return { kind: "no_content_metadata_drift", resolution: "adopt_server" };
  }
  if (!localHasContent) {
    return { kind: "local_empty", resolution: "adopt_server" };
  }
  if (!serverHasContent) {
    return { kind: "server_empty", resolution: "rebase_local" };
  }
  if (sameDraftContent(localDraft, serverDraft)) {
    return { kind: "same_content_metadata_drift", resolution: "adopt_server" };
  }
  return { kind: "content_conflict", resolution: "manual_conflict" };
}
