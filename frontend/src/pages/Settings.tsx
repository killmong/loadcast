import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { post, fmtDate } from "../api";
import { useApp } from "../context";
import { GoogleLogo } from "./SignIn";
import { ThemeChoice } from "../components/ThemeToggle";

const ERRORS: Record<string, string> = {
  denied: "Connecting Gmail was cancelled.",
  state: "That took too long or was started in another tab. Please try again.",
  failed: "Google could not complete the connection. Please try again.",
  wrong_account: "You chose a different Google account. Connect the account you signed in with.",
  no_send_scope: 'Permission to send email was not ticked. Try again and allow "Send email on your behalf".',
  no_refresh: "Google did not give lasting access. Remove this app at myaccount.google.com/permissions, then connect again.",
};

export default function SettingsPage() {
  const { me, refresh, toast, session } = useApp();
  const [confirmEmail, setConfirmEmail] = useState("");
  const [params, setParams] = useSearchParams();
  const [cap, setCap] = useState(String(me.daily_cap));
  const [delay, setDelay] = useState(String(me.delay_seconds));
  const [company, setCompany] = useState(me.org?.name ?? "");
  const [address, setAddress] = useState(me.org?.postal_address ?? "");
  const gmail = me.gmail!;

  useEffect(() => {
    if (params.get("connected")) {
      toast("Gmail connected. You can send now.");
      setParams({}, { replace: true });
    }
  }, [params, setParams, toast]);

  const error = params.get("error");

  return (
    <div className="cards-grid">
      <div className="card">
        <h2>Your Gmail</h2>
        {error && <div className="notice err">{ERRORS[error] || "Something went wrong. Please try again."}</div>}
        {gmail.fake ? (
          <div className="notice warn">Test mode: emails are recorded, not really sent (MAIL_BACKEND=fake).</div>
        ) : gmail.connected ? (
          <>
            <div className="notice ok">
              Emails are sent from <b>{me.email}</b> and appear in your Gmail "Sent" folder.
              {gmail.connected_at && <> Connected {fmtDate(gmail.connected_at)}.</>}
            </div>
            {gmail.bounce_allowed && <p>
              Bounce checking: <b>{gmail.bounces ? "on" : "off"}</b>.{" "}
              {gmail.bounces
                ? session.product_name + ' opens only "Undeliverable" notices in your inbox to take bad addresses off your list. Your other emails are not read.'
                : 'Turn it on so "Undeliverable" replies take bad addresses off your list automatically. It needs permission to read your inbox; only bounce notices are opened.'}
            </p>}
            <div className="actions">
              {gmail.bounce_allowed && !gmail.bounces && <a className="btn primary" href="/auth/connect-gmail?bounces=1">Allow bounce checking</a>}
              <button className="btn" type="button" onClick={() => {
                if (window.confirm("Disconnect Gmail? You will not be able to send until you connect it again."))
                  post("/api/me/gmail/disconnect").then(() => { toast("Gmail disconnected."); refresh(); }).catch((e) => toast(e.message, "err"));
              }}>Disconnect Gmail</button>
            </div>
          </>
        ) : (
          <>
            <p>
              To send, allow {session.product_name} to send email from <b>{me.email}</b>. Emails go out from your own Gmail and appear in your "Sent"
              folder. You can disconnect at any time.
            </p>
            <div className="actions">
              <a className="gbtn" href="/auth/connect-gmail"><GoogleLogo /> Connect Gmail</a>
              {gmail.bounce_allowed && <a className="btn" href="/auth/connect-gmail?bounces=1">Connect with bounce checking</a>}
            </div>
            <p className="hint">Google may say the app is not verified while it is being reviewed. Choose <b>Continue</b> only if you trust this site.</p>
          </>
        )}
      </div>

      <div className="card">
        <h2>Sending limits</h2>
        <div className="row">
          <label className="field grow">
            <span>Most emails per day</span>
            <input type="number" min={1} max={me.max_daily_cap} value={cap} onChange={(e) => setCap(e.target.value)} />
            <p className="hint">
              Start around 300. A mailbox that suddenly emails hundreds of outside addresses can be blocked from sending, so raise this slowly.
              Google Workspace allows about 2,000 a day; a free Gmail account 500.
              {me.max_daily_cap ? <> This site allows up to {me.max_daily_cap.toLocaleString()}.</> : null}
            </p>
          </label>
          <label className="field grow">
            <span>Seconds between emails</span>
            <input type="number" min={1} max={120} step={0.5} value={delay} onChange={(e) => setDelay(e.target.value)} />
            <p className="hint">At least 1. At 1 second, 300 emails take about 5 to 10 minutes. Slower looks more natural to spam filters, so use 1 only on a mailbox that already sends a lot.</p>
          </label>
        </div>
        <button className="btn primary" type="button" onClick={() =>
          post("/api/me/settings", { daily_cap: Number(cap), delay_seconds: Number(delay) }).then(() => { toast("Settings saved."); refresh(); }).catch((e) => toast(e.message, "err"))
        }>Save settings</button>
      </div>

      {me.org && (
        <div className="card">
          <h2>Company details</h2>
          <p className="hint">Shown at the bottom of every email you send and on the unsubscribe page. The law (CAN-SPAM) requires a mailing address there.</p>
          {me.org.can_manage ? (
            <>
              <div className="row">
                <label className="field grow">
                  <span>Company name</span>
                  <input value={company} maxLength={200} onChange={(e) => setCompany(e.target.value)} />
                </label>
                <label className="field grow">
                  <span>Mailing address</span>
                  <input value={address} maxLength={500} placeholder={me.org.footer.address || "123 Main St, Savannah, GA 31401"} onChange={(e) => setAddress(e.target.value)} />
                  <p className="hint">A street address or P.O. box where you get post.{!address.trim() && me.org.footer.address ? " Left empty, the address shown in the box is used." : ""}</p>
                </label>
              </div>
              <button className="btn primary" type="button" onClick={() =>
                post("/api/me/company", { name: company, postal_address: address }).then(() => { toast("Company details saved."); refresh(); }).catch((e) => toast(e.message, "err"))
              }>Save company details</button>
            </>
          ) : (
            <p>Your emails end with: <b>{me.org.footer.name}</b>{me.org.footer.address ? <>, {me.org.footer.address}</> : " (no address yet: ask a site admin to add it)"}.</p>
          )}
        </div>
      )}

      <div className="card">
        <h2>Appearance</h2>
        <ThemeChoice />
        <p className="hint">Saved in this browser. "Same as device" follows your computer or phone's light/dark setting.</p>
      </div>

      <div className="card">
        <h2>Your account</h2>
        <p>Signed in as <b>{me.email}</b>{me.role === "admin" ? " (admin)" : ""}. Your carrier list, templates, signature and history are yours only; other users cannot see them.</p>
        <a className="btn" href="/api/me/export" download>Download my data</a>
      </div>

      <div className="card danger-zone">
        <h2>Delete my account</h2>
        <p>
          This deletes your carrier list, templates, signature, lists and history, and removes access to your Gmail. It cannot be undone.
        </p>
        <div className="row" style={{ alignItems: "flex-end" }}>
          <label className="field grow">
            <span>Type your email address to confirm</span>
            <input type="email" value={confirmEmail} placeholder={me.email} onChange={(e) => setConfirmEmail(e.target.value)} />
          </label>
          <button className="btn danger" type="button" disabled={confirmEmail.trim().toLowerCase() !== me.email} onClick={() =>
            post("/api/me/delete", { confirm_email: confirmEmail }).then(() => { window.location.href = "/"; }).catch((e) => toast(e.message, "err"))
          }>Delete my account</button>
        </div>
      </div>
    </div>
  );
}
