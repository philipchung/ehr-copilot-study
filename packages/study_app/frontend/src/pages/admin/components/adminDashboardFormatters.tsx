import type { ReactNode } from "react";

function renderSummaryValue(value: unknown): ReactNode {
  if (value === null || value === undefined) {
    return "0";
  }
  if (typeof value === "boolean") {
    return value ? "Yes" : "No";
  }
  if (typeof value === "number") {
    if (Number.isInteger(value)) {
      return String(value);
    }
    return String(Number(value.toPrecision(2)));
  }
  if (typeof value === "string") {
    return value;
  }
  if (Array.isArray(value)) {
    if (!value.length) {
      return "None";
    }
    return (
      <div className="field-stack">
        {value.map((item, index) => (
          <div key={index}>{renderSummaryValue(item)}</div>
        ))}
      </div>
    );
  }
  if (typeof value === "object") {
    return (
      <div className="field-stack">
        {Object.entries(value as Record<string, unknown>).map(([nestedKey, nestedValue]) => (
          <div key={nestedKey}>
            <strong>{nestedKey}:</strong> {renderSummaryValue(nestedValue)}
          </div>
        ))}
      </div>
    );
  }
  return String(value);
}

export function metricValue(record: Record<string, unknown> | undefined, key: string): ReactNode {
  if (!record) {
    return 0;
  }
  return renderSummaryValue(record[key]);
}

export function metricCount(record: Record<string, unknown> | undefined, key: string) {
  const value = record?.[key];
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}
