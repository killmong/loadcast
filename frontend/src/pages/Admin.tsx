import { useEffect, useState } from "react";
import { del, get, post, fmtDate } from "../api";
import { useApp } from "../context";
import { useAdminStore } from "../store";

type U = {
  id: number; email: string; name: string; role: string; status: string; how: string; request_note: string;
  created_at: string; last_login_at: string | null; decided_by: string; gmail: boolean; carriers: number; sent: number;
  last_sent: string | null; fixed_admin: boolean; team: string; team_role: string; plan: string;
  has_password: boolean; reset_requested_at: string | null;
};
type Invite = { email: string; invited_by: string; note: string; created_at: string; used_at: string | null };
type Data = { users: U[]; invites: Invite[]; domains: string[]; me: string; reset_sender: string };
type Event = { at: string; actor: string; action: string; target: string; detail: string };

const HOW: Record<string, string> = { domain: "company domain", invite: "invited", request: "asked for access", admin: "admin list", signup: "signed up", password: "email & password" };

export default function AdminPage() {
  const { toast } = useApp();
  const [data, setData] = useState<Data | null>(null);
  // the invite form is kept while you visit other pages
  const { emails, note, set: setForm } = useAdminStore();
  const setEmails = (emails: string) => setForm({ emails });
  const setNote = (note: string) => setForm({ note });
  const [events, setEvents] = useState<Event[] | null>(null);

  const load = () => get<Data>("/api/admin/users").then(setData).catch((e) => toast(e.message, "err"));
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const act = (u: U, action: string, confirmText?: string) => {
    if (confirmText && !window.confirm(confirmText)) return;
    post(`/api/admin/users/${u.id}`, { action }).then(() => { toast("Done."); load(); }).catch((e) => toast(e.message, "err"));
  };

  const resetLink = (u: U) => {
    if (!window.confirm(`Make a new password reset link for ${u.email}? Any earlier link stops working.`)) return;
    post<{ link: string }>(`/api/admin/users/${u.id}/reset-link`)
      .then((r) => {
        navigator.clipboard?.writeText(r.link).catch(() => undefined);
        window.prompt(`Send this link to ${u.email} yourself. It works once, for 24 hours. (Copied to the clipboard.)`, r.link);
        load();
      })
      .catch((e) => toast(e.message, "err"));
  };
  const resetBits = (u: U) =>
    u.has_password && (
      <>
        <button className="btn small" type="button" onClick={() => resetLink(u)}>Reset link</button>{" "}
      </>
    );
  const resetTag = (u: U) =>
    u.reset_requested_at && <span className="tag" title={fmtDate(u.reset_requested_at)}>asked for a password reset</span>;

  if (!data) return <div className="card">Loading…</div>;
  const pending = data.users.filter((u) => u.status === "pending");
  const others = data.users.filter((u) => u.status !== "pending");

  return (
    <>
      <div className="card">
        <h2>Who can get in</h2>
        <ul className="hint" style={{ marginTop: 0 }}>
          <li>Google Workspace accounts at {data.domains.map((d) => <b key={d}>@{d} </b>)} get in straight away.</li>
          <li>Invited addresses get in straight away when they sign in with that Google account.</li>
          <li>Anyone else who signs in waits below until you approve them.</li>
          <li>People who sign up with an email and password always wait below, even with a company address, because nobody has checked the address is theirs.</li>
          <li>
            Forgotten passwords:{" "}
            {data.reset_sender
              ? <>reset links are emailed from <b>{data.reset_sender}</b>'s Gmail.</>
              : <>no admin listed in ADMIN_EMAILS has connected Gmail, so reset links are not emailed. Use “Reset link” next to the person and send it yourself.</>}
          </li>
        </ul>
      </div>

      <div className="card">
        <h2>Waiting for approval ({pending.length})</h2>
        {pending.length > 0 && (
          <p className="hint" style={{ marginTop: 0 }}>
            Before you approve someone, add their address as a test user in Google Cloud Console (Google Auth Platform → Audience → Test users),
            or they will not be able to sign in with Google or connect Gmail while the app is in testing.
          </p>
        )}
        {pending.length === 0 ? <div className="empty">Nobody is waiting.</div> : (
          <div className="tablewrap">
            <table>
              <thead><tr><th>Who</th><th>Their note</th><th>Asked</th><th></th></tr></thead>
              <tbody>
                {pending.map((u) => (
                  <tr key={u.id}>
                    <td><b>{u.email}</b> {resetTag(u)}<div className="hint">{[u.name, HOW[u.how] || u.how].filter(Boolean).join(" · ")}</div></td>
                    <td>{u.request_note || <span className="muted">No note</span>}</td>
                    <td className="nowrap">{fmtDate(u.created_at)}</td>
                    <td className="right nowrap">
                      {resetBits(u)}
                      <button className="btn small primary" type="button" onClick={() => act(u, "approve")}>Approve</button>{" "}
                      <button className="btn small" type="button" onClick={() => act(u, "reject", `Reject ${u.email}?`)}>Reject</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="card">
        <h2>Invite people from outside {data.domains.join(", ")}</h2>
        <div className="row">
          <label className="field grow" style={{ flexBasis: 360 }}>
            <span>Email addresses</span>
            <textarea style={{ minHeight: 70, fontFamily: "inherit" }} value={emails} onChange={(e) => setEmails(e.target.value)} placeholder="jane@partner.com, joe@broker.com" />
            <p className="hint">They must sign in with a Google account using exactly this address. If they already asked for access, inviting them approves them.</p>
          </label>
          <label className="field grow">
            <span>Note (optional, for admins)</span>
            <input type="text" maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. ABC Logistics partner" />
          </label>
        </div>
        <button className="btn primary" type="button" disabled={!emails.trim()} onClick={() =>
          post("/api/admin/invites", { emails, note }).then((r) => {
            toast(`Invited ${r.added.length} address(es)` + (r.approved.length ? `, approved ${r.approved.length} who were waiting.` : "."));
            setEmails(""); setNote(""); load();
          }).catch((e) => toast(e.message, "err"))
        }>Invite</button>
        {data.invites.length > 0 && (
          <div className="tablewrap">
            <table>
              <thead><tr><th>Address</th><th>Note</th><th>Invited by</th><th>Signed in</th><th></th></tr></thead>
              <tbody>
                {data.invites.map((i) => (
                  <tr key={i.email}>
                    <td>{i.email}</td>
                    <td>{i.note}</td>
                    <td className="nowrap">{i.invited_by}<div className="hint">{fmtDate(i.created_at, false)}</div></td>
                    <td className="nowrap">{i.used_at ? fmtDate(i.used_at, false) : <span className="muted">not yet</span>}</td>
                    <td className="right">
                      <button className="btn small" type="button" title="Withdraw the invitation (an existing account is not changed)" onClick={() =>
                        post("/api/admin/invites/remove", { email: i.email }).then(load).catch((e) => toast(e.message, "err"))
                      }>Withdraw</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="card">
        <h2>All users ({others.length})</h2>
        <div className="tablewrap" style={{ maxHeight: "none" }}>
          <table>
            <thead><tr><th>User</th><th>Status</th><th className="num">Carriers</th><th className="num">Sent</th><th>Last sign-in</th><th></th></tr></thead>
            <tbody>
              {others.map((u) => {
                const self = u.email === data.me;
                return (
                  <tr key={u.id}>
                    <td>
                      <b>{u.email}</b> {u.role === "admin" && <span className="tag">admin</span>} {resetTag(u)}
                      <div className="hint">{u.name} · {HOW[u.how] || u.how}{u.gmail ? " · Gmail connected" : ""}
                        {u.team && u.plan !== "internal" ? ` · ${u.team} (${u.plan}${u.team_role === "owner" ? ", owner" : ""})` : ""}</div>
                    </td>
                    <td><span className={"badge " + u.status}>{u.status}</span></td>
                    <td className="num">{u.carriers}</td>
                    <td className="num">{u.sent}{u.last_sent && <div className="hint">{fmtDate(u.last_sent, false)}</div>}</td>
                    <td className="nowrap">{fmtDate(u.last_login_at)}</td>
                    <td className="right nowrap">
                      {!self && !u.fixed_admin && (
                        <>
                          {resetBits(u)}
                          {u.status === "active" ? (
                            <button className="btn small" type="button" onClick={() => act(u, "disable", `Switch off ${u.email}? They are signed out at once and cannot get back in.`)}>Disable</button>
                          ) : (
                            <button className="btn small" type="button" onClick={() => act(u, "enable")}>Enable</button>
                          )}{" "}
                          {u.status === "active" && (u.role === "admin"
                            ? <button className="btn small" type="button" onClick={() => act(u, "make_user")}>Remove admin</button>
                            : <button className="btn small" type="button" onClick={() => act(u, "make_admin", `Make ${u.email} an admin? Admins can approve, invite and remove users.`)}>Make admin</button>)}{" "}
                          <button className="btn small danger" type="button" onClick={() => {
                            if (window.confirm(`Delete ${u.email} and ALL of their data (carrier list, templates, history)? This cannot be undone.`))
                              del(`/api/admin/users/${u.id}`).then(() => { toast("User deleted."); load(); }).catch((e) => toast(e.message, "err"));
                          }}>Delete</button>
                        </>
                      )}
                      {(self || u.fixed_admin) && <span className="hint">{self ? "you" : "set in server settings"}</span>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="hint">Admins manage access only. They cannot see anyone's carrier list, templates or emails.</p>
      </div>

      <div className="card">
        <div className="split">
          <h2>Activity log</h2>
          <button className="btn small" type="button" onClick={() => get("/api/admin/audit").then((r) => setEvents(r.events)).catch((e) => toast(e.message, "err"))}>
            {events ? "Refresh" : "Show"}
          </button>
        </div>
        {events && (
          <div className="tablewrap">
            <table>
              <thead><tr><th>When</th><th>Who</th><th>What</th><th>Target</th></tr></thead>
              <tbody>
                {events.map((e, i) => (
                  <tr key={i}><td className="nowrap">{fmtDate(e.at)}</td><td>{e.actor}</td><td>{e.action.replace(/_/g, " ")}</td><td>{e.target} <span className="hint">{e.detail}</span></td></tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  );
}
