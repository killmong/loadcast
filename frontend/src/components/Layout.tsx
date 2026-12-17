// The signed-in screen: a sidebar on the left, a navbar on top, and the page below it.
import { useEffect, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { get, post, type Job } from "../api";
import { useApp } from "../context";
import { resetStores, useJobStore, useUiStore } from "../store";
import ThemeToggle from "./ThemeToggle";
import {
  BanIcon, ChevronIcon, ClockIcon, FileIcon, LogoutIcon, MailIcon, MenuIcon, SendIcon, ShieldIcon, SlidersIcon, TruckIcon,
  UsersIcon,
} from "./Icons";

type Tab = { to: string; label: string; sub: string; Icon: (p: { size?: number }) => ReactNode };

const TABS: Tab[] = [
  { to: "/", label: "Send emails", sub: "Carriers, customers or a follow-up: choose who and what, then preview. Nothing is sent until you confirm.", Icon: SendIcon },
  { to: "/carriers", label: "Carrier list", sub: "The carriers you email, by port and service.", Icon: TruckIcon },
  { to: "/customers", label: "Customer list", sub: "Your customers, in groups you can email one at a time.", Icon: UsersIcon },
  { to: "/templates", label: "Templates & signature", sub: "The emails you send, and the signature under them.", Icon: FileIcon },
  { to: "/history", label: "History", sub: "Every send so far. Follow up on one with a click.", Icon: ClockIcon },
  { to: "/lists", label: "Bounced & do-not-email", sub: "Addresses that are never emailed again.", Icon: BanIcon },
  { to: "/settings", label: "Settings", sub: "Your Gmail, sending limits and account.", Icon: SlidersIcon },
];
const ADMIN_TAB: Tab = { to: "/admin", label: "Users & access", sub: "Who can sign in.", Icon: ShieldIcon };

function useTabs() {
  const { me } = useApp();
  return me.role === "admin" ? [...TABS, ADMIN_TAB] : TABS;
}

export default function Layout({ children }: { children: ReactNode }) {
  const collapsed = useUiStore((s) => s.collapsed);
  const mobileOpen = useUiStore((s) => s.mobileOpen);
  const setMobileOpen = useUiStore((s) => s.setMobileOpen);
  const { pathname } = useLocation();
  useJobWatcher();

  // close the phone menu after choosing a page
  useEffect(() => setMobileOpen(false), [pathname, setMobileOpen]);

  return (
    <div className={"app" + (collapsed ? " collapsed" : "") + (mobileOpen ? " nav-open" : "")}>
      <Sidebar />
      {mobileOpen && <div className="scrim" onClick={() => setMobileOpen(false)} />}
      <div className="app-main">
        <Navbar />
        <main className="content">{children}</main>
      </div>
    </div>
  );
}

// Follows a running send from every page, so the sidebar shows its progress and the Send page finds it again.
function useJobWatcher() {
  const { me, refresh, toast } = useApp();
  const job = useJobStore((s) => s.job);
  const setJob = useJobStore((s) => s.setJob);

  useEffect(() => {
    if (me.running_job && (!job || job.id !== me.running_job.id)) setJob(me.running_job);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [me.running_job?.id]);

  const running = job?.status === "running";
  const jobId = job?.id;
  useEffect(() => {
    if (!running || jobId === undefined) return;
    const t = window.setInterval(async () => {
      try {
        const r = await get<{ job: Job }>("/api/send/job", { job_id: jobId });
        setJob(r.job);
        if (r.job.status !== "running") {
          toast(`Send ${r.job.status === "done" ? "finished" : "stopped"}: ${r.job.sent} sent${r.job.failed ? `, ${r.job.failed} failed` : ""}.`, r.job.failed ? "err" : "ok");
          refresh();
        }
      } catch {
        /* keep trying */
      }
    }, 2000);
    return () => window.clearInterval(t);
  }, [running, jobId, setJob, refresh, toast]);

  // the browser tab shows the progress, so it can be seen from another tab
  const { session } = useApp();
  useEffect(() => {
    if (job && job.status === "running") {
      const pct = job.total ? Math.round(((job.sent + job.failed) / job.total) * 100) : 0;
      document.title = `Sending ${pct}% · ${session.product_name}`;
    } else document.title = session.product_name;
  }, [job, session.product_name]);
}

function Sidebar() {
  const { me, session } = useApp();
  const tabs = useTabs();
  const toggleCollapsed = useUiStore((s) => s.toggleCollapsed);
  const collapsed = useUiStore((s) => s.collapsed);
  const sent = me.sent_today ?? 0;
  const cap = me.daily_cap ?? 0;
  const share = cap ? Math.min(sent / cap, 1) : 0;

  return (
    <aside className="side" aria-label="Main menu">
      <div className="side-brand">
        <span className="logo"><MailIcon size={18} /></span>
        <span className="brand-name">{session.product_name}</span>
      </div>

      <div className="side-links">
        {tabs.map(({ to, label, Icon }) => (
          <NavLink key={to} to={to} end title={collapsed ? label : undefined} className={({ isActive }) => "side-link" + (isActive ? " active" : "")}>
            <Icon />
            <span className="label">{label}</span>
          </NavLink>
        ))}
      </div>

      <SideJob />

      <div className="side-foot">
        <div className="meter-card" title={`Emails sent today: ${sent} of your daily limit of ${cap}`}>
          <div className="top"><span className="label">Sent today</span><b>{sent}<span className="label"> / {cap}</span></b></div>
          <div className={"meter" + (share >= 1 ? " full" : share >= 0.8 ? " high" : "")}><div style={{ width: Math.round(share * 100) + "%" }} /></div>
        </div>
        <div className="side-legal label">
          <a href="/terms">Terms</a> · <a href="/privacy">Privacy</a>
        </div>
        <button type="button" className="side-collapse" onClick={toggleCollapsed} title={collapsed ? "Show the menu" : "Make the menu smaller"} aria-label={collapsed ? "Show the menu" : "Make the menu smaller"}>
          <ChevronIcon />
          <span className="label">Collapse</span>
        </button>
      </div>
    </aside>
  );
}

function SideJob() {
  const job = useJobStore((s) => s.job);
  if (!job || job.status !== "running") return null;
  const done = job.sent + job.failed;
  const pct = job.total ? Math.round((done / job.total) * 100) : 0;
  return (
    <NavLink to="/" className="side-job" title={`Sending: ${done} of ${job.total}`}>
      <div className="top"><span className="dot" /><span className="label">Sending now</span><b className="label">{done}/{job.total}</b></div>
      <div className="mini-bar"><div style={{ width: pct + "%" }} /></div>
    </NavLink>
  );
}

function Navbar() {
  const { me, refresh } = useApp();
  const tabs = useTabs();
  const { pathname } = useLocation();
  const setMobileOpen = useUiStore((s) => s.setMobileOpen);
  const tab = tabs.find((t) => t.to === pathname) || tabs[0];

  const signOut = () => {
    resetStores();
    post("/auth/logout").finally(refresh);
  };

  return (
    <div className="topbar">
      <button type="button" className="icon-btn menu-btn" aria-label="Open the menu" onClick={() => setMobileOpen(true)}>
        <MenuIcon />
      </button>
      <div className="page-title">
        <h1>{tab.label}</h1>
        <p>{tab.sub}</p>
      </div>
      <div className="topbar-right">
        {!me.gmail?.connected && (
          <NavLink to="/settings" className="pill warn">Connect Gmail to send</NavLink>
        )}
        <ThemeToggle />
        <span className="user-chip" title={me.email}>
          {me.picture ? <img src={me.picture} alt="" referrerPolicy="no-referrer" /> : <span className="avatar">{(me.name || me.email).charAt(0).toUpperCase()}</span>}
          <span className="who">
            <b>{me.name || me.email}</b>
            <small>{me.role === "admin" ? "Admin · " : ""}{me.email}</small>
          </span>
        </span>
        <button className="icon-btn" type="button" onClick={signOut} title="Sign out" aria-label="Sign out">
          <LogoutIcon />
        </button>
      </div>
    </div>
  );
}
