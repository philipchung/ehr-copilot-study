import studyIconUrl from "../assets/brand/study-icon.svg";
import studyLogoDarkUrl from "../assets/brand/study-logo-dark.svg";
import studyLogoLightUrl from "../assets/brand/study-logo-light.svg";

type StudyBrandVariant = "sidebar" | "splash";

function buildClassName(...parts: Array<string | false | null | undefined>) {
  return parts.filter(Boolean).join(" ");
}

export function StudyBrandMark(props: {
  className?: string;
  alt?: string;
}) {
  return <img className={props.className} src={studyIconUrl} alt={props.alt ?? "ChatEHR Pre-op study icon"} />;
}

export function StudyBrandLockup(props: {
  className?: string;
  variant?: StudyBrandVariant;
  subtitle?: string;
}) {
  const variant = props.variant ?? "sidebar";

  return (
    <div className={buildClassName("study-brand", `study-brand--${variant}`, props.className)}>
      <span className="study-brand-logo-stack" role="img" aria-label="ChatEHR Pre-op">
        <img
          className="study-brand-logo-image study-brand-logo-image--dark"
          src={studyLogoDarkUrl}
          alt=""
          aria-hidden="true"
        />
        <img
          className="study-brand-logo-image study-brand-logo-image--light"
          src={studyLogoLightUrl}
          alt=""
          aria-hidden="true"
        />
      </span>
      {props.subtitle ? <p className="study-brand-subtitle">{props.subtitle}</p> : null}
    </div>
  );
}
