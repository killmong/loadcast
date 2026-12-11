import { useCallback, useEffect, useRef, useState } from "react";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { get, post, setCsrf, type SessionInfo } from "./api";
import { Ctx, useApp, type Toast } from "./context";
import AdminPage from "./pages/Admin";
import CarriersPage from "./pages/Carriers";
import HistoryPage from "./pages/History";
import ListsPage from "./pages/Lists";
import SendPage from "./pages/Send";
import SettingsPage from "./pages/Settings";
import SignInPage from "./pages/SignIn";
import TeamPage from "./pages/Team";
import ThemeToggle from "./components/ThemeToggle";
import TemplatesPage from "./pages/Templates";
import WaitingPage from "./pages/Waiting";
import ResetPasswordPage from "./pages/ResetPassword";

export default function App() {
  const [session, setSession] = useState<SessionInfo | null>(null);
  const [loadError, setLoadError] = useState("");
  const [toastMsg, setToastMsg] = useState<{ text: string; kind: string } | null>(null);
  const timer = useRef<number>(undefined);

  const refresh = useCallback(async () => {
    try {
      const s = await get<SessionInfo>("/api/session");
      setCsrf(s.csrf);
      document.title = s.product_name;
      setSession(s);
      setLoadError("");
    } catch (e) {
      setLoadError((e as Error).message);
    }
  }, []);

  useEffect(() => {
    refresh();
    const onOut = () => refresh();
    window.addEventListener("signed-out", onOut);
    return () => window.removeEventListener("signed-out", onOut);
  }, [refresh]);

  const toast: Toast = useCallback((text, kind = "ok") => {
    setToastMsg({ text, kind });
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setToastMsg(null), kind === "err" ? 8000 : 4000);
  }, []);

  if (!session) {
    return (
      <main>
        <div className="card">{loadError ? <div className="notice err">{loadError}</div> : "Loading…"}</div>
      </main>
    );
  }

  const me = session.user;
  let body;
  if (window.location.pathname === "/reset-password") body = <ResetPasswordPage productName={session.product_name} />;
  else if (!me) body = <SignInPage session={session} />;
  else if (me.status !== "active") body = <WaitingPage me={me} refresh={refresh} />;
  else
    body = (
      <Ctx.Provider value={{ session, me, refresh, toast }}>
        <Shell />
      </Ctx.Provider>
    );

  return (
    <>
      {body}
      {toastMsg && (
        <div id="toast" className={toastMsg.kind === "err" ? "err" : ""} role="status" onClick={() => setToastMsg(null)}>
          {toastMsg.text}
        </div>
      )}
    </>
  );

}

function Shell() {
  const { me: m, session } = useApp();
  const tabs: [string, string][] = [
    ["/", "Send emails"],
    ["/carriers", "Carrier list"],
    ["/templates", "Templates & signature"],
    ["/history", "History"],
    ["/lists", "Bounced & do-not-email"],
    ["/team", session.public ? "Team & billing" : "Company"],
    ["/settings", "Settings"],
  ];
  if (m.role === "admin") tabs.push(["/admin", "Users & access"]);
  const capLeft = (m.daily_cap ?? 0) - (m.sent_today ?? 0);
  return (
    <>
      <header>
        <div className="bar">
          <div className="brand">{session.product_name}</div>
          {session.public && m.org && (
            <NavLink to="/team" className={"pill" + (m.org.plan === "free" ? " warn" : " ok")}>
              {m.org.plan_name} plan{m.org.plan === "free" && m.org.can_manage ? " · Upgrade" : ""}
            </NavLink>
          )}
          {!m.gmail?.connected ? (
            <NavLink to="/settings" className="pill warn">
              Connect Gmail to send
            </NavLink>
          ) : (
            <span className={"pill" + (capLeft > 0 ? " ok" : "")}>
              Today: {m.sent_today} of {m.daily_cap} sent
            </span>
          )}
          <UserMenu />
        </div>
        <nav>
          {tabs.map(([to, label]) => (
            <NavLink key={to} to={to} end className={({ isActive }) => (isActive ? "active" : "")}>
              {label}
            </NavLink>
          ))}
        </nav>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<SendPage />} />
          <Route path="/carriers" element={<CarriersPage />} />
          <Route path="/templates" element={<TemplatesPage />} />
          <Route path="/history" element={<HistoryPage />} />
          <Route path="/lists" element={<ListsPage />} />
          <Route path="/team" element={<TeamPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          {m.role === "admin" && <Route path="/admin" element={<AdminPage />} />}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
      <SiteFooter />
    </>
  );
}

export function SiteFooter() {
  return (
    <footer className="site-footer">
      <a href="/terms">Terms</a> · <a href="/privacy">Privacy</a>
    </footer>
  );
}

function UserMenu() {
  const { me: m, refresh } = useApp();
  return (
    <span className="user-menu">
      <ThemeToggle />
      <span className="pill" title={m.email}>
        {m.picture ? <img src={m.picture} alt="" referrerPolicy="no-referrer" /> : null}
        {m.name || m.email}
        {m.role === "admin" && <span className="tag">admin</span>}
      </span>
      <button className="btn small" type="button" onClick={() => post("/auth/logout").finally(refresh)}>
        Sign out
      </button>
    </span>
  );
}
