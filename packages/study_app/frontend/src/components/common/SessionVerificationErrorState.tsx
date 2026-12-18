import { useNavigate } from "@tanstack/react-router";

import { useLogout } from "../../hooks/useSession";
import { ErrorState } from "./PageScaffold";

export function SessionVerificationErrorState(props: { onRetry?: () => unknown }) {
  const navigate = useNavigate();
  const logoutMutation = useLogout();

  const handleLogout = async () => {
    try {
      await logoutMutation.mutateAsync();
    } catch {
      // The session verification failure may also prevent the logout request.
    }
    await navigate({ to: "/login", replace: true });
  };

  return (
    <ErrorState
      message="Unable to verify your session."
      onRetry={props.onRetry}
      secondaryAction={{
        label: logoutMutation.isPending ? "Logging Out..." : "Log Out",
        onClick: handleLogout,
        disabled: logoutMutation.isPending,
      }}
    />
  );
}
