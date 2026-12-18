import { useCallback, useMemo, useState } from "react";

import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";

import {
  triggerUserPasswordReset,
  resetUserPassword,
  updateUser,
  type UserSummary,
} from "../../../api/admin";
import { EyeClosedIcon, EyeOpenIcon, XCircleIcon } from "../../../components/Icons";
import { type BreadcrumbItem } from "../../../components/PageNavBar";
import { Modal } from "../../../components/common/Modal";
import { ActionButton, FieldLabel } from "../../../components/common/PageScaffold";
import { useToast } from "../../../components/common/ToastProvider";
import { useHydratedFormState } from "../../../hooks/useHydratedFormState";
import {
  buildEditableUserRowState,
  normalizeEditableUserRowState,
  requirePersistedUserEmail,
  sameEditableUserRowState,
  userResetPasswordSchema,
  type UserResetPasswordFormValues,
} from "./shared";

type AdminUserInspectorPanelProps = {
  user: UserSummary;
  onUserSaved: (user: UserSummary) => void | Promise<void>;
  onClose: () => void;
  breadcrumbs?: BreadcrumbItem[];
};

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Request failed.";
}

export function AdminUserInspectorPanel(props: AdminUserInspectorPanelProps) {
  const toast = useToast();
  const userId = props.user.id;
  const username = props.user.username;
  const onUserSaved = props.onUserSaved;
  const [isResetModalOpen, setIsResetModalOpen] = useState(false);
  const [isTriggerResetModalOpen, setIsTriggerResetModalOpen] = useState(false);
  const [showResetPassword, setShowResetPassword] = useState(false);
  const [isUpdatePending, setIsUpdatePending] = useState(false);
  const [isResetPasswordPending, setIsResetPasswordPending] = useState(false);
  const [resetPasswordError, setResetPasswordError] = useState<string | null>(null);
  const [isTriggerResetPending, setIsTriggerResetPending] = useState(false);
  const [triggerResetError, setTriggerResetError] = useState<string | null>(null);
  const sourceState = useMemo(
    () => buildEditableUserRowState(props.user),
    [
      props.user.active_secondary_review_pool,
      props.user.display_name,
      props.user.email,
      props.user.is_active,
      props.user.roles,
      props.user.weekly_rater_status_email_enabled,
    ],
  );
  const {
    value: editableState,
    setValue: setEditableState,
    isDirty,
    replaceFromSource,
  } = useHydratedFormState(sourceState, {
    isEqual: sameEditableUserRowState,
  });
  const currentState = editableState ?? sourceState;
  const normalizedCurrentState = normalizeEditableUserRowState(currentState);
  const isRater = normalizedCurrentState.roles.includes("rater");
  const trimmedDisplayName = normalizedCurrentState.display_name;
  const trimmedEmail = normalizedCurrentState.email;
  const persistedEmail = requirePersistedUserEmail(props.user).trim();
  const breadcrumbs = props.breadcrumbs ?? [];
  const canTriggerResetLink = props.user.is_active;
  const triggerResetBlockedReason = !props.user.is_active
    ? "Activate and save the account before sending a reset link."
      : null;
  const [saveError, setSaveError] = useState<string | null>(null);
  const resetForm = useForm<UserResetPasswordFormValues>({
    resolver: zodResolver(userResetPasswordSchema),
    defaultValues: {
      new_password: "",
      confirm_password: "",
    },
  });
  const resetPasswordForm = resetForm.reset;

  const clearSaveState = () => {
    if (saveError) {
      setSaveError(null);
    }
  };

  const toggleRole = (role: "rater" | "admin", checked: boolean) => {
    clearSaveState();
    setEditableState((current) => {
      if (!current) {
        return current;
      }
      const nextRoles = new Set(current.roles);
      if (checked) {
        nextRoles.add(role);
      } else {
        nextRoles.delete(role);
      }
      return {
        ...current,
        roles: Array.from(nextRoles),
        active_secondary_review_pool:
          role === "rater" && !checked
            ? false
            : role === "rater" && checked
              ? true
              : current.active_secondary_review_pool,
        weekly_rater_status_email_enabled:
          role === "rater" && !checked
            ? false
            : role === "rater" && checked
              ? true
            : current.weekly_rater_status_email_enabled,
      };
    });
  };

  return (
    <aside className="admin-user-inspector-panel admin-case-inspector-panel page-card">
      <div className="admin-inspector-topbar">
        {breadcrumbs.length ? (
          <div className="admin-inspector-nav">
            <nav className="page-path-bar" aria-label="Path">
              {breadcrumbs.map((crumb, index) => (
                <span key={`${crumb.label}-${index}`}>
                  {index > 0 ? (
                    <span className="page-path-separator" aria-hidden="true">
                      /
                    </span>
                  ) : null}
                  <span
                    className={[
                      "page-path-segment",
                      index === breadcrumbs.length - 1 ? "current" : "",
                    ]
                      .filter(Boolean)
                      .join(" ")}
                    aria-current={index === breadcrumbs.length - 1 ? "page" : undefined}
                    data-testid={`page-path-segment-${index}`}
                  >
                    {crumb.label}
                  </span>
                </span>
              ))}
            </nav>
          </div>
        ) : null}
        <button
          type="button"
          className="panel-close-icon-button"
          aria-label={`Close details for ${props.user.username}`}
          title={`Close details for ${props.user.username}`}
          onClick={props.onClose}
        >
          <XCircleIcon />
        </button>
      </div>
      <div className="admin-user-inspector-header">
        <h2 className="panel-title">User: {props.user.username}</h2>
      </div>
      <div className="field-stack">
        <label className="field-stack">
          <FieldLabel label="Username" help="Stable account identifier used for login." />
          <input value={props.user.username} disabled />
        </label>
        <label className="field-stack">
          <FieldLabel
            label="Email"
            help="Required for reset links and account recovery."
          />
          <input
            aria-label={`Email for ${props.user.username}`}
            className="user-table-display-input"
            value={currentState.email}
            onChange={(event) => {
              clearSaveState();
              setEditableState((current) =>
                current
                  ? {
                      ...current,
                      email: event.target.value,
                    }
                  : current,
              );
            }}
          />
        </label>
        <label className="field-stack">
          <FieldLabel
            label="Display name"
            help="Human-readable name shown in the UI and assignment history."
          />
          <input
            aria-label={`Display name for ${props.user.username}`}
            value={currentState.display_name}
            onChange={(event) => {
              clearSaveState();
              setEditableState((current) =>
                current
                  ? {
                      ...current,
                      display_name: event.target.value,
                    }
                  : current,
              );
            }}
          />
        </label>
        <div>
          <span className="inline-help">
            <span>Active account</span>
          </span>
        </div>
        <div className="user-table-role-grid">
          <label className="user-setting-row user-table-setting-row">
            <input
              type="checkbox"
              aria-label={`Set active state for ${props.user.username}`}
              checked={currentState.is_active}
              onChange={(event) => {
                clearSaveState();
                setEditableState((current) =>
                  current
                    ? {
                        ...current,
                        is_active: event.target.checked,
                      }
                    : current,
                );
              }}
            />
            <span>Active</span>
          </label>
          <label className="user-table-pool-toggle">
            <input
              type="checkbox"
              className="user-table-checkbox"
              aria-label={`Set secondary-review pool eligibility for ${props.user.username}`}
              checked={currentState.active_secondary_review_pool}
              disabled={!isRater}
              onChange={(event) => {
                clearSaveState();
                setEditableState((current) =>
                  current
                    ? {
                        ...current,
                        active_secondary_review_pool: event.target.checked,
                      }
                    : current,
                );
              }}
            />
            <span>
              Secondary review pool{" "}
              {currentState.active_secondary_review_pool ? "Included" : "Excluded"}
              {isRater ? null : " (requires rater role)"}
            </span>
          </label>
          <label className="user-table-pool-toggle">
            <input
              type="checkbox"
              className="user-table-checkbox"
              aria-label={`Set weekly rater status email opt-in for ${props.user.username}`}
              checked={currentState.weekly_rater_status_email_enabled}
              disabled={!isRater}
              onChange={(event) => {
                clearSaveState();
                setEditableState((current) =>
                  current
                    ? {
                        ...current,
                        weekly_rater_status_email_enabled: event.target.checked,
                      }
                    : current,
                );
              }}
            />
            <span>
              Weekly status email{" "}
              {currentState.weekly_rater_status_email_enabled ? "Enabled" : "Disabled"}
              {isRater ? null : " (requires rater role)"}
            </span>
          </label>
          <div className="user-table-role-grid">
            <label className="user-setting-row user-table-setting-row">
              <input
                type="checkbox"
                aria-label={`Grant rater role to ${props.user.username}`}
                checked={currentState.roles.includes("rater")}
                onChange={(event) => toggleRole("rater", event.target.checked)}
              />
              <span>Rater</span>
            </label>
            <label className="user-setting-row user-table-setting-row">
              <input
                type="checkbox"
                aria-label={`Grant admin role to ${props.user.username}`}
                checked={currentState.roles.includes("admin")}
                onChange={(event) => toggleRole("admin", event.target.checked)}
              />
              <span>Admin</span>
            </label>
          </div>
          {normalizedCurrentState.roles.length === 0 ? (
            <p className="field-error">At least one role is required.</p>
          ) : null}
        </div>
        <div className="table-actions user-row-actions">
          <ActionButton
            label={isUpdatePending ? "Saving..." : "Save"}
            help="Apply account, role, and eligibility changes for this user."
            disabled={!isDirty || isUpdatePending}
            testId={`save-user-${props.user.username}`}
            onClick={async () => {
              setSaveError(null);
              if (!trimmedDisplayName) {
                setSaveError("Display name is required.");
                return;
              }
              if (!trimmedEmail) {
                setSaveError("Email is required.");
                return;
              }
              if (normalizedCurrentState.roles.length === 0) {
                setSaveError("At least one role is required.");
                return;
              }
              setIsUpdatePending(true);
              try {
                const updatedUser = await updateUser(userId, {
                  display_name: trimmedDisplayName,
                  email: trimmedEmail,
                  is_active: currentState.is_active,
                  roles: normalizedCurrentState.roles,
                  active_secondary_review_pool:
                    normalizedCurrentState.active_secondary_review_pool,
                  weekly_rater_status_email_enabled:
                    normalizedCurrentState.weekly_rater_status_email_enabled,
                  reason: "admin_edit",
                });
                await onUserSaved(updatedUser);
                replaceFromSource(buildEditableUserRowState(updatedUser));
                setSaveError(null);
                toast.success(`Saved account changes for ${username}.`);
              } catch (error) {
                setSaveError(errorMessage(error));
              } finally {
                setIsUpdatePending(false);
              }
            }}
          />
          <ActionButton
            label="Set temporary password"
            help="Open a dialog to set a temporary password for this user and revoke their active sessions."
            testId={`set-user-temporary-password-${props.user.username}`}
            onClick={() => {
              resetForm.reset();
              setShowResetPassword(false);
              setResetPasswordError(null);
              setIsResetModalOpen(true);
            }}
          />
          <ActionButton
            label="Send reset link"
            help="Send a single-use reset link to this user."
            disabled={!canTriggerResetLink || isTriggerResetPending}
            testId={`send-user-reset-link-${props.user.username}`}
            onClick={() => {
              if (!canTriggerResetLink) {
                return;
              }
              setTriggerResetError(null);
              setIsTriggerResetModalOpen(true);
            }}
          />
        </div>
        {triggerResetBlockedReason ? <p className="field-hint">{triggerResetBlockedReason}</p> : null}
        {saveError ? <div className="field-error user-row-feedback">{saveError}</div> : null}
      </div>
      {isResetModalOpen ? (
        <Modal
          title={`Set temporary password for ${props.user.username}`}
          onClose={() => {
            setIsResetModalOpen(false);
            resetForm.reset();
            setShowResetPassword(false);
            setResetPasswordError(null);
          }}
          panelClassName="modal-panel-medium"
        >
          <form
            className="field-stack"
            onSubmit={resetForm.handleSubmit(async (values) => {
              setResetPasswordError(null);
              setIsResetPasswordPending(true);
              try {
                await resetUserPassword(userId, {
                  reason: "admin_reset",
                  new_password: values.new_password,
                });
                resetPasswordForm();
                setShowResetPassword(false);
                setIsResetModalOpen(false);
                setSaveError(null);
                toast.success(`Temporary password set for ${username}.`);
              } catch (error) {
                setResetPasswordError(errorMessage(error));
              } finally {
                setIsResetPasswordPending(false);
              }
            })}
            >
            <p className="field-hint">
              Set a temporary password for this user. Existing sessions will be revoked immediately, and
              the user will be required to change it on their next sign-in.
            </p>
            <label>
              <FieldLabel
                label="New password"
                help="Enter the temporary password you want this user to use."
              />
            </label>
            <div className="password-row">
              <input
                type={showResetPassword ? "text" : "password"}
                className={resetForm.formState.errors.new_password ? "field-invalid" : ""}
                placeholder="New password"
                {...resetForm.register("new_password")}
              />
              <button
                type="button"
                className="icon-button"
                aria-label={showResetPassword ? "Hide new password" : "Show new password"}
                onClick={() => setShowResetPassword((current) => !current)}
              >
                {showResetPassword ? <EyeClosedIcon /> : <EyeOpenIcon />}
              </button>
            </div>
            {resetForm.formState.errors.new_password?.message ? (
              <div className="field-error">{resetForm.formState.errors.new_password.message}</div>
            ) : null}
            <label>
              <FieldLabel
                label="Confirm new password"
                help="Re-enter the password to confirm it."
              />
            </label>
            <input
              type={showResetPassword ? "text" : "password"}
              className={resetForm.formState.errors.confirm_password ? "field-invalid" : ""}
              placeholder="Confirm new password"
              {...resetForm.register("confirm_password")}
            />
            {resetForm.formState.errors.confirm_password?.message ? (
              <div className="field-error">{resetForm.formState.errors.confirm_password.message}</div>
            ) : null}
            {resetPasswordError ? (
              <div className="field-error">{resetPasswordError}</div>
            ) : null}
            <div className="modal-actions">
              <button
                type="button"
                className="ghost-button"
                onClick={() => {
                  setIsResetModalOpen(false);
                  resetForm.reset();
                  setShowResetPassword(false);
                  setResetPasswordError(null);
                }}
              >
                Cancel
              </button>
              <button
                type="submit"
                className="primary-button"
                disabled={isResetPasswordPending}
              >
                Set temporary password
              </button>
            </div>
          </form>
        </Modal>
      ) : null}
      {isTriggerResetModalOpen ? (
        <Modal
          title={`Send reset link to ${props.user.username}`}
          onClose={() => {
            setIsTriggerResetModalOpen(false);
            setTriggerResetError(null);
          }}
          panelClassName="modal-panel-medium"
        >
          <div className="field-stack">
            <p className="field-hint">
              Send a single-use reset link to {persistedEmail}.
            </p>
            {triggerResetError ? (
              <div className="field-error">{triggerResetError}</div>
            ) : null}
            <div className="modal-actions">
              <button
                type="button"
                className="ghost-button"
                onClick={() => {
                  setIsTriggerResetModalOpen(false);
                  setTriggerResetError(null);
                }}
              >
                Cancel
              </button>
              <button
                type="button"
                className="primary-button"
                disabled={isTriggerResetPending}
                onClick={async () => {
                  setTriggerResetError(null);
                  setIsTriggerResetPending(true);
                  try {
                    await triggerUserPasswordReset(userId);
                    setIsTriggerResetModalOpen(false);
                    toast.success(`Reset link sent to ${username}.`);
                  } catch (error) {
                    setTriggerResetError(errorMessage(error));
                  } finally {
                    setIsTriggerResetPending(false);
                  }
                }}
              >
                Send reset link
              </button>
            </div>
          </div>
        </Modal>
      ) : null}
    </aside>
  );
}
