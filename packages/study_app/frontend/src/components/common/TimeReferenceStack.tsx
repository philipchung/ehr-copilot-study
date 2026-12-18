import { buildTimeReferenceDetails, detectBrowserTimeZone } from "../../pageUtils";

type TimeReferenceKey = "display" | "utc" | "study";

function labelForReference(key: TimeReferenceKey, options?: { displayLabel?: string }) {
  switch (key) {
    case "display":
      return options?.displayLabel ?? "Display Time";
    case "utc":
      return "UTC";
    case "study":
      return "Study Time";
  }
}

export function TimeReferenceStack(props: {
  allowDisclosure?: boolean;
  density?: "compact" | "expanded";
  displayTimeZone?: string | null;
  labelPrefix?: string;
  mode?: "audit" | "study" | "cross_zone" | "input_companion";
  primaryReference?: TimeReferenceKey;
  secondaryReference?: TimeReferenceKey;
  showStudyTime?: boolean;
  studyTimeZone?: string | null;
  timestamp: string | null | undefined;
}) {
  const showStudyTime = props.showStudyTime ?? Boolean(props.studyTimeZone);
  const isInputCompanion = props.mode === "input_companion";
  const details = buildTimeReferenceDetails(props.timestamp, {
    displayTimeZone: isInputCompanion ? detectBrowserTimeZone() : props.displayTimeZone,
    studyTimeZone: showStudyTime ? props.studyTimeZone : null,
  });
  const density = props.density ?? "expanded";
  const labelPrefix = props.labelPrefix ? `${props.labelPrefix} ` : "";
  const displayLabel = isInputCompanion ? "Local" : "Display Time";
  const renderedValues = {
    display: details.display,
    utc: details.utc,
    study: details.study,
  } satisfies Record<TimeReferenceKey, string | null>;
  const availableReferences = (["display", "utc", "study"] as const).filter((key) => {
    if (key === "study") {
      return showStudyTime && Boolean(renderedValues.study);
    }
    return true;
  });

  if (density === "expanded") {
    return (
      <div className="field-stack time-reference-stack">
        {availableReferences.map((key) => (
          <div key={key}>
            <span className="panel-context-label">
              {labelPrefix}
              {labelForReference(key, { displayLabel })}
            </span>
            <div>{renderedValues[key] ?? "—"}</div>
          </div>
        ))}
      </div>
    );
  }

  const defaultPrimaryReference =
    props.mode === "study" && showStudyTime ? "study" : "display";
  const defaultSecondaryReference =
    props.mode === "audit"
      ? "utc"
      : props.mode === "study"
        ? details.displayMatchesStudy
          ? null
          : "display"
        : showStudyTime && !details.displayMatchesStudy
          ? "study"
          : "utc";
  const primaryReference =
    props.primaryReference && availableReferences.includes(props.primaryReference)
      ? props.primaryReference
      : defaultPrimaryReference;
  const secondaryReference =
    props.secondaryReference && availableReferences.includes(props.secondaryReference)
      ? props.secondaryReference
      : defaultSecondaryReference;
  const compactReferences = [primaryReference, secondaryReference].filter(
    (value): value is TimeReferenceKey => Boolean(value),
  );
  const hiddenReferences = availableReferences.filter(
    (key) => !compactReferences.includes(key),
  );

  if (isInputCompanion) {
    if (details.display === "—") {
      return null;
    }
    const showStudyCompanion = Boolean(details.study && !details.displayMatchesStudy);
    const disclosureReferences = availableReferences.filter((key) =>
      showStudyCompanion ? key !== "study" : true,
    );

    if (!showStudyCompanion && !(props.allowDisclosure && disclosureReferences.length)) {
      return null;
    }

    return (
      <div className="field-stack time-reference-stack time-reference-stack-compact">
        {showStudyCompanion ? (
          <div className="time-reference-companion">
            <span className="panel-context-label">
              {labelPrefix}
              Study Time
            </span>
            <div>{details.study}</div>
          </div>
        ) : null}
        {props.allowDisclosure && disclosureReferences.length ? (
          <details className="time-reference-disclosure">
            <summary>All references</summary>
            <dl className="compact-details-list">
              {disclosureReferences.map((key) => (
                <div key={key} className="compact-details-row">
                  <dt>
                    {labelPrefix}
                    {labelForReference(key, { displayLabel })}
                  </dt>
                  <dd>{renderedValues[key] ?? "—"}</dd>
                </div>
              ))}
            </dl>
          </details>
        ) : null}
      </div>
    );
  }

  return (
    <div className="field-stack time-reference-stack time-reference-stack-compact">
      {compactReferences.map((key) => (
        <div key={key}>
          <span className="panel-context-label">
            {labelPrefix}
            {labelForReference(key, { displayLabel })}
          </span>
          <div>{renderedValues[key] ?? "—"}</div>
        </div>
      ))}
      {props.allowDisclosure && hiddenReferences.length ? (
        <details className="time-reference-disclosure">
          <summary>All references</summary>
          <dl className="compact-details-list">
            {availableReferences.map((key) => (
              <div key={key} className="compact-details-row">
                <dt>
                  {labelPrefix}
                  {labelForReference(key, { displayLabel })}
                </dt>
                <dd>{renderedValues[key] ?? "—"}</dd>
              </div>
            ))}
          </dl>
        </details>
      ) : null}
    </div>
  );
}
