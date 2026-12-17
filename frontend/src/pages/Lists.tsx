import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { get, post, fmtDate } from "../api";
import { useApp } from "../context";
import { useListsStore } from "../store";

type Bad = { id: number; date: string; email: string; what: string; reason: string; ports: string; campaign: string; status: string; status_date: string };
type Data = { unsubscribes: { email: string; note: string; added: string }[]; bad: Bad[]; can_check_bounces: boolean; bounce_checked_at: string | null };

const STATUS: Record<string, string> = {
  removed: "Taken off the list",
  "not removed": "Kept for now (may be temporary)",
  "put back": "Put back by you",
};

export default function ListsPage() {
  const { me, refresh, toast } = useApp();
  const [data, setData] = useState<Data | null>(null);
  const { text, filter, set } = useListsStore();
  const setText = (text: string) => set({ text });
  const setFilter = (filter: string) => set({ filter });
  const [checking, setChecking] = useState(false);

  const load = () => get<Data>("/api/lists").then(setData).catch((e) => toast(e.message, "err"));
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const act = (p: Promise<any>, msg: (r: any) => string) =>
    p.then((r) => { toast(msg(r)); load(); refresh(); }).catch((e) => toast(e.message, "err"));

  const check = (full: boolean) => {
    setChecking(true);
    act(post("/api/lists/check", { full }), (r) =>
      r.new ? `Found ${r.new} new failed or bounced address(es); ${r.removed} taken off your list.` : "No new bounces found.",
    ).finally(() => setChecking(false));
  };

  if (!data) return <div className="card">Loading…</div>;
  const unsub = data.unsubscribes.filter((u) => !filter || u.email.includes(filter.toLowerCase()));

  return (
    <div className="two-col">
      <div className="card panel fill-col">
        <h2>Failed &amp; bounced emails</h2>
        <p className="hint" style={{ marginTop: 0 }}>
          Every carrier address that failed to send, or came back as "Undeliverable", is recorded here and taken off your carrier list,
          so it is never emailed again.
        </p>
        {data.can_check_bounces ? (
          <div className="actions">
            <button className="btn" type="button" disabled={checking} onClick={() => check(false)}>{checking ? "Checking…" : "Check for bounces now"}</button>
            <button className="btn small" type="button" disabled={checking} onClick={() => check(true)}>Look again at the last 30 days</button>
            <span className="hint" style={{ margin: 0 }}>
              Checked automatically every 20 minutes. {data.bounce_checked_at && `Last checked ${fmtDate(data.bounce_checked_at)}.`}
            </span>
          </div>
        ) : me.gmail?.bounce_allowed ? (
          <div className="notice info">
            Addresses that Gmail refuses are caught automatically. To also catch "Undeliverable" replies that arrive later,{" "}
            <Link to="/settings">allow bounce checking</Link> on the Settings page.
          </div>
        ) : (
          <div className="notice info">
            Addresses that Gmail refuses are caught automatically. When an "Undeliverable" reply arrives in your inbox later, add that
            address to the do-not-email list below.
          </div>
        )}
        {data.bad.length === 0 ? (
          <div className="empty">No failed or bounced addresses.</div>
        ) : (
          <div className="tablewrap grow-list">
            <table>
              <thead><tr><th>When</th><th>Email</th><th>What happened</th><th>Status</th><th></th></tr></thead>
              <tbody>
                {data.bad.map((b) => (
                  <tr key={b.id}>
                    <td className="nowrap">{fmtDate(b.date)}</td>
                    <td>{b.email}<div className="hint">{b.ports}</div></td>
                    <td>{b.what}<div className="hint">{b.reason}</div></td>
                    <td><span className={"badge " + b.status.replace(" ", "-")}>{STATUS[b.status] || b.status}</span></td>
                    <td className="right nowrap">
                      {b.status === "removed" && (
                        <button className="btn small" type="button" onClick={() => act(post("/api/lists/put-back", { email: b.email }), (r) =>
                          r.ports.length ? `Put ${b.email} back at ${r.ports.join(", ")}.` : `${b.email} can be emailed again.`)}>Put back</button>
                      )}
                      {b.status === "not removed" && (
                        <button className="btn small" type="button" onClick={() => act(post("/api/lists/remove-now", { email: b.email }), () => `Took ${b.email} off your list.`)}>Remove now</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="card panel fill-col">
        <h2>Do-not-email list</h2>
        <p className="hint" style={{ marginTop: 0 }}>Anyone on this list is never emailed by you, in any campaign. Add carriers who reply "unsubscribe".</p>
        <label className="field" style={{ marginTop: 12 }}>
          <span>Add addresses</span>
          <textarea style={{ minHeight: 70 }} value={text} onChange={(e) => setText(e.target.value)} placeholder="Paste one or more email addresses" />
        </label>
        <button className="btn primary" type="button" disabled={!text.trim()} onClick={() =>
          act(post("/api/lists/unsubscribes", { text }), (r) => { setText(""); return r.added.length ? `Added ${r.added.length} address(es).` : "Those addresses were already on the list."; })
        }>Add to list</button>
        <div className="split" style={{ marginTop: 20 }}>
          <h2>On the list ({data.unsubscribes.length})</h2>
          <input type="text" style={{ maxWidth: 260 }} value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Find an address" />
        </div>
        {unsub.length === 0 ? (
          <div className="empty">Nobody{filter ? " matches" : " yet"}.</div>
        ) : (
          <div className="tablewrap grow-list">
            <table>
              <tbody>
                {unsub.map((u) => (
                  <tr key={u.email}>
                    <td>{u.email}</td>
                    <td className="muted nowrap">{fmtDate(u.added, false)}</td>
                    <td className="right">
                      <button className="btn small" type="button" onClick={() => {
                        if (window.confirm(`Allow emailing ${u.email} again?`)) act(post("/api/lists/unsubscribes/remove", { email: u.email }), () => `Removed ${u.email} from the list.`);
                      }}>Remove</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
