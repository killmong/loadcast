import { useCallback, useEffect, useRef, useState } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { get, setCsrf, type SessionInfo } from "./api";
import { Ctx, useApp, type Toast } from "./context";
import AdminPage from "./pages/Admin";
import CarriersPage from "./pages/Carriers";
import CustomersPage from "./pages/Customers";
import HistoryPage from "./pages/History";
import ListsPage from "./pages/Lists";
import SendPage from "./pages/Send";
import SettingsPage from "./pages/Settings";
import SignInPage from "./pages/SignIn";
import Layout from "./components/Layout";
import { bindStoresTo } from "./store";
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
  else {
    bindStoresTo(me.email); // page data saved in this tab belongs to whoever is signed in
    body = (
      <Ctx.Provider value={{ session, me, refresh, toast }}>
        <Shell />
      </Ctx.Provider>
    );
  }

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
  const { me: m } = useApp();
  return (
    <Layout>
      <Routes>
        <Route path="/" element={<SendPage />} />
        <Route path="/carriers" element={<CarriersPage />} />
        <Route path="/customers" element={<CustomersPage />} />
        <Route path="/templates" element={<TemplatesPage />} />
        <Route path="/history" element={<HistoryPage />} />
        <Route path="/lists" element={<ListsPage />} />
        <Route path="/team" element={<Navigate to="/settings" replace />} />
        <Route path="/settings" element={<SettingsPage />} />
        {m.role === "admin" && <Route path="/admin" element={<AdminPage />} />}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Layout>
  );
}

export function SiteFooter() {
  return (
    <footer className="site-footer">
      <a href="/terms">Terms</a> · <a href="/privacy">Privacy</a>
    </footer>
  );
}
