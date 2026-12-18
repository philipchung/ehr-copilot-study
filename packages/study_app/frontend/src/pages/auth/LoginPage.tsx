import { useState } from "react";

import { zodResolver } from "@hookform/resolvers/zod";
import { useNavigate } from "@tanstack/react-router";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { resolveHomePath, saveAppViewMode } from "../../appViewMode";
import { ApiError } from "../../api/client";
import {
  LOGIN_AUTH_ISSUE_QUERY_PARAM,
  resolveLoginAuthIssueMessage,
} from "../../authRedirects";
import { EyeClosedIcon, EyeOpenIcon, MoonIcon, SunIcon } from "../../components/Icons";
import { Modal } from "../../components/common/Modal";
import { StudyBrandLockup } from "../../components/StudyBrand";
import { FieldLabel, PageLayout } from "../../components/common/PageScaffold";
import { useLogin } from "../../hooks/useSession";
import { useNavigationHistory } from "../../navigationHistory";
import { loginPageMetadata } from "../../pageMetadata";
import { ForgotPasswordRequestPanel } from "./ForgotPasswordPage";
import { useThemeMode } from "../../themeMode";

const loginSchema = z.object({
  username: z.string().min(1),
  password: z.string().min(1),
});

function resolveLoginErrorMessage(error: unknown): string {
  if (error instanceof ApiError && error.status === 0) {
    return "The API server is not running or not reachable. Start the backend on port 8740 and try again.";
  }
  if (error instanceof Error) {
    return error.message;
  }
  return "Sign in failed.";
}

export function LoginPage() {
  const page = loginPageMetadata();
  const navigate = useNavigate();
  const navigationHistory = useNavigationHistory();
  const loginMutation = useLogin();
  const themeMode = useThemeMode();
  const [showPassword, setShowPassword] = useState(false);
  const [isForgotPasswordOpen, setIsForgotPasswordOpen] = useState(false);
  const authIssueMessage = resolveLoginAuthIssueMessage(
    typeof window === "undefined"
      ? null
      : new URLSearchParams(window.location.search).get(LOGIN_AUTH_ISSUE_QUERY_PARAM),
  );
  const form = useForm<z.infer<typeof loginSchema>>({
    resolver: zodResolver(loginSchema),
    defaultValues: {
      username: "",
      password: "",
    },
  });

  return (
    <div className="auth-page-frame">
      <PageLayout title={page.title} description={page.description} badge={page.badge} narrow hideHeader>
        <div className="auth-page-stack">
          <section className="auth-brand-splash" aria-label="Study brand">
            <StudyBrandLockup variant="splash" subtitle={"Study Workspace for Case Entry & Evaluation"} />
          </section>
          <form
            className="field-stack"
            onSubmit={form.handleSubmit(async (values) => {
              try {
                const user = await loginMutation.mutateAsync(values);
                const hasAdminRole = user.roles.includes("admin");
                const hasRaterRole = user.roles.includes("rater");
                const nextMode = hasRaterRole ? "rater" : "admin";
                saveAppViewMode(nextMode);
                const homePath = resolveHomePath({
                  roles: user.roles,
                  storedMode: nextMode,
                });
                await navigate({
                  to:
                    user.force_password_reset
                      ? "/change-password"
                      : homePath ?? (hasAdminRole && !hasRaterRole ? "/admin" : "/"),
                  replace: true,
                });
                navigationHistory.resetBaseline();
              } catch {
                return;
              }
            })}
          >
            <label>
              <FieldLabel label="Username or email" />
            </label>
            <input
              data-testid="login-username"
              placeholder="Username or email"
              {...form.register("username")}
            />
            <label>
              <FieldLabel label="Password" />
            </label>
            <div className="password-row">
              <input
                data-testid="login-password"
                placeholder="Password"
                type={showPassword ? "text" : "password"}
                {...form.register("password")}
              />
              <button
                type="button"
                className="icon-button"
                aria-label={showPassword ? "Hide password" : "Show password"}
                onClick={() => setShowPassword((current) => !current)}
              >
                {showPassword ? <EyeClosedIcon /> : <EyeOpenIcon />}
              </button>
            </div>
            {authIssueMessage ? (
              <div className="field-error" role="status">
                {authIssueMessage}
              </div>
            ) : null}
            {loginMutation.isError ? <div>{resolveLoginErrorMessage(loginMutation.error)}</div> : null}
            <button data-testid="login-submit" type="submit" disabled={loginMutation.isPending}>
              {loginMutation.isPending ? "Signing In..." : "Sign In"}
            </button>
            <div className="auth-login-actions-row">
              {themeMode ? (
                <label
                  className="theme-switch auth-theme-switch"
                  title="Toggle between dark and light mode."
                  data-testid="login-theme-switch"
                >
                  <input
                    type="checkbox"
                    checked={themeMode.theme === "dark"}
                    aria-label={themeMode.theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
                    onChange={(event) => themeMode.setTheme(event.target.checked ? "dark" : "light")}
                  />
                  <span className="theme-switch-track" aria-hidden="true">
                    <span className="theme-switch-icon theme-switch-icon-left">
                      <SunIcon />
                    </span>
                    <span className="theme-switch-icon theme-switch-icon-right">
                      <MoonIcon />
                    </span>
                    <span className="theme-switch-thumb">
                      {themeMode.theme === "dark" ? <MoonIcon /> : <SunIcon />}
                    </span>
                  </span>
                  <span>{themeMode.theme === "dark" ? "Dark mode" : "Light mode"}</span>
                </label>
              ) : null}
              <button
                type="button"
                className="auth-login-secondary-button auth-login-forgot-button"
                aria-haspopup="dialog"
                aria-expanded={isForgotPasswordOpen}
                onClick={() => setIsForgotPasswordOpen(true)}
              >
                Forgot Password?
              </button>
            </div>
          </form>
        </div>
      </PageLayout>
      {isForgotPasswordOpen ? (
        <Modal
          title="Forgot Password"
          onClose={() => setIsForgotPasswordOpen(false)}
          panelClassName="modal-panel-medium"
        >
          <ForgotPasswordRequestPanel
            presentation="modal"
            onClose={() => setIsForgotPasswordOpen(false)}
          />
        </Modal>
      ) : null}
    </div>
  );
}
