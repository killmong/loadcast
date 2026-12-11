import { useEffect, useState } from "react";
import { post, type Me } from "../api";

export default function WaitingPage({ me, refresh }: { me: Me; refresh: () => Promise<void> }) {
  const [note, setNote] = useState(me.request_note);
  const [saved, setSaved] = useState(false);
  const [err, setErr] = useState("");
  const signOut = () => post("/auth/logout").finally(refresh);

  // check every 30 seconds whether an admin has approved the account
  useEffect(() => {
    if (me.status !== "pending") return;
    const t = window.setInterval(refresh, 30000);
    return () => window.clearInterval(t);
  }, [me.status, refresh]);

  if (me.status !== "pending") {
    return (
      <main>
        <div className="card center-card">
          <div className="logo">{document.title}</div>
          <div className="notice err">
            {me.status === "disabled"
              ? "Your account has been switched off by an admin."
              : "Your request for access was not approved."}{" "}
            If you think this is a mistake, contact your SGR Logistics contact.
          </div>
          <p className="muted">Signed in as {me.email}</p>
          <button className="btn" onClick={signOut}>Sign out</button>
        </div>
      </main>
    );
  }

  return (
    <main>
      <div className="card center-card" style={{ textAlign: "left" }}>
        <div className="logo" style={{ textAlign: "center" }}>Waiting for approval</div>
        <p>
          Thanks, <b>{me.email}</b>. An SGR Logistics admin needs to approve your account before you can use {document.title}.
          This page updates once you are approved.
        </p>
        <label className="field">
          <span>Tell the admin who you are (optional)</span>
          <textarea
            value={note}
            maxLength={1000}
            onChange={(e) => {
              setNote(e.target.value);
              setSaved(false);
            }}
            placeholder="e.g. Jane from ABC Logistics, working with SGR on Savannah drayage"
            style={{ fontFamily: "inherit" }}
          />
        </label>
        {err && <div className="notice err">{err}</div>}
        <div className="actions">
          <button
            className="btn primary"
            onClick={() =>
              post("/api/me/request-note", { note })
                .then(() => {
                  setSaved(true);
                  setErr("");
                })
                .catch((e) => setErr(e.message))
            }
          >
            Send note
          </button>
          {saved && <span className="muted">Sent.</span>}
          <span style={{ flex: 1 }} />
          <button className="btn" onClick={() => refresh()}>Check again</button>
          <button className="btn" onClick={signOut}>Sign out</button>
        </div>
      </div>
    </main>
  );
}
