export type AdminLifecycleChipTone =
  | "locked"
  | "assigned"
  | "unassigned"
  | "not-applicable"
  | "danger";

export type AdminLifecycleChipKind = "primary" | "secondary" | "overlay" | "metadata";

export type AdminLifecycleBadge = {
  label: string;
  tone: AdminLifecycleChipTone;
  kind: AdminLifecycleChipKind;
};

export function AdminLifecycleChip(props: AdminLifecycleBadge) {
  return (
    <span
      className={`assignment-preview-status-badge chip-${props.kind} status-${props.tone}`}
    >
      {props.label}
    </span>
  );
}
