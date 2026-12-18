export type SortDirection = "asc" | "desc";

export function asString(candidate: unknown): string | undefined {
  return typeof candidate === "string" && candidate.trim().length
    ? candidate
    : undefined;
}

export function asBoolean(candidate: unknown): boolean | undefined {
  if (candidate === true || candidate === "true" || candidate === "1") {
    return true;
  }
  if (candidate === false || candidate === "false" || candidate === "0") {
    return false;
  }
  return undefined;
}

export function asPage(candidate: unknown): number | undefined {
  const value =
    typeof candidate === "number"
      ? candidate
      : typeof candidate === "string"
        ? Number(candidate)
        : NaN;
  return Number.isFinite(value) && value >= 1 ? Math.floor(value) : undefined;
}

export function asOneOf<TValue extends string>(
  values: readonly TValue[],
  candidate: unknown,
): TValue | undefined {
  if (typeof candidate !== "string") {
    return undefined;
  }
  return values.includes(candidate as TValue)
    ? (candidate as TValue)
    : undefined;
}
