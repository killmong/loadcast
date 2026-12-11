import { useState, type FormEvent } from "react";
import { post } from "../api";

// Opened from a reset link: /reset-password?token=...
export default function ResetPasswordPage({ productName }: { productName: string }) {
  const token = new URLSearchParams(window.location.search).get("token") || "";
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (password !== again) return setErr("The two passwords are not the same.");
    setBusy(true);
    setErr("");
    post("/auth/password/reset", { token, password })
      .then(() => window.location.assign("/"))
      .catch((x) => {
        setErr(x.message);
        setBusy(false);
      });
  };

  return (
    <main>
      <div className="card center-card">
        <div className="logo">{productName}</div>
        <p className="muted" style={{ marginTop: 0 }}>Choose a new password</p>
        {!token ? (
          <div className="notice err">This link is incomplete. Open the whole link from the email, or ask for a new one.</div>
        ) : (
          <form className="pw-form" onSubmit={submit}>
            <label className="field">
              <span>New password</span>
              <input type="password" required minLength={8} autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
              <span className="hint">At least 8 characters.</span>
            </label>
            <label className="field">
              <span>Type it again</span>
              <input type="password" required autoComplete="new-password" value={again} onChange={(e) => setAgain(e.target.value)} />
            </label>
            {err && <div className="notice err">{err}</div>}
            <button className="btn primary" type="submit" disabled={busy} style={{ width: "100%" }}>
              {busy ? "Please wait…" : "Save new password and sign in"}
            </button>
          </form>
        )}
        <p className="hint"><a href="/">Back to sign in</a></p>
      </div>
    </main>
  );
}
