import type { PropsWithChildren, ReactNode } from "react";

type ActionButtonProps = {
  disabled?: boolean;
  label: string;
  onClick?: () => void | Promise<void>;
  testId?: string;
};

type ErrorStateProps = {
  message: string;
  onRetry?: () => unknown;
  retryLabel?: string;
};

type FieldLabelProps = {
  help?: string;
  label: ReactNode;
};

type LoadingStateProps = {
  label?: string;
};

type PageLayoutProps = PropsWithChildren<{
  title: string;
}>;

export function createPageScaffoldMock() {
  return {
    ActionButton: (props: ActionButtonProps) => (
      <button
        type="button"
        data-testid={props.testId}
        disabled={props.disabled}
        onClick={() => void props.onClick?.()}
      >
        {props.label}
      </button>
    ),
    ErrorState: (props: ErrorStateProps) => (
      <div>
        <div>{props.message}</div>
        {props.onRetry ? (
          <button type="button" onClick={() => void props.onRetry?.()}>
            {props.retryLabel ?? "Retry"}
          </button>
        ) : null}
      </div>
    ),
    FieldLabel: (props: FieldLabelProps) => (
      <div>
        <span>{props.label}</span>
        {props.help ? <span>{props.help}</span> : null}
      </div>
    ),
    InlineHelpLabel: (props: { label: ReactNode }) => <>{props.label}</>,
    LoadingState: (props: LoadingStateProps) => (
      <div>Loading {props.label ?? "..."}</div>
    ),
    PageLayout: (props: PageLayoutProps) => (
      <section>
        <h1>{props.title}</h1>
        {props.children}
      </section>
    ),
    PageScaffold: ({ children }: PropsWithChildren) => <>{children}</>,
  };
}

export function createToastProviderMock() {
  const toast = {
    error: () => undefined,
    info: () => undefined,
    success: () => undefined,
    warning: () => undefined,
  };

  return {
    ToastProvider: ({ children }: PropsWithChildren) => <>{children}</>,
    useToast: () => toast,
  };
}

export function createModalMock() {
  return {
    Modal: (props: { children?: ReactNode; isOpen?: boolean }) =>
      props.isOpen === false ? null : <>{props.children}</>,
  };
}

export function createPageNavBarMock() {
  return {
    PageNavBar: () => <div data-testid="page-nav-bar" />,
  };
}
