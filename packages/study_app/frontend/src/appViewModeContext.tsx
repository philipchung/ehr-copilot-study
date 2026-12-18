import { createContext, useContext } from "react";

type AppViewModeNavigationContextValue = {
  clearPendingModeSwitch: () => void;
};

const defaultValue: AppViewModeNavigationContextValue = {
  clearPendingModeSwitch: () => undefined,
};

export const AppViewModeNavigationContext =
  createContext<AppViewModeNavigationContextValue>(defaultValue);

export function useAppViewModeNavigation() {
  return useContext(AppViewModeNavigationContext);
}
