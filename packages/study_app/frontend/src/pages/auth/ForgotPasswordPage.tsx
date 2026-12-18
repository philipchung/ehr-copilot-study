import { useState } from "react";

import { zodResolver } from "@hookform/resolvers/zod";
import { Link } from "@tanstack/react-router";
import { useForm } from "react-hook-form";
import { z } from "zod";

import {
  FieldLabel,
  PageLayout,
} from "../../components/common/PageScaffold";
import { useForgotPassword } from "../../hooks/useSession";
import { forgotPasswordPageMetadata } from "../../pageMetadata";

const forgotPasswordSchema = z.object({
  identifier: z.string().trim().min(1, "Username or email is required."),
});

type ForgotPasswordRequestPanelProps = {
  presentation?: "page" | "modal";
  onClose?: () => void;
};

export function ForgotPasswordRequestPanel(props: ForgotPasswordRequestPanelProps) {
  const forgotPasswordMutation = useForgotPassword();
  const [submitted, setSubmitted] = useState(false);
  const form = useForm<z.infer<typeof forgotPasswordSchema>>({
    resolver: zodResolver(forgotPasswordSchema),
    defaultValues: { identifier: "" },
  });
  const isModal = props.presentation === "modal";

  return (
    <div className="field-stack">
      {submitted ? (
        <>
          <div className="field-hint">
            If an active account matches that username or email, a reset link has been sent.
          </div>
          {isModal ? (
            <div className="modal-actions">
              <button type="button" className="primary-button" onClick={() => props.onClose?.()}>
                Close
              </button>
            </div>
          ) : (
            <Link to="/login" className="nav-link">
              Return to login
            </Link>
          )}
        </>
      ) : (
        <form
          className="field-stack"
          onSubmit={form.handleSubmit(async (values) => {
            try {
              await forgotPasswordMutation.mutateAsync({ identifier: values.identifier });
              setSubmitted(true);
            } catch {
              return;
            }
          })}
        >
          <label className="field-stack">
            <FieldLabel
              label="Username or email"
              help="Enter the username or email address tied to your account."
            />
            <input
              className={form.formState.errors.identifier ? "field-invalid" : ""}
              placeholder="Username or email"
              {...form.register("identifier")}
            />
          </label>
          {form.formState.errors.identifier?.message ? (
            <div className="field-error">{form.formState.errors.identifier.message}</div>
          ) : null}
          {forgotPasswordMutation.isError ? (
            <div className="field-error">{(forgotPasswordMutation.error as Error).message}</div>
          ) : null}
          <button type="submit" disabled={forgotPasswordMutation.isPending}>
            {forgotPasswordMutation.isPending ? "Sending..." : "Send reset link"}
          </button>
          {isModal ? (
            <div className="modal-actions">
              <button type="button" className="ghost-button" onClick={() => props.onClose?.()}>
                Cancel
              </button>
            </div>
          ) : (
            <Link to="/login" className="nav-link">
              Back to login
            </Link>
          )}
        </form>
      )}
    </div>
  );
}

export function ForgotPasswordPage() {
  const page = forgotPasswordPageMetadata();

  return (
    <div className="auth-page-frame">
      <PageLayout title={page.title} description={page.description} badge={page.badge} narrow>
        <ForgotPasswordRequestPanel />
      </PageLayout>
    </div>
  );
}
