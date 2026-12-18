import { useEffect, useRef } from "react";

import type { ReactNode } from "react";

import type { CompactRailPanels } from "../../../../sidebarShellContext";

export function useWorkflowCompactRailPanels(options: {
  caseInfoPanel: ReactNode;
  caseInfoPanelKey?: string;
  mode: "compact" | "full";
  setCompactRailPanels: (panels: CompactRailPanels) => void;
  timerPanel: ReactNode;
  timerPanelKey?: string;
}) {
  const publishedPanelsRef = useRef<CompactRailPanels>({});
  const publishedPanelKeysRef = useRef<{
    caseInfo: ReactNode | string;
    timer: ReactNode | string;
  } | null>(null);

  useEffect(() => {
    if (options.mode !== "compact") {
      if (!publishedPanelsRef.current.caseInfo && !publishedPanelsRef.current.timer) {
        return;
      }
      publishedPanelsRef.current = {};
      publishedPanelKeysRef.current = null;
      options.setCompactRailPanels({});
    }
  }, [options.mode, options.setCompactRailPanels]);

  useEffect(() => {
    if (options.mode !== "compact") {
      return;
    }
    const nextKeys = {
      caseInfo: options.caseInfoPanelKey ?? options.caseInfoPanel,
      timer: options.timerPanelKey ?? options.timerPanel,
    };
    const publishedPanelKeys = publishedPanelKeysRef.current;
    if (
      publishedPanelKeys &&
      publishedPanelKeys.caseInfo === nextKeys.caseInfo &&
      publishedPanelKeys.timer === nextKeys.timer
    ) {
      return;
    }
    const nextPanels = {
      caseInfo: options.caseInfoPanel,
      timer: options.timerPanel,
    };
    publishedPanelsRef.current = nextPanels;
    publishedPanelKeysRef.current = nextKeys;
    options.setCompactRailPanels(nextPanels);
  }, [
    options.caseInfoPanel,
    options.caseInfoPanelKey,
    options.mode,
    options.setCompactRailPanels,
    options.timerPanel,
    options.timerPanelKey,
  ]);

  useEffect(
    () => () => {
      publishedPanelsRef.current = {};
      publishedPanelKeysRef.current = null;
      options.setCompactRailPanels({});
    },
    [options.setCompactRailPanels],
  );
}
