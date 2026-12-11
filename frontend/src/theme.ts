// Light / dark / follow the system. The choice is kept in this browser (localStorage).
// public/theme-init.js applies it before the page draws, so there is no flash of the wrong theme.
export type ThemePref = "system" | "light" | "dark";
const KEY = "theme";
const media = window.matchMedia("(prefers-color-scheme: dark)");

export function getPref(): ThemePref {
  const v = localStorage.getItem(KEY);
  return v === "light" || v === "dark" ? v : "system";
}

export function applyTheme(pref: ThemePref = getPref()) {
  const dark = pref === "dark" || (pref === "system" && media.matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
}

export function setPref(pref: ThemePref) {
  if (pref === "system") localStorage.removeItem(KEY);
  else localStorage.setItem(KEY, pref);
  applyTheme(pref);
  window.dispatchEvent(new Event("themechange"));
}

media.addEventListener("change", () => applyTheme());
