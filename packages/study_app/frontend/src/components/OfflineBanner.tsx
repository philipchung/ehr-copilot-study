import { useConnectivity } from "../connectivityContext";

export function OfflineBanner() {
  const connectivity = useConnectivity();

  if (connectivity.quality !== "offline" && connectivity.quality !== "server_unreachable") {
    return null;
  }
  return (
    <div
      className={`offline-banner is-${connectivity.quality.replace(/_/g, "-")}`}
      data-testid="workflow-offline-strip"
    >
      {connectivity.label}. {connectivity.description}
    </div>
  );
}
