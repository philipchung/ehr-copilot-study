import { useEffect, useState } from "react";

import { createPortal } from "react-dom";

import { useSidebarShell } from "../sidebarShellContext";

export function SidebarPortal(props: { children: React.ReactNode }) {
  const { mode } = useSidebarShell();
  const [container, setContainer] = useState<HTMLElement | null>(null);

  useEffect(() => {
    setContainer(document.getElementById("sidebar-context-panels"));
    return () => setContainer(null);
  }, [mode]);

  if (!container) {
    return null;
  }

  return createPortal(props.children, container);
}
