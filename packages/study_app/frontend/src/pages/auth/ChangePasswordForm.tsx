import { useState } from "react";

import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { EyeClosedIcon, EyeOpenIcon } from "../../components/Icons";
import { FieldLabel } from "../../components/common/PageScaffold";
import { useToast } from "../../components/common/ToastProvider";
import { useChangePassword } from "../../hooks/useSession";

const changePasswordSchema = z
  .object({
    current_password: z.string().min(1, "Current password is required."),
    new_password: z.string().min(8, "New password must be at least 8 characters."),
    confirm_password: z.string().min(8, "Confirm your new password."),
  })
  .refine((value) => value.new_password === value.confirm_password, {
    message: "Passwords must match.",
    path: ["confirm_password"],
  });

type PasswordChangeResult = {
  roles: Array<"admin" | "rater">;
};

export type ChangePasswordFormProps = {
  forcePasswordReset: boolean;
  onCompleted?: (user: PasswordChangeResult) => Promise<void> | void;
  submitLabel?: string;
};

export function ChangePasswordForm(props: ChangePasswordFormProps) {
  const changePasswordMutation = useChangePassword();
  const toast = useToast();
  const [showPasswords, setShowPasswords] = useState(false);
  const form = useForm<z.infer<typeof changePasswordSchema>>({
    resolver: zodResolver(changePasswordSchema),
    defaultValues: {
      current_password: "",
      new_password: "",
      confirm_password: "",
    },
  });

  return (
    <form
      className="field-stack"
      onSubmit={form.handleSubmit(async (values) => {
        try {
          const user = await changePasswordMutation.mutateAsync({
            currentPassword: values.current_password,
            newPassword: values.new_password,
          });
          toast.success("Password updated.");
          await props.onCompleted?.(user as PasswordChangeResult);
        } catch {
          return;
        }
      })}
    >
      <div className="field-hint">
        {props.forcePasswordReset
          ? "This account must set a new password before accessing the rest of the app."
          : "Use this form to update your study-app password."}
      </div>
      <label>
        <FieldLabel
          label="Current password"
          help="Enter the password you just used to sign in."
        />
      </label>
      <div className="password-row">
        <input
          type={showPasswords ? "text" : "password"}
          className={form.formState.errors.current_password ? "field-invalid" : ""}
          placeholder="Current password"
          {...form.register("current_password")}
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
      {form.formState.errors.current_password?.message ? (
        <div className="field-error">{form.formState.errors.current_password.message}</div>
      ) : null}
      <label>
        <FieldLabel
          label="New password"
          help="Choose a new password with at least 8 characters."
        />
      </label>
      <input
        type={showPasswords ? "text" : "password"}
        className={form.formState.errors.new_password ? "field-invalid" : ""}
        placeholder="New password"
        {...form.register("new_password")}
      />
      {form.formState.errors.new_password?.message ? (
        <div className="field-error">{form.formState.errors.new_password.message}</div>
      ) : null}
      <label>
        <FieldLabel label="Confirm new password" help="Re-enter the new password to confirm it." />
      </label>
      <input
        type={showPasswords ? "text" : "password"}
        className={form.formState.errors.confirm_password ? "field-invalid" : ""}
        placeholder="Confirm new password"
        {...form.register("confirm_password")}
      />
      {form.formState.errors.confirm_password?.message ? (
        <div className="field-error">{form.formState.errors.confirm_password.message}</div>
      ) : null}
      {changePasswordMutation.isError ? (
        <div className="field-error">{(changePasswordMutation.error as Error).message}</div>
      ) : null}
      <button type="submit" disabled={changePasswordMutation.isPending}>
        {changePasswordMutation.isPending ? "Updating..." : (props.submitLabel ?? "Update password")}
      </button>
    </form>
  );
}
