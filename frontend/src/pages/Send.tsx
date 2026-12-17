import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { get, post, upload, fmtDate, fmtSize, type Field, type Job } from "../api";
import { useApp } from "../context";
import { useJobStore, useSendStore, type Attachment, type Audience, type Preview } from "../store";
import { RepeatIcon, TruckIcon, UsersIcon } from "../components/Icons";

type Campaign = { campaign: string; sent: number; failed: number; first: string; last: string; to_customers: boolean };

const AUDIENCES: [Audience, string, string, typeof TruckIcon][] = [
  ["carriers", "Carriers", "At a port, by service", TruckIcon],
  ["customers", "Customers", "Groups from your customer list", UsersIcon],
  ["follow_up", "Follow-up", "People from an earlier send who did not reply", RepeatIcon],
];
const NOUN: Record<Audience, [string, string]> = { carriers: ["carrier", "carriers"], customers: ["customer", "customers"], follow_up: ["person", "people"] };
export const noun = (a: Audience, n: number) => NOUN[a][n === 1 ? 0 : 1];

export default function SendPage() {
  const { me, refresh, toast } = useApp();
  const ports = me.ports || [];
  const templates = me.templates || [];

  // everything picked or typed here lives in the store, so it is still there after visiting another page
  const s = useSendStore();
  const { audience, portQuery, port, picked, groups, fuCampaign, fuDays, fuSkip, template, subject, values, signature,
    attachments, campaign, limit, resend, preview, set } = s;
  const customerGroups = me.groups || [];
  const [campaigns, setCampaigns] = useState<Campaign[] | null>(null);
  const job = useJobStore((j) => j.job);
  const setJob = useJobStore((j) => j.setJob);

  const [services, setServices] = useState<{ name: string; count: number }[]>([]);
  const [fields, setFields] = useState<Field[]>([]);
  const [tplFiles, setTplFiles] = useState<{ name: string; size: number }[]>([]);
  const [tplSubject, setTplSubject] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const attachInput = useRef<HTMLInputElement>(null);

  // the chosen template must still exist (it may have been renamed or deleted)
  useEffect(() => {
    if (template && templates.includes(template)) return;
    set({ template: templates.includes("rate_request") ? "rate_request" : templates[0] || "" });
  }, [templates.join("|")]); // eslint-disable-line react-hooks/exhaustive-deps

  // the chosen port must still be on the list
  useEffect(() => {
    if (port && !ports.some((p) => p.name === port)) set({ port: "", picked: [], preview: null });
  }, [ports.map((p) => p.name).join("|")]); // eslint-disable-line react-hooks/exhaustive-deps

  const shownPorts = useMemo(() => {
    const q = portQuery.trim().toLowerCase();
    return q ? ports.filter((p) => p.name.toLowerCase().includes(q)) : ports;
  }, [ports, portQuery]);

  useEffect(() => {
    if (!port) return setServices([]);
    get("/api/carriers/services", { port })
      .then((r) => setServices(r.services))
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

  const choosePort = (name: string) => set({ port: name, picked: [], preview: null });

  // ticked customer groups that no longer exist are dropped
  useEffect(() => {
    const names = customerGroups.map((g) => g.name);
    if (groups.some((g) => !names.includes(g))) set({ groups: groups.filter((g) => names.includes(g)), preview: null });
  }, [customerGroups.map((g) => g.name).join("|")]); // eslint-disable-line react-hooks/exhaustive-deps

  // earlier sends, for follow-ups (fresh each time the follow-up choice is shown)
  useEffect(() => {
    if (audience !== "follow_up") return;
    get<{ campaigns: Campaign[] }>("/api/history")
      .then((r) => {
        const list = r.campaigns.filter((c) => c.sent > 0);
        setCampaigns(list);
        const st = useSendStore.getState();
        if (!list.some((c) => c.campaign === st.fuCampaign)) pickCampaign(list[0]?.campaign || "", list);
      })
      .catch((e) => setError(e.message));
  }, [audience]); // eslint-disable-line react-hooks/exhaustive-deps

  // a follow-up to customers uses the customer follow-up template, to carriers the carrier one
  const pickCampaign = (name: string, list = campaigns || []) => {
    const c = list.find((x) => x.campaign === name);
    const want = c?.to_customers ? "customer_follow_up" : "follow_up";
    set({ fuCampaign: name, preview: null, ...(templates.includes(want) && name ? { template: want, values: {}, subject: "" } : {}) });
  };

  const chooseAudience = (a: Audience) => {
    if (a === audience) return;
    const want = a === "carriers" ? "rate_request" : a === "customers" ? "customer_intro" : "";
    set({ audience: a, preview: null, ...(want && templates.includes(want) ? { template: want, values: {}, subject: "" } : {}) });
    setError("");
  };

  const request = () => ({
    audience,
    port: audience === "carriers" ? port : "",
    services: audience === "carriers" ? picked : [],
    groups: audience === "customers" ? groups : [],
    follow_up: audience === "follow_up" ? { campaign: fuCampaign, days: Number(fuDays || 0), skip_replied: fuSkip } : null,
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
      if (audience === "carriers" && !port) throw new Error("Choose a port first.");
      if (audience === "customers" && !groups.length) throw new Error("Tick at least one customer group.");
      if (audience === "follow_up" && !fuCampaign) throw new Error("Choose the earlier send to follow up.");
      set({ preview: await post<Preview>("/api/send/preview", request()) });
    });

  const doTest = () =>
    run("test", async () => {
      const r = await post("/api/send/test", request());
      toast(r.message);
    });

  const doSend = () =>
    run("send", async () => {
      if (!preview) return;
      if (!window.confirm(`Send ${preview.will_send} email${preview.will_send === 1 ? "" : "s"} to ${noun(preview.audience, preview.will_send)} now from ${me.email}?`)) return;
      const j = await post<Job>("/api/send/start", request());
      setJob(j);
      set({ preview: null, attachments: [] });
      refresh();
    });

  const fillLast = () =>
    run("last", async () => {
      const r = await get("/api/send/last-values", { template });
      if (!Object.keys(r.values).length) toast("No earlier shipment details for this template yet.");
      set((st) => ({ values: { ...st.values, ...r.values } }));
    });

  const addFiles = async (files: FileList | null) => {
    for (const f of Array.from(files || [])) {
      try {
        const a = await upload<Attachment>("/api/attachments", f);
        set((st) => ({ attachments: [...st.attachments, a] }));
      } catch (e) {
        toast((e as Error).message, "err");
      }
    }
  };

  const setupNeeded = [];
  if (!me.gmail?.connected) setupNeeded.push(<li key="g"><Link to="/settings">Connect your Gmail</Link> so emails can be sent from it.</li>);
  if (audience === "carriers" && !me.list?.rows) setupNeeded.push(<li key="l"><Link to="/carriers">Add your carrier list</Link> (an Excel or CSV file).</li>);
  if (audience === "customers" && !me.customers?.rows) setupNeeded.push(<li key="c"><Link to="/customers">Add your customer list</Link> (an Excel or CSV file).</li>);
  if (!me.has_signature) setupNeeded.push(<li key="s"><Link to="/templates?signature=1">Set up your signature</Link> (optional).</li>);

  if (job && job.status === "running")
    return <JobCard job={job} onStop={() => post<Job>("/api/send/stop").then(setJob).catch((e) => toast(e.message, "err"))} />;

  if (preview)
    return (
      <PreviewView
        preview={preview}
        busy={busy}
        error={error}
        onTest={doTest}
        onSend={doSend}
        onBack={() => { set({ preview: null }); setError(""); }}
      />
    );

  const portInfo = ports.find((p) => p.name === port);
  const valuesFilled = fields.filter((f) => (values[f.name] || "").trim()).length;
  const groupCount = customerGroups.filter((g) => groups.includes(g.name)).reduce((n, g) => n + g.count, 0);
  const ready = audience === "carriers" ? !!port : audience === "customers" ? groups.length > 0 : !!fuCampaign;
  const whoLine =
    audience === "carriers" ? (
      <><b>{port || "No port"}</b>{portInfo ? ` · ${portInfo.count} carriers` : ""}{picked.length ? ` · ${picked.join(", ")}` : port ? " · all services" : ""}</>
    ) : audience === "customers" ? (
      <><b>{groups.length ? groups.join(", ") : "No group ticked"}</b>{groups.length ? ` · up to ${groupCount} customers` : ""}</>
    ) : (
      <><b>Follow-up</b> · {fuCampaign || "no send chosen"}</>
    );

  return (
    <div className="page-stack">
      {setupNeeded.length > 0 && (
        <div className="notice warn compact-list">
          <b>Getting ready:</b>
          <ul>{setupNeeded}</ul>
        </div>
      )}
      {job && <JobCard job={job} onClose={() => setJob(null)} />}

      <div className="send-grid">
        {/* ---- 1. who */}
        <section className="card panel">
          <h2 className="card-title"><span className="step">1</span>Who should get the email?</h2>
          <div className="segmented" role="radiogroup" aria-label="Who the email is for">
            {AUDIENCES.map(([a, label, sub, Icon]) => (
              <button key={a} type="button" role="radio" aria-checked={audience === a} className={audience === a ? "on" : ""} onClick={() => chooseAudience(a)}>
                <Icon /><span><b>{label}</b><small>{sub}</small></span>
              </button>
            ))}
          </div>

          {audience === "carriers" && (
            <>
              <label className="field" style={{ marginBottom: 0 }}>
                <span>Port</span>
                <input type="text" value={portQuery} onChange={(e) => set({ portQuery: e.target.value })} placeholder="Type to find a port, e.g. Savannah" />
              </label>
              <div className="port-list grow-list" role="listbox" aria-label="Port">
                {shownPorts.length === 0 && <div className="empty" style={{ padding: "8px 11px" }}>{ports.length ? "No port matches." : "Your carrier list is empty."}</div>}
                {shownPorts.map((p) => (
                  <button key={p.name} type="button" role="option" aria-selected={p.name === port} className={p.name === port ? "active" : ""} onClick={() => choosePort(p.name)}>
                    <span>{p.name}</span>
                    <span className="n">{p.count} carriers</span>
                  </button>
                ))}
              </div>
              <div className="field" style={{ marginTop: 12, marginBottom: 0 }}>
                <span>Services at this port</span>
                <div className="chips">
                  {!port && <span className="empty">Choose a port first.</span>}
                  {services.map((sv) => (
                    <label key={sv.name} className="chip">
                      <input
                        type="checkbox"
                        checked={picked.includes(sv.name)}
                        onChange={(e) => set((st) => ({ picked: e.target.checked ? [...st.picked, sv.name] : st.picked.filter((n) => n !== sv.name), preview: null }))}
                      />
                      {sv.name} <span className="n">{sv.count}</span>
                    </label>
                  ))}
                </div>
                {port && <p className="hint">Tick none to email every service at {port}. A carrier under several services still gets one email.</p>}
              </div>
            </>
          )}

          {audience === "customers" && (
            <div className="field" style={{ marginBottom: 0 }}>
              <span>Customer groups</span>
              {customerGroups.length ? (
                <>
                  <div className="chips">
                    {customerGroups.map((g) => (
                      <label key={g.name} className="chip">
                        <input type="checkbox" checked={groups.includes(g.name)}
                          onChange={(e) => set((st) => ({ groups: e.target.checked ? [...st.groups, g.name] : st.groups.filter((n) => n !== g.name), preview: null }))} />
                        {g.name} <span className="n">{g.count}</span>
                      </label>
                    ))}
                  </div>
                  <div className="actions">
                    <button className="btn small" type="button" onClick={() => set({ groups: customerGroups.map((g) => g.name), preview: null })}>Select all</button>
                    <button className="btn small" type="button" onClick={() => set({ groups: [], preview: null })}>Clear</button>
                  </div>
                  <p className="hint">A customer in several ticked groups still gets one email. Templates can use {"{first_name}"}, {"{company}"} and {"{city}"}.</p>
                </>
              ) : (
                <div className="empty">No customers yet. <Link to="/customers">Add your customer list</Link>.</div>
              )}
            </div>
          )}

          {audience === "follow_up" && (
            <>
              <label className="field">
                <span>Follow up on this earlier send</span>
                <select value={fuCampaign} onChange={(e) => pickCampaign(e.target.value)}>
                  {campaigns === null && <option value={fuCampaign}>Loading…</option>}
                  {campaigns?.length === 0 && <option value="">Nothing has been sent yet</option>}
                  {campaigns?.map((c) => (
                    <option key={c.campaign} value={c.campaign}>
                      {c.campaign} · {c.sent} {c.to_customers ? "customers" : "sent"} · {fmtDate(c.last, false)}
                    </option>
                  ))}
                </select>
              </label>
              <div className="row" style={{ alignItems: "flex-end" }}>
                <label className="field" style={{ width: 170 }}>
                  <span>Wait at least (days)</span>
                  <input type="number" min={0} max={365} value={fuDays} onChange={(e) => set({ fuDays: e.target.value, preview: null })} />
                </label>
                <label className="chip" style={{ marginBottom: 14 }}>
                  <input type="checkbox" checked={fuSkip} onChange={(e) => set({ fuSkip: e.target.checked, preview: null })} />
                  Skip anyone who replied (or whose company replied)
                </label>
              </div>
              <p className="hint" style={{ marginTop: 0 }}>
                {fuSkip && !me.can_read_replies
                  ? <>Replies can only be checked with bounce checking on (<Link to="/settings">Settings</Link>); until then everyone gets the follow-up.</>
                  : "Everyone who got that send is included, except people emailed fewer days ago than you chose" + (fuSkip ? " and people who wrote back." : ".")}
              </p>
            </>
          )}
        </section>

        {/* ---- 2. what */}
        <section className="card panel">
          <h2 className="card-title"><span className="step">2</span>What should it say?</h2>
          <div className="row">
            <label className="field grow">
              <span>Email template</span>
              <select value={template} onChange={(e) => set({ template: e.target.value, values: {}, subject: "", preview: null })}>
                {templates.map((t) => <option key={t}>{t}</option>)}
              </select>
            </label>
            <div style={{ paddingTop: 27 }}>
              <Link className="btn" to={`/templates?name=${encodeURIComponent(template)}`}>Edit template</Link>
            </div>
          </div>

          <label className="field">
            <span>Subject <span className="opt">(optional)</span></span>
            <input type="text" maxLength={500} value={subject} placeholder={tplSubject || "The template's subject"} onChange={(e) => set({ subject: e.target.value, preview: null })} />
            <p className="hint">
              Empty = the template's subject. It can use the same {"{fields}"} as the template.
              {subject && <> <button className="btn link" type="button" onClick={() => set({ subject: "", preview: null })}>Use the template's subject</button></>}
            </p>
          </label>

          {fields.length > 0 && (
            <div className="subcard">
              <div className="split" style={{ marginBottom: 8 }}>
                <h3>Shipment details</h3>
                <button className="btn link" type="button" onClick={fillLast}>Fill in the last shipment's details</button>
              </div>
              <div className="fields-grid">
                {fields.map((f) => (
                  <label key={f.name} className="field">
                    <span>{f.label} {(f.optional || (subject.trim() && !subject.includes("{" + f.name))) && <span className="opt">(optional)</span>}</span>
                    <input type="text" value={values[f.name] || ""} onChange={(e) => set((st) => ({ values: { ...st.values, [f.name]: e.target.value } }))} />
                  </label>
                ))}
              </div>
            </div>
          )}

          <div className="row" style={{ alignItems: "center" }}>
            <label className="chip"><input type="checkbox" checked={signature} onChange={(e) => set({ signature: e.target.checked })} /> Add my signature</label>
            <button className="btn small" type="button" onClick={() => attachInput.current?.click()}>+ Attach a file</button>
            {!me.has_signature && <span className="hint" style={{ margin: 0 }}>No signature yet. <Link to="/templates?signature=1">Set one up</Link>.</span>}
          </div>
          <input ref={attachInput} type="file" multiple className="hidden" onChange={(e) => { addFiles(e.target.files); e.target.value = ""; }} />
          {(attachments.length > 0 || tplFiles.length > 0) && (
            <div style={{ marginTop: 10 }}>
              {tplFiles.length > 0 && <p className="hint" style={{ margin: "0 0 6px" }}>Always sent with this template: {tplFiles.map((f) => f.name).join(", ")}</p>}
              <div className="chips">
                {attachments.map((a) => (
                  <span key={a.id} className="file-chip">
                    {a.name} <span className="muted">{fmtSize(a.size)}</span>
                    <button type="button" title="Remove" onClick={() => set((st) => ({ attachments: st.attachments.filter((y) => y.id !== a.id) }))}>×</button>
                  </span>
                ))}
              </div>
            </div>
          )}

          <details>
            <summary>More options</summary>
            <div className="row" style={{ marginTop: 10 }}>
              <label className="field grow">
                <span>Campaign name (optional)</span>
                <input type="text" value={campaign} onChange={(e) => set({ campaign: e.target.value })} placeholder="Empty = template + port + details" />
              </label>
              <label className="field grow">
                <span>Most emails this time (optional)</span>
                <input type="number" min={1} value={limit} onChange={(e) => set({ limit: e.target.value })} placeholder="Empty = up to today's limit" />
              </label>
            </div>
            <p className="hint" style={{ marginTop: -6 }}>People already emailed in the same campaign are skipped, so sending the same shipment again continues where it stopped.</p>
            <label className="chip"><input type="checkbox" checked={resend} onChange={(e) => set({ resend: e.target.checked })} /> Send again to {NOUN[audience][1]} already emailed in this campaign</label>
          </details>
        </section>
      </div>

      {/* ---- summary + action, always in view */}
      <div className="action-bar">
        <div className="summary-line">
          <span>{whoLine}</span>
          <span className="muted">{template || "No template"}{fields.length ? ` · ${valuesFilled}/${fields.length} details` : ""}{attachments.length ? ` · ${attachments.length} file${attachments.length > 1 ? "s" : ""}` : ""}</span>
        </div>
        {error && <span className="err-text">{error}</span>}
        <button className="btn primary big" type="button" disabled={!!busy || !ready || !template} onClick={doPreview}>
          {busy === "preview" ? "Working…" : "Preview →"}
        </button>
      </div>
    </div>
  );
}

function PreviewView({ preview, busy, error, onTest, onSend, onBack }: {
  preview: Preview; busy: string; error: string; onTest: () => void; onSend: () => void; onBack: () => void;
}) {
  const { me } = useApp();
  return (
    <div className="page-stack">
      <div className="split">
        <button className="btn" type="button" onClick={onBack}>← Back to the form</button>
        <span className="hint" style={{ margin: 0 }}>Campaign: <b>{preview.campaign}</b> · Today {preview.sent_today} of {preview.cap} sent</span>
      </div>
      <div className="preview-grid">
        <section className="card panel">
          <h2 className="card-title"><span className="step">3</span>Check and send</h2>
          <div className="stats">
            <div className="stat main"><b>{preview.will_send}</b><span>will be emailed now</span></div>
            <div className="stat"><b>{preview.total}</b><span>{preview.audience === "carriers"
              ? `carriers at ${preview.port}${preview.services.length ? ` (${preview.services.join(", ")})` : ""}`
              : preview.audience === "customers" ? `customers in ${preview.port}` : "people in the earlier send"}</span></div>
            {preview.n_held > 0 && <div className="stat"><b>{preview.n_held}</b><span>replied, or emailed too recently</span></div>}
            {preview.n_done > 0 && <div className="stat"><b>{preview.n_done}</b><span>already emailed in this campaign</span></div>}
            {preview.n_unsub + preview.n_bad > 0 && <div className="stat"><b>{preview.n_unsub + preview.n_bad}</b><span>skipped (do-not-email or bounced)</span></div>}
            {preview.later > 0 && <div className="stat"><b>{preview.later}</b><span>left for later (daily limit)</span></div>}
          </div>
          {preview.notes.map((n) => <div key={n} className="notice warn">{n}</div>)}
          {preview.will_send > 1 && <p className="hint">Takes about {Math.ceil(preview.minutes)} minute{preview.minutes > 1 ? "s" : ""}; you can close this page meanwhile.</p>}
          {preview.problems.length > 0 && (
            <div className="notice err">
              Fix these before sending:
              <ul>{preview.problems.map((p) => <li key={p}>{p}</li>)}</ul>
            </div>
          )}
          <div className="tablewrap grow-list">
            <table>
              <thead><tr><th>Email</th><th>Name</th><th>Status</th></tr></thead>
              <tbody>
                {preview.recipients.map((r) => (
                  <tr key={r.email}>
                    <td>{r.email}</td>
                    <td>{r.name}</td>
                    <td><span className={"st " + (r.status.startsWith("will") ? "send" : r.status.startsWith("skip") ? "skip" : "later")}>{r.status}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {error && <div className="notice err">{error}</div>}
          <div className="actions" style={{ marginTop: 14 }}>
            <button className="btn" type="button" disabled={!!busy || preview.problems.length > 0} onClick={onTest}>
              {busy === "test" ? "Sending test…" : "Send a test to myself"}
            </button>
            <button className="btn primary big" type="button" disabled={!!busy || preview.problems.length > 0 || preview.will_send === 0 || !me.gmail?.connected} onClick={onSend}>
              {busy === "send" ? "Starting…" : `Send ${preview.will_send} email${preview.will_send === 1 ? "" : "s"}`}
            </button>
          </div>
          {!me.gmail?.connected && <p className="hint"><Link to="/settings">Connect your Gmail</Link> to send.</p>}
        </section>
        <section className="card panel">
          <div className="email fill-email">
            <div className="head">
              <div><b>From:</b> {me.email}</div>
              <div><b>To:</b> {preview.sample_to} <span className="muted">(example; each {noun(preview.audience, 1)} gets their own email)</span></div>
              <div><b>Subject:</b> {preview.subject}</div>
              {preview.attachments.length > 0 && <div><b>Attached:</b> {preview.attachments.join(", ")}</div>}
            </div>
            <iframe className="preview-frame" sandbox="" title="Email preview" srcDoc={preview.preview_html} />
          </div>
        </section>
      </div>
    </div>
  );
}

export function JobCard({ job, onStop, onClose }: { job: Job; onStop?: () => void; onClose?: () => void }) {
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
        {running && " You can close this page or open another one; sending carries on."}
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
