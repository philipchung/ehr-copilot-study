import { useNavigate } from "@tanstack/react-router";

import { loadAppViewMode, resolveHomePath } from "../../appViewMode";
import {
  ErrorState,
  LoadingState,
  PageLayout,
} from "../../components/common/PageScaffold";
import { SessionVerificationErrorState } from "../../components/common/SessionVerificationErrorState";
import { useProtectedPage } from "../../hooks/useProtectedPage";
import { useNavigationHistory } from "../../navigationHistory";
import { changePasswordPageMetadata } from "../../pageMetadata";
import { ChangePasswordForm } from "./ChangePasswordForm";

export function ChangePasswordPage() {
  const page = changePasswordPageMetadata();
  const auth = useProtectedPage();
  const navigate = useNavigate();
  const navigationHistory = useNavigationHistory();

  if (auth.isLoading) {
    return <LoadingState label="account" />;
  }
  if (auth.isError) {
    return <SessionVerificationErrorState onRetry={auth.refetch} />;
  }
  if (!auth.isAuthenticated) {
    return null;
  }
  if (!auth.data) {
    return <ErrorState message="Unable to load the current session." />;
  }

  return (
    <div className="auth-page-frame">
      <PageLayout title={page.title} description={page.description} badge={page.badge} narrow>
        <ChangePasswordForm
          forcePasswordReset={auth.data.force_password_reset}
          onCompleted={async (user) => {
            const homePath = resolveHomePath({
              roles: user.roles,
              storedMode: loadAppViewMode(),
            });
            await navigate({
              to: homePath ?? "/",
              replace: true,
            });
            navigationHistory.resetBaseline();
          }}
        />
      </PageLayout>
    </div>
  );
}
