import { useEffect, useState } from "react";
import { getPref, setPref, type ThemePref } from "../theme";

const NEXT: Record<ThemePref, ThemePref> = { system: "light", light: "dark", dark: "system" };
const ICON: Record<ThemePref, string> = { system: "◐", light: "☀", dark: "☾" };
const LABEL: Record<ThemePref, string> = { system: "Theme: follows your device", light: "Theme: light", dark: "Theme: dark" };

export function useThemePref(): [ThemePref, (p: ThemePref) => void] {
  const [pref, set] = useState<ThemePref>(getPref());
  useEffect(() => {
    const on = () => set(getPref());
    window.addEventListener("themechange", on);
    return () => window.removeEventListener("themechange", on);
  }, []);
  return [pref, setPref];
}

/** Small button that cycles device → light → dark. */
export default function ThemeToggle({ className = "theme-btn" }: { className?: string }) {
  const [pref, change] = useThemePref();
  return (
    <button type="button" className={className} title={LABEL[pref] + " (click to change)"} aria-label={LABEL[pref]}
      onClick={() => change(NEXT[pref])}>
      {ICON[pref]}
    </button>
  );
}

/** Three-way choice, for the Settings page. */
export function ThemeChoice() {
  const [pref, change] = useThemePref();
  const opts: [ThemePref, string][] = [["system", "Same as device"], ["light", "Light"], ["dark", "Dark"]];
  return (
    <div className="theme-choice" role="group" aria-label="Theme">
      {opts.map(([v, l]) => (
        <button key={v} type="button" className={pref === v ? "on" : ""} aria-pressed={pref === v} onClick={() => change(v)}>{l}</button>
      ))}
    </div>
  );
}
