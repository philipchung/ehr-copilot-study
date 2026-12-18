import { useEffect, useState } from "react";

import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { validateResetPasswordToken } from "../../api/authSession";
import { EyeClosedIcon, EyeOpenIcon } from "../../components/Icons";
import {
  ErrorState,
  FieldLabel,
  LoadingState,
  PageLayout,
} from "../../components/common/PageScaffold";
import { useResetPasswordWithToken } from "../../hooks/useSession";
import { resetPasswordPageMetadata } from "../../pageMetadata";

const resetPasswordSchema = z
  .object({
    new_password: z.string().min(8, "New password must be at least 8 characters."),
    confirm_password: z.string().min(8, "Confirm your new password."),
  })
  .refine((value) => value.new_password === value.confirm_password, {
    message: "Passwords must match.",
    path: ["confirm_password"],
  });

function extractResetTokenFromHash(hash: string): string | null {
  const normalizedHash = hash.startsWith("#") ? hash.slice(1) : hash;
  if (!normalizedHash) {
    return null;
  }
  const params = new URLSearchParams(normalizedHash);
  const token = (params.get("token") ?? normalizedHash).trim();
  return token || null;
}

export function ResetPasswordPage() {
  const page = resetPasswordPageMetadata();
  const resetPasswordMutation = useResetPasswordWithToken();
  const [didSucceed, setDidSucceed] = useState(false);
  const [showPasswords, setShowPasswords] = useState(false);
  const [token, setToken] = useState<string | null>(() =>
    typeof window === "undefined" ? null : extractResetTokenFromHash(window.location.hash),
  );
  const [tokenVersion, setTokenVersion] = useState(0);
  const form = useForm<z.infer<typeof resetPasswordSchema>>({
    resolver: zodResolver(resetPasswordSchema),
    defaultValues: {
      new_password: "",
      confirm_password: "",
    },
  });
  useEffect(() => {
    if (typeof window === "undefined") {
      return;
    }

    const syncTokenFromHash = () => {
      const nextToken = extractResetTokenFromHash(window.location.hash);
      setToken(nextToken);
      setTokenVersion((current) => current + 1);
      setDidSucceed(false);
      if (window.location.hash) {
        const cleanUrl = `${window.location.pathname}${window.location.search}`;
        window.history.replaceState(window.history.state, document.title, cleanUrl);
      }
    };

    if (window.location.hash) {
      const cleanUrl = `${window.location.pathname}${window.location.search}`;
      window.history.replaceState(window.history.state, document.title, cleanUrl);
    }
    window.addEventListener("hashchange", syncTokenFromHash);
    return () => window.removeEventListener("hashchange", syncTokenFromHash);
  }, []);
  const tokenStatusQuery = useQuery({
    queryKey: ["auth", "reset-password-token", token ?? "missing", tokenVersion],
    queryFn: () => validateResetPasswordToken({ token: token ?? "" }),
    enabled: Boolean(token),
  });

  if (token && tokenStatusQuery.isLoading) {
    return <LoadingState label="password reset link" />;
  }
  if (token && tokenStatusQuery.isError) {
    return (
      <ErrorState
        message="Unable to verify the reset link."
        onRetry={tokenStatusQuery.refetch}
      />
    );
  }

  const tokenIsValid = Boolean(token) && (tokenStatusQuery.data?.valid ?? false);

  return (
    <div className="auth-page-frame">
      <PageLayout title={page.title} description={page.description} badge={page.badge} narrow>
        {didSucceed ? (
          <div className="field-stack">
            <div className="field-hint">Your password has been updated. Use it the next time you sign in.</div>
            <Link to="/login" className="nav-link">
              Return to login
            </Link>
          </div>
        ) : !tokenIsValid ? (
          <div className="field-stack">
            <div className="field-error">Invalid or expired reset link.</div>
            <Link to="/forgot-password" className="nav-link">
              Request a new reset link
            </Link>
          </div>
        ) : (
          <form
            className="field-stack"
            onSubmit={form.handleSubmit(async (values) => {
              try {
                if (!token) {
                  return;
                }
                await resetPasswordMutation.mutateAsync({
                  token,
                  newPassword: values.new_password,
                  confirmPassword: values.confirm_password,
                });
                setDidSucceed(true);
              } catch {
                return;
              }
            })}
          >
            <div className="field-hint">
              Passwords must be at least 8 characters. Previous passwords may be reused.
            </div>
            <label className="field-stack">
              <FieldLabel label="New password" help="Create a new password for your account." />
              <div className="password-row">
                <input
                  type={showPasswords ? "text" : "password"}
                  className={form.formState.errors.new_password ? "field-invalid" : ""}
                  placeholder="New password"
                  {...form.register("new_password")}
                />
                <button
                  type="button"
                  className="icon-button"
                  aria-label={showPasswords ? "Hide passwords" : "Show passwords"}
                  onClick={() => setShowPasswords((current) => !current)}
                >
                  {showPasswords ? <EyeClosedIcon /> : <EyeOpenIcon />}
                </button>
              </div>
            </label>
            {form.formState.errors.new_password?.message ? (
              <div className="field-error">{form.formState.errors.new_password.message}</div>
            ) : null}
            <label className="field-stack">
              <FieldLabel label="Confirm new password" help="Enter the same password again." />
              <input
                type={showPasswords ? "text" : "password"}
                className={form.formState.errors.confirm_password ? "field-invalid" : ""}
                placeholder="Confirm new password"
                {...form.register("confirm_password")}
              />
            </label>
            {form.formState.errors.confirm_password?.message ? (
              <div className="field-error">{form.formState.errors.confirm_password.message}</div>
            ) : null}
            {resetPasswordMutation.isError ? (
              <div className="field-error">{(resetPasswordMutation.error as Error).message}</div>
            ) : null}
            <button type="submit" disabled={resetPasswordMutation.isPending}>
              {resetPasswordMutation.isPending ? "Updating..." : "Set new password"}
            </button>
          </form>
        )}
      </PageLayout>
    </div>
  );
}
