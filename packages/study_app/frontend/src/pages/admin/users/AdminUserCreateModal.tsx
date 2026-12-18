import { useEffect, useRef } from "react";

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { useForm } from "react-hook-form";

import { createUser, type UserSummary } from "../../../api/admin";
import { HelpTip } from "../../../components/HelpTip";
import { EyeClosedIcon, EyeOpenIcon } from "../../../components/Icons";
import { Modal } from "../../../components/common/Modal";
import { FieldLabel } from "../../../components/common/PageScaffold";
import { useToast } from "../../../components/common/ToastProvider";
import {
  userCreateDefaults,
  userCreateSchema,
  type UserCreateFormValues,
  requirePersistedUserEmail,
} from "./shared";

type AdminUserCreateModalProps = {
  isOpen: boolean;
  users: UserSummary[];
  showPassword: boolean;
  onClose: () => void;
  onShowPasswordChange: (value: boolean) => void;
  onUserCreated: (user: UserSummary) => void | Promise<void>;
};

export function AdminUserCreateModal(props: AdminUserCreateModalProps) {
  const toast = useToast();
  const form = useForm<UserCreateFormValues>({
    resolver: zodResolver(userCreateSchema),
    defaultValues: userCreateDefaults,
  });
  const wasOpenRef = useRef(props.isOpen);

  const createMutation = useMutation({
    mutationFn: createUser,
    onSuccess: async (createdUser, variables) => {
      await props.onUserCreated(createdUser);
      form.reset(userCreateDefaults);
      props.onShowPasswordChange(false);
      props.onClose();
      toast.success(`Created user ${variables.username}.`);
    },
  });
  const resetCreateMutation = createMutation.reset;

  useEffect(() => {
    if (props.isOpen) {
      wasOpenRef.current = true;
      return;
    }
    if (!wasOpenRef.current) {
      return;
    }
    wasOpenRef.current = false;
    form.reset(userCreateDefaults);
    resetCreateMutation();
  }, [form, props.isOpen, resetCreateMutation]);

  if (!props.isOpen) {
    return null;
  }

  return (
    <Modal
      title="Add User"
      onClose={props.onClose}
      panelClassName="modal-panel-medium"
    >
      <form
        className="field-stack"
        onSubmit={form.handleSubmit((values) => {
          const username = values.username.trim();
          const email = values.email.trim().toLowerCase();
          const displayName = values.display_name.trim();
          if (props.users.some((user) => user.username.toLowerCase() === username.toLowerCase())) {
            form.setError("username", { message: "Username already exists." });
            return;
          }
          if (
            props.users.some((user) => requirePersistedUserEmail(user).toLowerCase() === email.toLowerCase())
          ) {
            form.setError("email", { message: "Email already exists." });
            return;
          }
          createMutation.mutate({
            ...values,
            username,
            email,
            display_name: displayName,
            roles: ["rater"],
            active_secondary_review_pool: values.active_secondary_review_pool,
            weekly_rater_status_email_enabled:
              values.weekly_rater_status_email_enabled,
          });
        })}
      >
        <p className="field-hint">
          New accounts start with the rater role. Enable admin access from the table after
          creation if needed. The user will be required to change this password on their next
          sign-in.
        </p>
        <label className="field-stack">
          <FieldLabel label="Username" help="Stable account identifier used for login." />
          <input
            className={form.formState.errors.username ? "field-invalid" : ""}
            placeholder="Username"
            {...form.register("username")}
          />
        </label>
        {form.formState.errors.username?.message ? (
          <div className="field-error">{form.formState.errors.username.message}</div>
        ) : null}
        <label className="field-stack">
          <FieldLabel
            label="Email"
            help="Required for reset links and account recovery."
          />
          <input
            className={form.formState.errors.email ? "field-invalid" : ""}
            placeholder="Email"
            {...form.register("email")}
          />
        </label>
        {form.formState.errors.email?.message ? (
          <div className="field-error">{form.formState.errors.email.message}</div>
        ) : null}
        <label className="field-stack">
          <FieldLabel
            label="Display name"
            help="Human-readable name shown in the UI and assignment history."
          />
          <input
            className={form.formState.errors.display_name ? "field-invalid" : ""}
            placeholder="Display name"
            {...form.register("display_name")}
          />
        </label>
        {form.formState.errors.display_name?.message ? (
          <div className="field-error">{form.formState.errors.display_name.message}</div>
        ) : null}
        <div className="field-stack">
          <span className="inline-help">
            <span>Active secondary-review pool</span>
            <HelpTip text="Controls whether this rater can receive new Anes-B/C/D assignments. Participating raters can serve in any secondary review role." />
          </span>
        </div>
        <label className="user-setting-row">
          <input
            type="checkbox"
            checked={form.watch("active_secondary_review_pool")}
            onChange={(event) =>
              form.setValue("active_secondary_review_pool", event.target.checked, {
                shouldDirty: true,
                shouldValidate: true,
              })
            }
          />
          <span>{form.watch("active_secondary_review_pool") ? "Included" : "Excluded"}</span>
        </label>
        <div className="field-stack">
          <span className="inline-help">
            <span>Weekly rater status email</span>
            <HelpTip text="Controls whether this rater receives the weekly pending and completed count email when automated rater status emails are enabled." />
          </span>
        </div>
        <label className="user-setting-row">
          <input
            type="checkbox"
            aria-label="Weekly rater status email"
            checked={form.watch("weekly_rater_status_email_enabled")}
            onChange={(event) =>
              form.setValue("weekly_rater_status_email_enabled", event.target.checked, {
                shouldDirty: true,
                shouldValidate: true,
              })
            }
          />
          <span>
            {form.watch("weekly_rater_status_email_enabled") ? "Enabled" : "Disabled"}
          </span>
        </label>
        <label className="field-stack">
          <FieldLabel
            label="Temporary password"
            help="Initial password for the new account. The user should change it after first login."
          />
        </label>
        <div className="password-row">
          <input
            type={props.showPassword ? "text" : "password"}
            className={form.formState.errors.password ? "field-invalid" : ""}
            placeholder="Temporary password"
            {...form.register("password")}
          />
          <button
            type="button"
            className="icon-button"
            aria-label={props.showPassword ? "Hide temporary password" : "Show temporary password"}
            onClick={() => props.onShowPasswordChange(!props.showPassword)}
          >
            {props.showPassword ? <EyeClosedIcon /> : <EyeOpenIcon />}
          </button>
        </div>
        {form.formState.errors.password?.message ? (
          <div className="field-error">{form.formState.errors.password.message}</div>
        ) : null}
        {createMutation.isError ? (
          <div className="field-error">{(createMutation.error as Error).message}</div>
        ) : null}
        <div className="modal-actions">
          <button type="button" className="ghost-button" onClick={props.onClose}>
            Cancel
          </button>
          <button type="submit" className="primary-button" disabled={createMutation.isPending}>
            Create rater
          </button>
        </div>
      </form>
    </Modal>
  );
}
