import { HelpTip } from "../../../components/HelpTip";

export function ReadOnlyTextPanel(props: {
  title: string;
  text: string;
  help?: string;
}) {
  return (
    <div className="page-card field-stack">
      <h3 className="inline-help">
        <span>{props.title}</span>
        {props.help ? <HelpTip text={props.help} /> : null}
      </h3>
      <div className="readonly-block">
        {props.text.trim().length ? props.text : "No content recorded."}
      </div>
    </div>
  );
}
