import { useState, type FormEvent } from "react";
import { post } from "../api";

// Email and password sign-in / sign-up. New accounts wait for an admin to approve them.
export default function PasswordForm({ startWith = "signin" }: { startWith?: "signin" | "signup" }) {
  const [mode, setMode] = useState(startWith);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [note, setNote] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const signup = mode === "signup";

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    const body = signup ? { email, password, name, note } : { email, password };
    post(signup ? "/auth/password/signup" : "/auth/password/login", body)
      .then(() => window.location.assign("/"))
      .catch((x) => {
        setErr(x.message);
        setBusy(false);
      });
  };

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
        <button type="button" className="linkbtn" onClick={() => { setMode(signup ? "signin" : "signup"); setErr(""); }}>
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
