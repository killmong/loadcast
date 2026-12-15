import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { del, get, post, fmtDate, type PlanCard } from "../api";
import { useApp } from "../context";

type TeamData = {
  name: string;
  postal_address: string;
  can_manage: boolean;
  public: boolean;
  billing: boolean;
  plan: { plan: string; name: string; daily_cap: number; seats: number | null };
  catalog: PlanCard[];
  subscription: { status: string; renews: string | null; has_customer: boolean };
  members: { id: number; email: string; name: string; role: string; me: boolean }[];
  invites: { email: string; created_at: string }[];
  seats_used: number | null;
};

const STATUS: Record<string, string> = {
  trialing: "Free trial",
  active: "Active",
  past_due: "Payment failed: Stripe is retrying. Update your card under Manage billing.",
  canceled: "Cancelled",
  unpaid: "Unpaid",
  incomplete: "Payment not finished",
};

export default function TeamPage() {
  const { toast, refresh } = useApp();
  const [params, setParams] = useSearchParams();
  const [t, setT] = useState<TeamData | null>(null);
  const [name, setName] = useState("");
  const [address, setAddress] = useState("");
  const [emails, setEmails] = useState("");
  const [seats, setSeats] = useState("1");
  const [busy, setBusy] = useState(false);

  const load = () =>
    get<TeamData>("/api/team")
      .then((d) => {
        setT(d);
        setName(d.name);
        setAddress(d.postal_address);
        setSeats(String(Math.max(d.members.length, 1)));
      })
      .catch((e) => toast(e.message, "err"));

  useEffect(() => {
    load();
    const b = params.get("billing");
    if (b) {
      toast(b === "success" ? "Thanks! Your plan updates in a few seconds." : "Checkout was cancelled. Nothing was charged.");
      setParams({}, { replace: true });
      if (b === "success") window.setTimeout(() => { load(); refresh(); }, 4000);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (!t) return <div className="card">Loading…</div>;
  const manage = t.can_manage;
  const fail = (e: Error) => toast(e.message, "err");
  const go = (url: string, body?: unknown) => {
    setBusy(true);
    post<{ url: string }>(url, body)
      .then((r) => (window.location.href = r.url))
      .catch((e) => { setBusy(false); fail(e); });
  };

  return (
    <>
      <div className="card">
        <h2>{t.public ? "Your team" : "Company details"}</h2>
        {!t.postal_address && (
          <div className="notice warn">
            Add your company's mailing address. The US CAN-SPAM Act requires it at the bottom of every email, so sending stays off until it is
            filled in.
          </div>
        )}
        <div className="row">
          <label className="field grow">
            <span>Company name</span>
            <input type="text" value={name} disabled={!manage} maxLength={200} onChange={(e) => setName(e.target.value)} />
            <p className="hint">Shown on the unsubscribe page and in the footer of your emails.</p>
          </label>
          <label className="field grow">
            <span>Mailing address</span>
            <input type="text" value={address} disabled={!manage} maxLength={500} placeholder="123 Port Rd, Suite 4, Savannah, GA 31401"
              onChange={(e) => setAddress(e.target.value)} />
            <p className="hint">A street address or P.O. box where you get post.</p>
          </label>
        </div>
        {manage ? (
          <button className="btn primary" type="button" onClick={() =>
            post("/api/team", { name, postal_address: address }).then(() => { toast("Saved."); load(); refresh(); }).catch(fail)
          }>Save</button>
        ) : (
          <p className="hint">Only {t.public ? "the team owner" : "an admin"} can change these.</p>
        )}
      </div>

      {t.public && (
        <div className="card">
          <h2>Plan</h2>
          <p>
            You are on <b>{t.plan.name}</b>: up to {t.plan.daily_cap.toLocaleString()} emails a day per person
            {t.plan.seats ? `, ${t.plan.seats} seat${t.plan.seats > 1 ? "s" : ""} (${t.seats_used} used)` : ""}.
            {t.subscription.status && t.subscription.status !== "canceled" && (
              <> Subscription: <b>{STATUS[t.subscription.status] || t.subscription.status}</b>
                {t.subscription.renews && <>, renews {fmtDate(t.subscription.renews, false)}</>}.</>
            )}
          </p>
          {t.plan.plan === "internal" ? (
            <p className="hint">Company account: no billing and no plan limits. Gmail's own daily limit still applies.</p>
          ) : <>
          <div className="plans">
            {t.catalog.map((p) => (
              <div key={p.plan} className={"plan" + (p.plan === t.plan.plan ? " current" : "")}>
                <h3>{p.name}{p.plan === t.plan.plan && <span className="tag">your plan</span>}</h3>
                <div><span className="price">{p.price}</span><span className="per">{p.per}</span></div>
                <ul>{p.points.map((x) => <li key={x}>{x}</li>)}</ul>
              </div>
            ))}
          </div>
          {!t.billing ? (
            <p className="hint">Paid plans are not available yet.</p>
          ) : !manage ? (
            <p className="hint">The team owner manages the plan.</p>
          ) : t.plan.plan === "free" ? (
            <div className="row" style={{ alignItems: "flex-end" }}>
              <label className="field">
                <span>Seats (people)</span>
                <input type="number" min={Math.max(t.members.length, 1)} max={200} value={seats} onChange={(e) => setSeats(e.target.value)} />
              </label>
              <button className="btn primary" type="button" disabled={busy} onClick={() => go("/api/billing/checkout", { seats: Number(seats) })}>
                Upgrade to Pro
              </button>
            </div>
          ) : null}
          {t.billing && manage && t.subscription.has_customer && (
            <p>
              <button className="btn" type="button" disabled={busy} onClick={() => go("/api/billing/portal")}>
                Manage billing (seats, card, invoices, cancel)
              </button>
            </p>
          )}
          </>}
        </div>
      )}

      {t.public && (
        <div className="card">
          <h2>Teammates</h2>
          <p className="hint">Everyone on the team shares the plan. Each person keeps their own carrier list, templates and history.</p>
          <table>
            <thead><tr><th>Person</th><th>Role</th><th></th></tr></thead>
            <tbody>
              {t.members.map((m) => (
                <tr key={m.id}>
                  <td><b>{m.email}</b>{m.me && " (you)"}<div className="hint">{m.name}</div></td>
                  <td>{m.role}</td>
                  <td className="right">
                    {manage && !m.me && (
                      <button className="btn small" type="button" onClick={() => {
                        if (window.confirm(`Remove ${m.email} from the team? They keep their account and data, on the Free plan.`))
                          del(`/api/team/members/${m.id}`).then(() => { toast("Removed."); load(); }).catch(fail);
                      }}>Remove</button>
                    )}
                  </td>
                </tr>
              ))}
              {t.invites.map((i) => (
                <tr key={i.email}>
                  <td>{i.email}<div className="hint">invited {fmtDate(i.created_at, false)}, has not signed in yet</div></td>
                  <td className="muted">invited</td>
                  <td className="right">
                    {manage && (
                      <button className="btn small" type="button" onClick={() =>
                        post("/api/team/invites/remove", { email: i.email }).then(load).catch(fail)
                      }>Cancel invite</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {manage && (
            <div className="row" style={{ marginTop: 12, alignItems: "flex-end" }}>
              <label className="field grow">
                <span>Invite by email</span>
                <input type="text" value={emails} placeholder="amy@yourcompany.com, bo@yourcompany.com" onChange={(e) => setEmails(e.target.value)} />
              </label>
              <button className="btn primary" type="button" onClick={() =>
                post<{ message: string }>("/api/team/invites", { emails }).then((r) => { toast(r.message); setEmails(""); load(); }).catch(fail)
              }>Invite</button>
            </div>
          )}
        </div>
      )}
    </>
  );
}
