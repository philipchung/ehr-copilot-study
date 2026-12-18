import { createContext, useContext } from "react";
import type { Dispatch, SetStateAction } from "react";

export type ThemeMode = "dark" | "light";

export type ThemeModeContextValue = {
  theme: ThemeMode;
  setTheme: Dispatch<SetStateAction<ThemeMode>>;
  toggleTheme: () => void;
};

export const ThemeModeContext = createContext<ThemeModeContextValue | null>(null);

export function useThemeMode() {
  return useContext(ThemeModeContext);
}
