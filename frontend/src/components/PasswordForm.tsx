import { useState, type FormEvent } from "react";
import { post } from "../api";

// Email and password sign-in / sign-up. New accounts wait for an admin to approve them.
type Mode = "signin" | "signup" | "forgot";

export default function PasswordForm({ startWith = "signin" }: { startWith?: Mode }) {
  const [mode, setMode] = useState<Mode>(startWith);
  const [sent, setSent] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [note, setNote] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const signup = mode === "signup";

  const go = (m: Mode) => {
    setMode(m);
    setErr("");
    setSent(false);
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    if (mode === "forgot") {
      post("/auth/password/forgot", { email })
        .then(() => setSent(true))
        .catch((x) => setErr(x.message))
        .finally(() => setBusy(false));
      return;
    }
    const body = signup ? { email, password, name, note } : { email, password };
    post(signup ? "/auth/password/signup" : "/auth/password/login", body)
      .then(() => window.location.assign("/"))
      .catch((x) => {
        setErr(x.message);
        setBusy(false);
      });
  };

  if (mode === "forgot")
    return (
      <form className="pw-form" onSubmit={submit}>
        <p className="hint" style={{ marginTop: 0 }}>Type the email address you signed up with and we will email you a link to choose a new password.</p>
        <label className="field">
          <span>Email</span>
          <input type="email" required autoComplete="email" value={email} onChange={(e) => { setEmail(e.target.value); setSent(false); }} />
        </label>
        {err && <div className="notice err">{err}</div>}
        {sent ? (
          <div className="notice ok">
            If there is an account with a password for {email}, a reset link is on its way. It works for one hour. Check your spam folder too.
            No email after a few minutes? Ask your admin for a reset link.
          </div>
        ) : (
          <button className="btn primary" type="submit" disabled={busy} style={{ width: "100%" }}>
            {busy ? "Please wait…" : "Email me a reset link"}
          </button>
        )}
        <p className="hint" style={{ textAlign: "center" }}>
          <button type="button" className="linkbtn" onClick={() => go("signin")}>Back to sign in</button>
        </p>
      </form>
    );

  return (
    <form className="pw-form" onSubmit={submit}>
      <label className="field">
        <span>Email</span>
        <input type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
      </label>
      <label className="field">
        <span>Password</span>
        <input
          type="password"
          required
          minLength={signup ? 8 : undefined}
          autoComplete={signup ? "new-password" : "current-password"}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        {signup && <span className="hint">At least 8 characters.</span>}
        {!signup && (
          <span className="hint">
            <button type="button" className="linkbtn" onClick={() => go("forgot")}>Forgot password?</button>
          </span>
        )}
      </label>
      {signup && (
        <>
          <label className="field">
            <span>Your name (optional)</span>
            <input autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <label className="field">
            <span>Who are you? (optional, helps the admin approve you)</span>
            <input value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} placeholder="e.g. Jane from ABC Logistics" />
          </label>
        </>
      )}
      {err && <div className="notice err">{err}</div>}
      <button className="btn primary" type="submit" disabled={busy} style={{ width: "100%" }}>
        {busy ? "Please wait…" : signup ? "Create account" : "Sign in"}
      </button>
      <p className="hint" style={{ textAlign: "center" }}>
        {signup ? "Already have an account? " : "New here? "}
        <button type="button" className="linkbtn" onClick={() => go(signup ? "signin" : "signup")}>
          {signup ? "Sign in" : "Create an account"}
        </button>
      </p>
      {signup && (
        <p className="hint">
          New accounts are checked by an admin before you can use the site. To send email you will still connect a Gmail account
          with this same address afterwards.
        </p>
      )}
    </form>
  );
}
