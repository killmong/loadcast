import { useCallback, useEffect, useRef, useState } from "react";
import { get, post, upload } from "../api";
import { useApp } from "../context";

type Check = {
  upload_id: string;
  filename: string;
  kind: string;
  ports: number;
  rows: number;
  unique_emails: number;
  services: Record<string, number>;
  port_list: { name: string; count: number }[];
  bad_count: number;
  bad_examples: string[];
  no_port: number;
  needs_port: boolean;
  skipped_sheets: string[];
  new_rows: number;
  new_ports: string[];
  current: { rows: number; unique_emails: number; ports: number };
  excluded: number;
};

type Row = { port: string; service: string; email: string; name: string };

export default function CarriersPage() {
  const { me, refresh, toast } = useApp();
  const [check, setCheck] = useState<Check | null>(null);
  const [port, setPort] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [over, setOver] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  const [q, setQ] = useState("");
  const [rows, setRows] = useState<Row[]>([]);
  const [total, setTotal] = useState(0);
  const [allServices, setAllServices] = useState<string[]>([]);
  const [one, setOne] = useState({ email: "", port: "", service: "", name: "" });

  const loadRows = useCallback(() => {
    get("/api/carriers", { q, limit: 200 })
      .then((r) => {
        setRows(r.rows);
        setTotal(r.total);
        setAllServices(r.services);
      })
      .catch((e) => setErr(e.message));
  }, [q]);

  useEffect(() => {
    const t = window.setTimeout(loadRows, 250);
    return () => window.clearTimeout(t);
  }, [loadRows]);

  const after = async (msg: string) => {
    toast(msg);
    await refresh();
    loadRows();
  };

  const choose = async (file?: File) => {
    if (!file) return;
    setBusy(true);
    setErr("");
    try {
      setCheck(await upload<Check>("/api/carriers/upload", file));
      setPort("");
    } catch (e) {
      setErr((e as Error).message);
      setCheck(null);
    } finally {
      setBusy(false);
    }
  };

  const recheck = async () => {
    if (!check) return;
    try {
      setCheck(await post<Check>("/api/carriers/check", { upload_id: check.upload_id, port }));
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const apply = async (mode: "add" | "replace") => {
    if (!check) return;
    if (mode === "replace" && !window.confirm(`Replace your whole list (${me.list?.unique_emails ?? 0} addresses) with this file? You can undo this.`)) return;
    setBusy(true);
    try {
      const r = await post("/api/carriers/apply", { upload_id: check.upload_id, port, mode });
      setCheck(null);
      await after(
        `Your list now has ${r.unique_emails} addresses at ${r.ports} ports.` + (r.excluded ? ` ${r.excluded} that bounced before were left out.` : ""),
      );
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const step = check ? (check.needs_port ? 2 : 3) : 1;
  const list = me.list!;

  return (
    <>
      <div className="card">
        <h2>Your carrier list</h2>
        {list.rows ? (
          <div className="stats">
            <div className="stat main"><b>{list.unique_emails}</b><span>email addresses</span></div>
            <div className="stat"><b>{list.ports}</b><span>ports</span></div>
            <div className="stat"><b>{list.rows}</b><span>port + service listings</span></div>
          </div>
        ) : (
          <div className="notice info">Your list is empty. Add your carriers from an Excel or CSV file below.</div>
        )}
        <div className="actions">
          <a className="btn" href="/api/carriers/download">⬇ Download my list (opens in Excel)</a>
          <button className="btn" type="button" disabled={!me.can_undo} onClick={() => post("/api/carriers/undo").then((r) => after(r.message)).catch((e) => toast(e.message, "err"))}>
            ↶ Undo last change
          </button>
        </div>
        <p className="hint">Tip: download your list, change it in Excel, then upload it again below with <b>Replace my whole list</b>.</p>
      </div>

      <div className="card">
        <h2>Add carriers from a file</h2>
        <ol className="steps">
          <li className={step === 1 ? "on" : ""}>1. Choose your file</li>
          <li className={step === 2 ? "on" : ""}>2. Check what was found</li>
          <li className={step === 3 ? "on" : ""}>3. Add or replace</li>
        </ol>
        {!check && (
          <div
            className={"drop" + (over ? " over" : "")}
            role="button"
            tabIndex={0}
            onClick={() => fileInput.current?.click()}
            onKeyDown={(e) => e.key === "Enter" && fileInput.current?.click()}
            onDragOver={(e) => { e.preventDefault(); setOver(true); }}
            onDragLeave={() => setOver(false)}
            onDrop={(e) => { e.preventDefault(); setOver(false); choose(e.dataTransfer.files[0]); }}
          >
            <div className="icon">📄</div>
            <div className="big">{busy ? "Reading…" : "Drag your file here, or click to choose it"}</div>
            <div className="hint">Excel (.xlsx) or CSV file</div>
          </div>
        )}
        <input ref={fileInput} type="file" accept=".xlsx,.csv,.txt,text/csv" className="hidden" onChange={(e) => { choose(e.target.files?.[0]); e.target.value = ""; }} />
        {err && <div className="notice err">{err}</div>}

        {check && (
          <div>
            <p><b>{check.filename}</b> ({check.kind})</p>
            {check.needs_port ? (
              <div className="notice warn">
                This file has no Port column. Which port are these carriers for?
                <div className="inline-form">
                  <input type="text" list="portOptions" value={port} onChange={(e) => setPort(e.target.value)} placeholder="e.g. Savannah, GA" />
                  <button className="btn small primary" type="button" disabled={!port.trim()} onClick={recheck}>Use this port</button>
                </div>
              </div>
            ) : (
              <>
                <div className="stats">
                  <div className="stat main"><b>{check.unique_emails}</b><span>email addresses found</span></div>
                  <div className="stat"><b>{check.ports}</b><span>ports</span></div>
                  <div className="stat"><b>{check.new_rows}</b><span>new port + service listings</span></div>
                </div>
                {check.new_ports.length > 0 && <p className="hint">New ports: {check.new_ports.join(", ")}</p>}
                {check.excluded > 0 && <div className="notice info">{check.excluded} address(es) bounced or failed before and will be left out.</div>}
                {check.bad_count > 0 && (
                  <div className="notice warn">
                    {check.bad_count} cell(s) did not hold a valid email address and were skipped, e.g.:
                    <ul>{check.bad_examples.map((b, i) => <li key={i}><code>{b}</code></li>)}</ul>
                  </div>
                )}
                {check.no_port > 0 && <div className="notice warn">{check.no_port} row(s) had no port and were skipped.</div>}
                {check.skipped_sheets.length > 0 && <div className="notice warn">Sheets skipped (no port name): {check.skipped_sheets.join(", ")}</div>}
                <details>
                  <summary>Ports and services found</summary>
                  <div className="tablewrap" style={{ maxHeight: 260 }}>
                    <table>
                      <thead><tr><th>Port</th><th className="num">Addresses</th></tr></thead>
                      <tbody>{check.port_list.map((p) => <tr key={p.name}><td>{p.name}</td><td className="num">{p.count}</td></tr>)}</tbody>
                    </table>
                  </div>
                  <p className="hint">Services: {Object.entries(check.services).map(([s, n]) => `${s} (${n})`).join(", ")}</p>
                </details>
                <div className="actions" style={{ marginTop: 14 }}>
                  <button className="btn primary" type="button" disabled={busy} onClick={() => apply("add")}>Add to my list</button>
                  <button className="btn" type="button" disabled={busy} onClick={() => apply("replace")}>Replace my whole list</button>
                  <button className="btn" type="button" onClick={() => setCheck(null)}>Cancel</button>
                </div>
              </>
            )}
          </div>
        )}
        <details>
          <summary>What should my file look like?</summary>
          <p>The easiest is one row per carrier, with a top row of column names:</p>
          <div className="tablewrap" style={{ maxWidth: 560 }}>
            <table>
              <thead><tr><th>Port</th><th>Service</th><th>Email</th><th>Name</th></tr></thead>
              <tbody>
                <tr><td>Savannah, GA</td><td>Hazmat</td><td>dispatch@carrier.com</td><td>ABC Trucking</td></tr>
                <tr><td>Charleston, SC</td><td>Overweight</td><td>rates@other.com</td><td></td></tr>
              </tbody>
            </table>
          </div>
          <ul>
            <li>Only the <b>Email</b> column is required. Several emails in one cell are fine.</li>
            <li>No <b>Port</b> column? You will be asked which port the carriers are for.</li>
            <li>No <b>Service</b> column? They are listed as "General".</li>
            <li>A workbook with one sheet per port and one column per service works too.</li>
          </ul>
          <a className="btn small" href="/api/carriers/example">⬇ Download an example file</a>
        </details>
      </div>

      <div className="card">
        <h2>Add one carrier</h2>
        <div className="row">
          <label className="field grow"><span>Email</span>
            <input type="email" value={one.email} onChange={(e) => setOne({ ...one, email: e.target.value })} placeholder="dispatch@carrier.com" /></label>
          <label className="field grow"><span>Port</span>
            <input type="text" list="portOptions" value={one.port} onChange={(e) => setOne({ ...one, port: e.target.value })} placeholder="e.g. Savannah, GA" /></label>
        </div>
        <div className="row">
          <label className="field grow"><span>Service <span className="opt">(optional)</span></span>
            <input type="text" list="serviceOptions" value={one.service} onChange={(e) => setOne({ ...one, service: e.target.value })} placeholder="e.g. Hazmat (empty = General)" /></label>
          <label className="field grow"><span>Carrier or contact name <span className="opt">(optional)</span></span>
            <input type="text" value={one.name} onChange={(e) => setOne({ ...one, name: e.target.value })} placeholder="e.g. ABC Trucking" /></label>
        </div>
        <button className="btn primary" type="button" onClick={() =>
          post("/api/carriers/add-one", one).then((r) => { setOne({ email: "", port: one.port, service: one.service, name: "" }); return after(r.message); }).catch((e) => toast(e.message, "err"))
        }>Add carrier</button>
      </div>

      <div className="card">
        <div className="split">
          <h2>Carriers ({total})</h2>
          <input type="text" style={{ maxWidth: 320 }} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search email, name, port or service" />
        </div>
        <div className="tablewrap">
          <table>
            <thead><tr><th>Email</th><th>Name</th><th>Port</th><th>Service</th><th></th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.port + r.service + r.email}>
                  <td>{r.email}</td><td>{r.name}</td><td>{r.port}</td><td>{r.service}</td>
                  <td className="right">
                    <button className="btn small" type="button" title="Take this address off the list at this port" onClick={() => {
                      if (window.confirm(`Remove ${r.email} from ${r.port}?`))
                        post("/api/carriers/remove", { email: r.email, port: r.port }).then(() => after(`Removed ${r.email}.`)).catch((e) => toast(e.message, "err"));
                    }}>Remove</button>
                  </td>
                </tr>
              ))}
              {rows.length === 0 && <tr><td colSpan={5} className="empty">No carriers{q ? " match" : " yet"}.</td></tr>}
            </tbody>
          </table>
        </div>
        {total > rows.length && <p className="hint">Showing the first {rows.length}. Search to find others.</p>}
      </div>

      <datalist id="portOptions">{(me.ports || []).map((p) => <option key={p.name} value={p.name} />)}</datalist>
      <datalist id="serviceOptions">{allServices.map((s) => <option key={s} value={s} />)}</datalist>
    </>
  );
}
