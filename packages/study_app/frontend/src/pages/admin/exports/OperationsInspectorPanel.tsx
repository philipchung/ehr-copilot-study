import { type ReactNode } from "react";

import { type OperationsFeedItem } from "../../../api/admin";
import { XCircleIcon } from "../../../components/Icons";
import { type BreadcrumbItem, PageNavBar } from "../../../components/PageNavBar";
import { TimeReferenceStack } from "../../../components/common/TimeReferenceStack";
import { formatDateTimeLabel, formatFileSize } from "../../../pageUtils";
import {
  artifactLocalTimeLabel,
  describeOperationsOutput,
  humanizeOperationsOutputType,
  humanizeOperationsJobType,
  humanizeOperationsStatus,
} from "./operationsDisplay";

function InspectorField(props: { label: string; value: ReactNode }) {
  return (
    <div className="field-stack">
      <span className="panel-context-label">{props.label}</span>
      <div>{props.value}</div>
    </div>
  );
}

function ArtifactPathField(props: {
  artifactPath: string | null | undefined;
  studyTimeZone: string;
}) {
  if (!props.artifactPath) {
    return <>—</>;
  }
  const localTimeLabel = artifactLocalTimeLabel(props.artifactPath, props.studyTimeZone);
  return (
    <div className="field-stack">
      <div>{props.artifactPath}</div>
      {localTimeLabel ? (
        <span className="panel-context-label">
          {`Artifact time (${props.studyTimeZone}): ${localTimeLabel}`}
        </span>
      ) : null}
    </div>
  );
}

export function OperationsInspectorPanel(props: {
  breadcrumbs: BreadcrumbItem[];
  displayTimeZone: string;
  onClose: () => void;
  row: OperationsFeedItem;
  studyTimezone: string;
}) {
  return (
    <aside className="page-card admin-case-inspector-panel">
      <div className="admin-inspector-topbar">
        {props.breadcrumbs.length ? (
          <div className="admin-inspector-nav">
            <PageNavBar breadcrumbs={props.breadcrumbs} />
          </div>
        ) : null}
        <button
          type="button"
          className="panel-close-icon-button"
          aria-label={`Close details for ${humanizeOperationsJobType(props.row)}`}
          title={`Close details for ${humanizeOperationsJobType(props.row)}`}
          onClick={props.onClose}
        >
          <XCircleIcon />
        </button>
      </div>
      <div className="field-stack">
        <div className="field-stack">
          <h2 className="panel-title">
            Job: {humanizeOperationsJobType(props.row)}
          </h2>
          <span className="panel-context-label">
            {formatDateTimeLabel(props.row.occurred_at)}
          </span>
          {props.row.is_legacy ? <span className="panel-context-label">Legacy record</span> : null}
        </div>
        <div className="field-stack">
          <strong>Run details</strong>
          <InspectorField label="Status" value={humanizeOperationsStatus(props.row)} />
          <InspectorField
            label="Scheduled"
            value={
              <TimeReferenceStack
                allowDisclosure
                density="compact"
                displayTimeZone={props.displayTimeZone}
                mode="study"
                studyTimeZone={props.studyTimezone}
                timestamp={props.row.scheduled_at}
              />
            }
          />
          <InspectorField
            label="Started"
            value={
              <TimeReferenceStack
                allowDisclosure
                density="compact"
                displayTimeZone={props.displayTimeZone}
                mode="audit"
                studyTimeZone={props.studyTimezone}
                timestamp={props.row.started_at}
              />
            }
          />
          <InspectorField
            label="Finished"
            value={
              <TimeReferenceStack
                allowDisclosure
                density="compact"
                displayTimeZone={props.displayTimeZone}
                mode="audit"
                studyTimeZone={props.studyTimezone}
                timestamp={props.row.finished_at}
              />
            }
          />
          <InspectorField label="Source" value={props.row.source ?? "—"} />
          <InspectorField label="Error" value={props.row.error_text ?? "—"} />
        </div>
        <div className="field-stack">
          <strong>Request / context</strong>
          <InspectorField
            label="Payload JSON"
            value={
              props.row.payload_json ? (
                <pre className="operations-inspector-json">
                  {JSON.stringify(props.row.payload_json, null, 2)}
                </pre>
              ) : (
                "—"
              )
            }
          />
        </div>
        <div className="field-stack">
          <strong>Output details</strong>
          <InspectorField label="Output count" value={props.row.output_count} />
          <InspectorField label="Summary" value={props.row.output_summary ?? "—"} />
          {props.row.outputs.length ? (
            props.row.outputs.map((output, index) => (
              <div key={output.id} className="field-stack">
                <span className="panel-context-label">{`Output ${index + 1}`}</span>
                <InspectorField label="Type" value={humanizeOperationsOutputType(output)} />
                <InspectorField label="Label" value={describeOperationsOutput(output)} />
                <InspectorField label="Status" value={humanizeOperationsStatus(output)} />
                <InspectorField
                  label="Artifact path"
                  value={
                    <ArtifactPathField
                      artifactPath={output.artifact_path}
                      studyTimeZone={props.studyTimezone}
                    />
                  }
                />
                <InspectorField label="Size" value={formatFileSize(output.size_bytes)} />
                <InspectorField label="Content hash" value={output.content_hash ?? "—"} />
                <InspectorField label="Previous output" value={output.previous_output_id ?? "—"} />
              </div>
            ))
          ) : (
            <span className="panel-context-label">No outputs were recorded for this job.</span>
          )}
        </div>
      </div>
    </aside>
  );
}
