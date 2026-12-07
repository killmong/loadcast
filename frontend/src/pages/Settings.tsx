import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { post, fmtDate } from "../api";
import { useApp } from "../context";
import { GoogleLogo } from "./SignIn";

const ERRORS: Record<string, string> = {
  denied: "Connecting Gmail was cancelled.",
  state: "That took too long or was started in another tab. Please try again.",
  failed: "Google could not complete the connection. Please try again.",
  wrong_account: "You chose a different Google account. Connect the account you signed in with.",
  no_send_scope: 'Permission to send email was not ticked. Try again and allow "Send email on your behalf".',
  no_refresh: "Google did not give lasting access. Remove SGR Mailer at myaccount.google.com/permissions, then connect again.",
};

export default function SettingsPage() {
  const { me, refresh, toast } = useApp();
  const [params, setParams] = useSearchParams();
  const [cap, setCap] = useState(String(me.daily_cap));
  const [delay, setDelay] = useState(String(me.delay_seconds));
  const gmail = me.gmail!;

  useEffect(() => {
    if (params.get("connected")) {
      toast("Gmail connected. You can send now.");
      setParams({}, { replace: true });
    }
  }, [params, setParams, toast]);

  const error = params.get("error");

  return (
    <>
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
                ? 'SGR Mailer opens only "Undeliverable" notices in your inbox to take bad addresses off your list. Your other emails are not read.'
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
              To send, allow SGR Mailer to send email from <b>{me.email}</b>. Emails go out from your own Gmail and appear in your "Sent"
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
            </p>
          </label>
          <label className="field grow">
            <span>Seconds between emails</span>
            <input type="number" min={2} max={120} step={0.5} value={delay} onChange={(e) => setDelay(e.target.value)} />
            <p className="hint">At least 2. Slower looks more natural to spam filters.</p>
          </label>
        </div>
        <button className="btn primary" type="button" onClick={() =>
          post("/api/me/settings", { daily_cap: Number(cap), delay_seconds: Number(delay) }).then(() => { toast("Settings saved."); refresh(); }).catch((e) => toast(e.message, "err"))
        }>Save settings</button>
      </div>

      <div className="card">
        <h2>Your account</h2>
        <p>Signed in as <b>{me.email}</b>{me.role === "admin" ? " (admin)" : ""}. Your carrier list, templates, signature and history are yours only; other users cannot see them.</p>
      </div>
    </>
  );
}
