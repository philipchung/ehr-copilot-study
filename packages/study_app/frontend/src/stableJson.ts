function canonicalizeJsonValue(value: unknown): unknown {
  if (Array.isArray(value)) {
    return value.map((item) => canonicalizeJsonValue(item));
  }
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>)
        .filter(([, nestedValue]) => nestedValue !== undefined)
        .sort(([leftKey], [rightKey]) => leftKey.localeCompare(rightKey))
        .map(([key, nestedValue]) => [key, canonicalizeJsonValue(nestedValue)]),
    );
  }
  return value;
}

export function stableJsonStringify(value: unknown) {
  return JSON.stringify(canonicalizeJsonValue(value)) ?? String(value);
}

export function stableJsonEqual(left: unknown, right: unknown) {
  if (Object.is(left, right)) {
    return true;
  }
  return stableJsonStringify(left) === stableJsonStringify(right);
}
