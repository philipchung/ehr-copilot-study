import { useCallback, useEffect, useState } from "react";

import { localBrowserStorage } from "../browserStorage";
import type { ThemeMode } from "../themeMode";

export function useThemeState() {
  const [theme, setTheme] = useState<ThemeMode>(() => {
    if (typeof window === "undefined") {
      return "dark";
    }
    return localBrowserStorage.getString("study-app-theme") === "light" ? "light" : "dark";
  });

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localBrowserStorage.setString("study-app-theme", theme);
  }, [theme]);

  const toggleTheme = useCallback(() => {
    setTheme((current) => (current === "dark" ? "light" : "dark"));
  }, []);

  return {
    theme,
    setTheme,
    toggleTheme,
  };
}
