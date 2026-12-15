import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { get, post, upload, fmtSize, type Field, type Job } from "../api";
import { useApp } from "../context";

type Preview = {
  campaign: string;
  port: string;
  services: string[];
  template: string;
  total: number;
  will_send: number;
  later: number;
  n_unsub: number;
  n_bad: number;
  n_done: number;
  sent_today: number;
  cap: number;
  minutes: number;
  subject: string;
  preview_html: string;
  sample_to: string;
  attachments: string[];
  problems: string[];
  recipients: { email: string; name: string; ports: string; services: string; status: string }[];
};

type Attachment = { id: string; name: string; size: number };

export default function SendPage() {
  const { me, refresh, toast } = useApp();
  const ports = me.ports || [];
  const templates = me.templates || [];

  const [portQuery, setPortQuery] = useState("");
  const [port, setPort] = useState("");
  const [services, setServices] = useState<{ name: string; count: number }[]>([]);
  const [picked, setPicked] = useState<string[]>([]);
  const [template, setTemplate] = useState(templates.includes("rate_request") ? "rate_request" : templates[0] || "");
  const [fields, setFields] = useState<Field[]>([]);
  const [tplFiles, setTplFiles] = useState<{ name: string; size: number }[]>([]);
  const [tplSubject, setTplSubject] = useState("");
  const [subject, setSubject] = useState(""); // empty = the template's subject
  const [values, setValues] = useState<Record<string, string>>({});
  const [signature, setSignature] = useState(true);
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [campaign, setCampaign] = useState("");
  const [limit, setLimit] = useState("");
  const [resend, setResend] = useState(false);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [job, setJob] = useState<Job | null>(me.running_job || null);
  const attachInput = useRef<HTMLInputElement>(null);

  const shownPorts = useMemo(() => {
    const q = portQuery.trim().toLowerCase();
    return q ? ports.filter((p) => p.name.toLowerCase().includes(q)) : ports;
  }, [ports, portQuery]);

  useEffect(() => {
    if (!port) return;
    get("/api/carriers/services", { port })
      .then((r) => {
        setServices(r.services);
        setPicked([]);
      })
      .catch((e) => setError(e.message));
  }, [port]);

  useEffect(() => {
    if (!template) return;
    get(`/api/templates/${encodeURIComponent(template)}`)
      .then((t) => {
        setFields(t.fields);
        setTplFiles(t.files);
        setTplSubject(t.subject || "");
      })
      .catch((e) => setError(e.message));
  }, [template]);

  // follow a running send
  useEffect(() => {
    if (!job || job.status !== "running") return;
    const t = window.setInterval(async () => {
      try {
        const r = await get<{ job: Job }>("/api/send/job", { job_id: job.id });
        setJob(r.job);
        if (r.job.status !== "running") refresh();
      } catch {
        /* keep trying */
      }
    }, 2000);
    return () => window.clearInterval(t);
  }, [job, refresh]);

  const request = () => ({
    port,
    services: picked,
    template,
    subject: subject.trim(),
    campaign,
    limit: limit ? Number(limit) : null,
    values,
    signature,
    attachments: attachments.map((a) => a.id),
    resend,
  });

  const run = async (label: string, fn: () => Promise<void>) => {
    setBusy(label);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy("");
    }
  };

  const doPreview = () =>
    run("preview", async () => {
      if (!port) throw new Error("Choose a port first.");
      setPreview(await post<Preview>("/api/send/preview", request()));
      window.setTimeout(() => document.getElementById("previewCard")?.scrollIntoView({ behavior: "smooth" }), 50);
    });

  const doTest = () =>
    run("test", async () => {
      const r = await post("/api/send/test", request());
      toast(r.message);
    });

  const doSend = () =>
    run("send", async () => {
      if (!preview) return;
      if (!window.confirm(`Send ${preview.will_send} email${preview.will_send === 1 ? "" : "s"} now from ${me.email}?`)) return;
      const j = await post<Job>("/api/send/start", request());
      setJob(j);
      setPreview(null);
      refresh();
    });

  const fillLast = () =>
    run("last", async () => {
      const r = await get("/api/send/last-values", { template });
      if (!Object.keys(r.values).length) toast("No earlier shipment details for this template yet.");
      setValues((v) => ({ ...v, ...r.values }));
    });

  const addFiles = async (files: FileList | null) => {
    for (const f of Array.from(files || [])) {
      try {
        const a = await upload<Attachment>("/api/attachments", f);
        setAttachments((x) => [...x, a]);
      } catch (e) {
        toast((e as Error).message, "err");
      }
    }
  };

  const setupNeeded = [];
  if (!me.gmail?.connected) setupNeeded.push(<li key="g"><Link to="/settings">Connect your Gmail</Link> so emails can be sent from it.</li>);
  if (!me.list?.rows) setupNeeded.push(<li key="l"><Link to="/carriers">Add your carrier list</Link> (an Excel or CSV file).</li>);
  if (!me.has_signature) setupNeeded.push(<li key="s"><Link to="/templates?signature=1">Set up your signature</Link> (optional).</li>);

  if (job && job.status === "running") return <JobCard job={job} onStop={() => post<Job>("/api/send/stop").then(setJob).catch((e) => toast(e.message, "err"))} />;

  return (
    <>
      {setupNeeded.length > 0 && (
        <section className="card">
          <h2>Getting ready</h2>
          <ul>{setupNeeded}</ul>
        </section>
      )}
      {job && <JobCard job={job} onClose={() => setJob(null)} />}

      <div className="card">
        <h2>1. Who should get the email?</h2>
        <div className="row">
          <div className="grow">
            <label className="field" style={{ marginBottom: 0 }}>
              <span>Port</span>
              <input type="text" value={portQuery} onChange={(e) => setPortQuery(e.target.value)} placeholder="Type to find a port, e.g. Savannah" />
            </label>
            <div className="port-list" role="listbox" aria-label="Port">
              {shownPorts.length === 0 && <div className="empty" style={{ padding: "8px 11px" }}>{ports.length ? "No port matches." : "Your carrier list is empty."}</div>}
              {shownPorts.map((p) => (
                <button key={p.name} type="button" className={p.name === port ? "active" : ""} onClick={() => { setPort(p.name); setPreview(null); }}>
                  <span>{p.name}</span>
                  <span className="n">{p.count} carriers</span>
                </button>
              ))}
            </div>
          </div>
          <div className="grow">
            <div className="field">
              <span>Services at this port</span>
              <div className="chips">
                {!port && <span className="empty">Choose a port first.</span>}
                {services.map((s) => (
                  <label key={s.name} className="chip">
                    <input
                      type="checkbox"
                      checked={picked.includes(s.name)}
                      onChange={(e) => setPicked((x) => (e.target.checked ? [...x, s.name] : x.filter((n) => n !== s.name)))}
                    />
                    {s.name} <span className="n">{s.count}</span>
                  </label>
                ))}
              </div>
              {port && (
                <p className="hint">
                  Tick none to email every service at {port}. A carrier listed under several services still gets just one email.
                </p>
              )}
            </div>
          </div>
        </div>

        <h2 style={{ marginTop: 8 }}>2. What should it say?</h2>
        <div className="row">
          <label className="field grow">
            <span>Email template</span>
            <select value={template} onChange={(e) => { setTemplate(e.target.value); setValues({}); setSubject(""); setPreview(null); }}>
              {templates.map((t) => <option key={t}>{t}</option>)}
            </select>
          </label>
          <div className="grow" style={{ paddingTop: 27 }}>
            <Link className="btn" to={`/templates?name=${encodeURIComponent(template)}`}>Edit this template</Link>
          </div>
        </div>

        <label className="field">
          <span>Subject <span className="opt">(optional)</span></span>
          <input type="text" maxLength={500} value={subject} placeholder={tplSubject || "The template's subject"}
            onChange={(e) => { setSubject(e.target.value); setPreview(null); }} />
          <p className="hint">
            Empty = the template's subject{tplSubject ? <> (<b>{tplSubject}</b>)</> : null}. Type your own to use it for
            this send only; it can use the same {"{fields}"} as the template.
            {subject && <> <button className="btn link" type="button" onClick={() => { setSubject(""); setPreview(null); }}>Use the template's subject</button></>}
          </p>
        </label>

        {fields.length > 0 && (
          <div className="subcard">
            <div className="split" style={{ marginBottom: 8 }}>
              <h3>Shipment details</h3>
              <button className="btn link" type="button" onClick={fillLast}>Fill in the last shipment's details</button>
            </div>
            {subject.trim() && <p className="hint">You typed your own subject, so these are optional: a line whose box is left empty is left out of the email.</p>}
            <div className="fields-grid">
              {fields.map((f) => (
                <label key={f.name} className="field">
                  <span>{f.label} {(f.optional || (subject.trim() && !subject.includes("{" + f.name))) && <span className="opt">(optional)</span>}</span>
                  <input type="text" value={values[f.name] || ""} onChange={(e) => setValues((v) => ({ ...v, [f.name]: e.target.value }))} />
                </label>
              ))}
            </div>
          </div>
        )}

        <div className="field">
          <label className="chip"><input type="checkbox" checked={signature} onChange={(e) => setSignature(e.target.checked)} /> Add my signature</label>
          {!me.has_signature && <p className="hint">You have no signature yet. <Link to="/templates?signature=1">Set one up</Link>.</p>}
        </div>

        <div className="field">
          <span>Attachments (optional)</span>
          {tplFiles.length > 0 && <p className="hint" style={{ margin: "0 0 6px" }}>Always sent with this template: {tplFiles.map((f) => f.name).join(", ")}</p>}
          <div className="chips">
            {attachments.map((a) => (
              <span key={a.id} className="file-chip">
                {a.name} <span className="muted">{fmtSize(a.size)}</span>
                <button type="button" title="Remove" onClick={() => setAttachments((x) => x.filter((y) => y.id !== a.id))}>×</button>
              </span>
            ))}
          </div>
          <div className="actions">
            <button className="btn small" type="button" onClick={() => attachInput.current?.click()}>+ Attach a file to this send</button>
            <span className="hint" style={{ margin: 0 }}>Files and pictures together: up to 3 MB per email.</span>
          </div>
          <input ref={attachInput} type="file" multiple className="hidden" onChange={(e) => { addFiles(e.target.files); e.target.value = ""; }} />
        </div>

        <details>
          <summary>More options</summary>
          <div className="row" style={{ marginTop: 10 }}>
            <label className="field grow">
              <span>Campaign name (optional)</span>
              <input type="text" value={campaign} onChange={(e) => setCampaign(e.target.value)} placeholder="Empty = template + port + shipment details" />
              <p className="hint">Carriers already emailed in the same campaign are skipped, so sending the same shipment again just continues where it stopped.</p>
            </label>
            <label className="field grow">
              <span>Most emails this time (optional)</span>
              <input type="number" min={1} value={limit} onChange={(e) => setLimit(e.target.value)} placeholder="Empty = up to today's limit" />
            </label>
          </div>
          <label className="chip"><input type="checkbox" checked={resend} onChange={(e) => setResend(e.target.checked)} /> Send again to carriers already emailed in this campaign</label>
        </details>

        {error && !preview && <div className="notice err">{error}</div>}
        <div className="actions" style={{ marginTop: 14 }}>
          <button className="btn primary big" type="button" disabled={!!busy || !port || !template} onClick={doPreview}>
            {busy === "preview" ? "Working…" : "Preview"}
          </button>
          <span className="hint" style={{ margin: 0 }}>Nothing is sent until you confirm on the next step.</span>
        </div>
      </div>

      {preview && (
        <div className="card" id="previewCard">
          <h2>3. Check and send</h2>
          <div className="stats">
            <div className="stat main"><b>{preview.will_send}</b><span>will be emailed now</span></div>
            <div className="stat"><b>{preview.total}</b><span>carriers at {preview.port}{preview.services.length ? ` (${preview.services.join(", ")})` : ""}</span></div>
            {preview.n_done > 0 && <div className="stat"><b>{preview.n_done}</b><span>already emailed in this campaign</span></div>}
            {preview.n_unsub + preview.n_bad > 0 && <div className="stat"><b>{preview.n_unsub + preview.n_bad}</b><span>skipped (do-not-email or bounced)</span></div>}
            {preview.later > 0 && <div className="stat"><b>{preview.later}</b><span>left for later (daily limit)</span></div>}
          </div>
          <p className="hint">
            Campaign: <b>{preview.campaign}</b>. Today {preview.sent_today} of {preview.cap} sent.
            {preview.will_send > 1 && ` Sending takes about ${Math.ceil(preview.minutes)} minute${preview.minutes > 1 ? "s" : ""}; you can close this page meanwhile.`}
          </p>
          {preview.problems.length > 0 && (
            <div className="notice err">
              Fix these before sending:
              <ul>{preview.problems.map((p) => <li key={p}>{p}</li>)}</ul>
            </div>
          )}
          <div className="email">
            <div className="head">
              <div><b>From:</b> {me.email}</div>
              <div><b>To:</b> {preview.sample_to} <span className="muted">(example; each carrier gets their own email)</span></div>
              <div><b>Subject:</b> {preview.subject}</div>
              {preview.attachments.length > 0 && <div><b>Attached:</b> {preview.attachments.join(", ")}</div>}
            </div>
            <iframe className="preview-frame" sandbox="" title="Email preview" srcDoc={preview.preview_html} />
          </div>
          <details>
            <summary>See all {preview.total} carriers</summary>
            <div className="tablewrap">
              <table>
                <thead><tr><th>Email</th><th>Name</th><th>Services</th><th>Status</th></tr></thead>
                <tbody>
                  {preview.recipients.map((r) => (
                    <tr key={r.email}>
                      <td>{r.email}</td>
                      <td>{r.name}</td>
                      <td>{r.services}</td>
                      <td><span className={"st " + (r.status.startsWith("will") ? "send" : r.status.startsWith("skip") ? "skip" : "later")}>{r.status}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
          {error && <div className="notice err">{error}</div>}
          <div className="actions" style={{ marginTop: 14 }}>
            <button className="btn" type="button" disabled={!!busy || preview.problems.length > 0} onClick={doTest}>
              {busy === "test" ? "Sending test…" : "Send a test to myself"}
            </button>
            <button className="btn primary big" type="button" disabled={!!busy || preview.problems.length > 0 || preview.will_send === 0 || !me.gmail?.connected} onClick={doSend}>
              {busy === "send" ? "Starting…" : `Send ${preview.will_send} email${preview.will_send === 1 ? "" : "s"}`}
            </button>
            <button className="btn" type="button" onClick={() => setPreview(null)}>Back</button>
          </div>
          {!me.gmail?.connected && <p className="hint"><Link to="/settings">Connect your Gmail</Link> to send.</p>}
        </div>
      )}
    </>
  );
}

function JobCard({ job, onStop, onClose }: { job: Job; onStop?: () => void; onClose?: () => void }) {
  const done = job.sent + job.failed;
  const pct = job.total ? Math.round((done / job.total) * 100) : 0;
  const running = job.status === "running";
  return (
    <div className="card">
      <div className="split">
        <h2>{running ? "Sending…" : job.status === "done" ? "Send finished" : "Send stopped"}</h2>
        {onClose && <button className="btn small" type="button" onClick={onClose}>Close</button>}
      </div>
      <p className="hint">Campaign: <b>{job.campaign}</b></p>
      <div className="progress"><div style={{ width: pct + "%" }} /></div>
      <p>
        <b>{job.sent}</b> sent, <b>{job.failed}</b> failed, of {job.total}.
        {running && " You can close this page; sending carries on."}
      </p>
      {!running && <div className={"notice " + (job.status === "done" && !job.failed ? "ok" : "warn")}>{job.message}</div>}
      {job.events.length > 0 && <div className="log">{job.events.slice().reverse().join("\n")}</div>}
      {running && onStop && (
        <div className="actions" style={{ marginTop: 12 }}>
          <button className="btn danger" type="button" onClick={onStop}>Stop sending</button>
        </div>
      )}
    </div>
  );
}
