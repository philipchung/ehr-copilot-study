import { createContext, type ReactNode, useContext } from "react";

import {
  useConnectivityQuality,
  type ConnectivityQualityState,
  type UseConnectivityQualityOptions,
} from "./hooks/useConnectivityQuality";

const ConnectivityContext = createContext<ConnectivityQualityState | null>(null);

function MeasuredConnectivityProvider(props: {
  children: ReactNode;
  options?: UseConnectivityQualityOptions;
}) {
  const connectivity = useConnectivityQuality(props.options);

  return (
    <ConnectivityContext.Provider value={connectivity}>
      {props.children}
    </ConnectivityContext.Provider>
  );
}

export function ConnectivityProvider(props: {
  children: ReactNode;
  options?: UseConnectivityQualityOptions;
  value?: ConnectivityQualityState;
}) {
  if (props.value) {
    return (
      <ConnectivityContext.Provider value={props.value}>
        {props.children}
      </ConnectivityContext.Provider>
    );
  }

  return (
    <MeasuredConnectivityProvider options={props.options}>
      {props.children}
    </MeasuredConnectivityProvider>
  );
}

export function useConnectivity(): ConnectivityQualityState {
  const connectivity = useContext(ConnectivityContext);
  if (!connectivity) {
    throw new Error("useConnectivity must be used within a ConnectivityProvider.");
  }
  return connectivity;
}
