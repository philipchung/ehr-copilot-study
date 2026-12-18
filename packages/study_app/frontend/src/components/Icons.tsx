type IconProps = {
  className?: string;
};

export function EyeOpenIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.9"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <path d="M2.5 12s3.5-6 9.5-6 9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6Z" />
      <circle cx="12" cy="12" r="3.2" />
      <path d="M6 6.2l-1.2-1.8" />
      <path d="M10 4.4 9.4 2.5" />
      <path d="M14 4.4l.6-1.9" />
      <path d="m18 6.2 1.2-1.8" />
    </svg>
  );
}

export function EyeClosedIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.9"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <path d="M3.2 8.8A13.8 13.8 0 0 0 1.8 12s3.5 6 10.2 6c1.6 0 3-.3 4.3-.8" />
      <path d="M20.8 15.6c.8-1 1.4-2 1.4-2s-3.5-6-10.2-6c-1.7 0-3.3.3-4.7.9" />
      <path d="m2.5 3.5 19 17" />
      <path d="M6 6.2 4.8 4.4" />
      <path d="M10 4.4 9.4 2.5" />
      <path d="m18 6.2 1.2-1.8" />
    </svg>
  );
}

export function SunIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.9"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <circle cx="12" cy="12" r="4.2" />
      <path d="M12 2.5v2.4" />
      <path d="M12 19.1v2.4" />
      <path d="m5.4 5.4 1.7 1.7" />
      <path d="m16.9 16.9 1.7 1.7" />
      <path d="M2.5 12h2.4" />
      <path d="M19.1 12h2.4" />
      <path d="m5.4 18.6 1.7-1.7" />
      <path d="m16.9 7.1 1.7-1.7" />
    </svg>
  );
}

export function MoonIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.9"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <path d="M19.2 14.9A8.5 8.5 0 1 1 9.1 4.8a7.1 7.1 0 1 0 10.1 10.1Z" />
    </svg>
  );
}

export function PlayCircleIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <circle cx="12" cy="12" r="9" />
      <path d="m10 8.8 5.2 3.2L10 15.2Z" fill="currentColor" stroke="none" />
    </svg>
  );
}

export function PauseCircleIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <circle cx="12" cy="12" r="9" />
      <rect x="9" y="8" width="2.4" height="8" rx="1.1" fill="currentColor" stroke="none" />
      <rect x="12.6" y="8" width="2.4" height="8" rx="1.1" fill="currentColor" stroke="none" />
    </svg>
  );
}

export function XCircleIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <circle cx="12" cy="12" r="9" />
      <path d="m8.8 8.8 6.4 6.4" />
      <path d="m15.2 8.8-6.4 6.4" />
    </svg>
  );
}

export function CheckCircleIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <circle cx="12" cy="12" r="9" />
      <path d="m8 12.2 2.6 2.6L16.4 9" />
    </svg>
  );
}

export function ArrowUpRightIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <path d="M7 17 17 7" />
      <path d="M9 7h8v8" />
    </svg>
  );
}

export function FilterIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.9"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <path d="M3.5 5.5h17l-6.6 7v6.2l-3.8-2.5v-3.7Z" />
    </svg>
  );
}

export function NavigationMenuIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.9"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <rect x="4" y="4" width="6" height="6" rx="1.6" />
      <rect x="14" y="4" width="6" height="6" rx="1.6" />
      <rect x="4" y="14" width="6" height="6" rx="1.6" />
      <path d="M14 15.5h6" />
      <path d="M14 19h6" />
    </svg>
  );
}

export function ToolsIcon(props: IconProps) {
  return (
    <svg
      viewBox="2.6 2.6 18.8 18.8"
      fill="currentColor"
      aria-hidden="true"
      className={props.className}
    >
      <path
        fillRule="evenodd"
        d="M18.4 2.5a4.1 4.1 0 0 0-3.7 5.8l-5.2 5.2a4.1 4.1 0 0 0-5.8 3.7l2.8-.9 1.9 1.9-.9 2.8a4.1 4.1 0 0 0 3.7-5.8l5.2-5.2a4.1 4.1 0 0 0 5.8-3.7l-2.8.9-1.9-1.9Z"
        clipRule="evenodd"
      />
      <rect
        x="10.35"
        y="6.1"
        width="3.3"
        height="11.8"
        rx="1.65"
        transform="rotate(45 12 12)"
      />
    </svg>
  );
}

export function CaseInfoIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <rect x="5" y="3.5" width="14" height="17" rx="2.5" />
      <path d="M8.5 8.2h7" />
      <path d="M8.5 11.8h7" />
      <path d="M8.5 15.4h4.5" />
    </svg>
  );
}

export function ClockIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <circle cx="12" cy="12" r="8.5" />
      <path d="M12 7.8v4.8l3.2 1.9" />
    </svg>
  );
}

export function CalendarIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <rect x="4.5" y="5.5" width="15" height="14" rx="2.4" />
      <path d="M8.2 3.8v3.4" />
      <path d="M15.8 3.8v3.4" />
      <path d="M4.5 9.5h15" />
      <path d="M8.2 13h2.1" />
      <path d="M13.7 13h2.1" />
      <path d="M8.2 16h2.1" />
      <path d="M13.7 16h2.1" />
    </svg>
  );
}

export function UserCircleIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <circle cx="12" cy="12" r="8.5" />
      <circle cx="12" cy="9.3" r="2.3" />
      <path d="M7.9 17.1a5.4 5.4 0 0 1 8.2 0" />
    </svg>
  );
}

export function UsersCircleIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="currentColor"
      aria-hidden="true"
      className={props.className}
    >
      <circle cx="8.35" cy="8.35" r="2.05" opacity="0.82" />
      <circle cx="14.55" cy="10.25" r="2.45" />
      <path d="M8.35 11.65c-1.98 0-3.65 1.42-3.97 3.32-.04.24.15.45.4.45h4.9c.16 0 .3-.1.36-.24.24-.71.61-1.37 1.08-1.93-.61-.99-1.7-1.6-2.77-1.6Z" opacity="0.82" />
      <path d="M14.55 14.05c-2.52 0-4.66 1.8-5.05 4.22-.04.27.17.5.44.5h9.22c.27 0 .48-.23.44-.5-.39-2.42-2.53-4.22-5.05-4.22Z" />
    </svg>
  );
}

export function SignOutIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <path d="M9 5.5H6.8A2.3 2.3 0 0 0 4.5 7.8v8.4a2.3 2.3 0 0 0 2.3 2.3H9" />
      <path d="M13.2 8.2 18 12l-4.8 3.8" />
      <path d="M18 12H8.5" />
    </svg>
  );
}


export function ChevronUpIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <path d="m6.5 14.5 5.5-5.5 5.5 5.5" />
    </svg>
  );
}

export function ChevronLeftIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <path d="m14.5 6.5-5.5 5.5 5.5 5.5" />
    </svg>
  );
}

export function ChevronRightIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <path d="m9.5 6.5 5.5 5.5-5.5 5.5" />
    </svg>
  );
}

export function ChevronDownIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <path d="m6.5 9.5 5.5 5.5 5.5-5.5" />
    </svg>
  );
}

export function LockClosedIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <path d="M8 10V7.6a4 4 0 1 1 8 0V10" />
      <rect x="5.5" y="10" width="13" height="10" rx="3" />
      <path d="M12 13.5v3.3" />
    </svg>
  );
}

export function MaximizeIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.3"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <path d="m10.5 13.5-4.5 4.5" />
      <path d="M6 14v4h4" />
      <path d="m13.5 10.5 4.5-4.5" />
      <path d="M14 6h4v4" />
    </svg>
  );
}

export function RestoreSizeIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.3"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={props.className}
    >
      <path d="m18 6-4.5 4.5" />
      <path d="M13.5 6.5v4h4" />
      <path d="m6 18 4.5-4.5" />
      <path d="M6.5 13.5h4v4" />
    </svg>
  );
}
