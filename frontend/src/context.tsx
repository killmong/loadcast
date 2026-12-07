import { createContext, useContext } from "react";
import type { Me, SessionInfo } from "./api";

export type Toast = (message: string, kind?: "ok" | "err") => void;

export type AppCtx = {
  session: SessionInfo;
  me: Me;
  refresh: () => Promise<void>;
  toast: Toast;
};

export const Ctx = createContext<AppCtx | null>(null);

export function useApp() {
  const c = useContext(Ctx);
  if (!c) throw new Error("useApp outside provider");
  return c;
}
