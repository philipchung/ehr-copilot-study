import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

export type ToastTone = "info" | "success" | "error";

export type ToastInput = {
  message: string;
  tone: ToastTone;
  durationMs?: number;
};

export type ToastOptions = Pick<ToastInput, "durationMs">;

export const TOAST_EXIT_DURATION_MS = 280;

type ToastRecord = ToastInput & {
  id: number;
  isExiting?: boolean;
};

type ToastContextValue = {
  error: (message: string, options?: ToastOptions) => void;
  info: (message: string, options?: ToastOptions) => void;
  show: (input: ToastInput) => void;
  success: (message: string, options?: ToastOptions) => void;
};

const DEFAULT_TOAST_DURATIONS: Record<ToastTone, number> = {
  info: 3600,
  success: 3600,
  error: 6000,
};

const ToastContext = createContext<ToastContextValue | null>(null);

function ToastItem(props: {
  onDismiss: (toastId: number) => void;
  onRemove: (toastId: number) => void;
  toast: ToastRecord;
}) {
  useEffect(() => {
    if (props.toast.isExiting) {
      return undefined;
    }
    const timeoutId = window.setTimeout(
      () => props.onDismiss(props.toast.id),
      props.toast.durationMs ?? DEFAULT_TOAST_DURATIONS[props.toast.tone],
    );
    return () => window.clearTimeout(timeoutId);
  }, [
    props.onDismiss,
    props.toast.durationMs,
    props.toast.id,
    props.toast.isExiting,
    props.toast.tone,
  ]);

  useEffect(() => {
    if (!props.toast.isExiting) {
      return undefined;
    }
    const timeoutId = window.setTimeout(
      () => props.onRemove(props.toast.id),
      TOAST_EXIT_DURATION_MS,
    );
    return () => window.clearTimeout(timeoutId);
  }, [props.onRemove, props.toast.id, props.toast.isExiting]);

  const liveMode = props.toast.tone === "error" ? "assertive" : "polite";

  return (
    <div
      className={`app-toast is-${props.toast.tone}${props.toast.isExiting ? " is-exiting" : ""}`}
      role={props.toast.tone === "error" ? "alert" : "status"}
      aria-atomic="true"
      aria-live={liveMode}
    >
      {props.toast.message}
    </div>
  );
}

export function ToastProvider(props: { children: ReactNode }) {
  const nextToastIdRef = useRef(1);
  const [toasts, setToasts] = useState<ToastRecord[]>([]);

  const dismiss = useCallback((toastId: number) => {
    setToasts((current) =>
      current.map((toast) =>
        toast.id === toastId && !toast.isExiting
          ? { ...toast, isExiting: true }
          : toast,
      ),
    );
  }, []);

  const remove = useCallback((toastId: number) => {
    setToasts((current) => current.filter((toast) => toast.id !== toastId));
  }, []);

  const show = useCallback((input: ToastInput) => {
    const message = input.message.trim();
    if (!message) {
      return;
    }
    const toastId = nextToastIdRef.current;
    nextToastIdRef.current += 1;
    setToasts((current) => [
      {
        ...input,
        message,
        id: toastId,
      },
      ...current,
    ]);
  }, []);

  const contextValue = useMemo<ToastContextValue>(
    () => ({
      show,
      success: (message, options) => show({ message, tone: "success", ...options }),
      info: (message, options) => show({ message, tone: "info", ...options }),
      error: (message, options) => show({ message, tone: "error", ...options }),
    }),
    [show],
  );

  return (
    <ToastContext.Provider value={contextValue}>
      {props.children}
      {toasts.length ? (
        <div className="app-toast-viewport">
          {toasts.map((toast) => (
            <ToastItem key={toast.id} toast={toast} onDismiss={dismiss} onRemove={remove} />
          ))}
        </div>
      ) : null}
    </ToastContext.Provider>
  );
}

export function useToast() {
  const context = useContext(ToastContext);
  if (!context) {
    throw new Error("useToast must be used within a ToastProvider.");
  }
  return context;
}

export function formatActionErrorToast(
  action: string,
  error: unknown,
  fallbackMessage: string,
) {
  if (error instanceof Error && error.message.trim()) {
    return `Failed to ${action}: ${error.message}`;
  }
  return fallbackMessage;
}
