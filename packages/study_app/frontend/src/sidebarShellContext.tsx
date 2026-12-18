import { createContext, useContext } from "react";
import type { ReactNode } from "react";

import type { SidebarDisplayMode } from "./sidebarLayout";

export type CompactRailPanels = {
  caseInfo?: ReactNode;
  timer?: ReactNode;
};

type SidebarShellContextValue = {
  mode: SidebarDisplayMode;
  setMode: (mode: SidebarDisplayMode) => void;
  compactRailPanels: CompactRailPanels;
  setCompactRailPanels: (panels: CompactRailPanels) => void;
  compactRailAvailable: boolean;
};

const defaultValue: SidebarShellContextValue = {
  mode: "full",
  setMode: () => undefined,
  compactRailPanels: {},
  setCompactRailPanels: () => undefined,
  compactRailAvailable: false,
};

export const SidebarShellContext =
  createContext<SidebarShellContextValue>(defaultValue);

export function useSidebarShell() {
  return useContext(SidebarShellContext);
}
