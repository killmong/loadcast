import { useCallback, useEffect, useRef, useState } from "react";
import { get, post, upload } from "../api";
import { useApp } from "../context";
import { useCustomersStore, type CustomerCheck, type SheetCheck } from "../store";

type Row = { group: string; email: string; name: string; company: string; city: string };

export default function CustomersPage() {
  const { me, refresh, toast } = useApp();
  // search, group filter, the file being checked and the "add one" form stay while you visit other pages
  const { q, group, one, check, addDnd, set } = useCustomersStore();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [over, setOver] = useState(false);
  const [rows, setRows] = useState<Row[]>([]);
  const [total, setTotal] = useState(0);
  const fileInput = useRef<HTMLInputElement>(null);
  const groups = me.groups || [];
  const summary = me.customers || { rows: 0, unique_emails: 0, groups: 0 };

  const loadRows = useCallback(() => {
    get("/api/customers", { q, group: group || undefined, limit: 300 })
      .then((r) => { setRows(r.rows); setTotal(r.total); })
      .catch((e) => setErr(e.message));
  }, [q, group]);

  useEffect(() => {
    const t = window.setTimeout(loadRows, 250);
    return () => window.clearTimeout(t);
  }, [loadRows]);

  // a group filter for a group that no longer exists
  useEffect(() => {
    if (group && !groups.some((g) => g.name === group)) set({ group: "" });
  }, [groups.map((g) => g.name).join("|")]); // eslint-disable-line react-hooks/exhaustive-deps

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
      set({ check: await upload<CustomerCheck>("/api/customers/upload", file) });
    } catch (e) {
      setErr((e as Error).message);
      set({ check: null });
    } finally {
      setBusy(false);
    }
  };

  const editSheet = (i: number, patch: Partial<SheetCheck>) =>
    set((s) => (s.check ? { check: { ...s.check, sheets: s.check.sheets.map((x, j) => (j === i ? { ...x, ...patch } : x)) } } : {}));

  const ticked = check ? check.sheets.filter((s) => s.on) : [];
  const tickedEmails = ticked.reduce((n, s) => n + s.emails, 0);
  const tickedDnd = ticked.reduce((n, s) => n + s.dnd, 0);

  const apply = async (mode: "add" | "replace") => {
    if (!check) return;
    if (mode === "replace" && !window.confirm(`Replace your whole customer list (${summary.unique_emails} addresses) with the ticked sheets? You can undo this.`)) return;
    setBusy(true);
    setErr("");
    try {
      const r = await post("/api/customers/apply", {
        upload_id: check.upload_id, mode, add_dnd: addDnd,
        sheets: check.sheets.map((s) => ({ sheet: s.sheet, group: s.group, on: s.on })),
      });
      set({ check: null });
      await after(
        `Your customer list now has ${r.unique_emails} addresses in ${r.groups} group${r.groups === 1 ? "" : "s"}.` +
          (r.dnd ? ` ${r.dnd} marked DND went on the do-not-email list.` : "") +
          (r.excluded ? ` ${r.excluded} that bounced before were left out.` : ""),
      );
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="two-col carriers-layout">
      <div className="col">
        <div className="card">
          <h2>Your customer list</h2>
          {summary.rows ? (
            <div className="stats">
              <div className="stat main"><b>{summary.unique_emails}</b><span>email addresses</span></div>
              <div className="stat"><b>{summary.groups}</b><span>group{summary.groups === 1 ? "" : "s"}</span></div>
            </div>
          ) : (
            <div className="notice info">No customers yet. Add them from an Excel or CSV file below: every sheet becomes a group you can email on its own.</div>
          )}
          <div className="actions">
            <a className="btn" href="/api/customers/download">⬇ Download (opens in Excel)</a>
            <button className="btn" type="button" disabled={!me.customers_can_undo} onClick={() => post("/api/customers/undo").then((r) => after(r.message)).catch((e) => toast(e.message, "err"))}>
              ↶ Undo last change
            </button>
          </div>
        </div>

        <div className="card">
          <h2>Add customers from a file</h2>
          <ol className="steps">
            <li className={!check ? "on" : ""}>1. Choose your file</li>
            <li className={check ? "on" : ""}>2. Tick and name the sheets</li>
            <li>3. Add or replace</li>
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
              <div className="hint">Excel (.xlsx) or CSV. Messy is fine: every sheet with email addresses becomes a group.</div>
            </div>
          )}
          <input ref={fileInput} type="file" accept=".xlsx,.csv,.txt,text/csv" className="hidden" onChange={(e) => { choose(e.target.files?.[0]); e.target.value = ""; }} />
          {err && <div className="notice err">{err}</div>}

          {check && (
            <div>
              <p style={{ marginTop: 0 }}><b>{check.filename}</b>: {check.sheets.length} sheet{check.sheets.length === 1 ? "" : "s"} with email addresses.</p>
              <div className="sheet-list">
                {check.sheets.map((s, i) => (
                  <div key={s.sheet} className={"sheet-row" + (s.on ? " on" : "")}>
                    <label className="sheet-tick">
                      <input type="checkbox" checked={s.on} onChange={(e) => editSheet(i, { on: e.target.checked })} />
                      <span className="muted">Sheet</span> <b>{s.sheet}</b>
                    </label>
                    <div className="inline-form" style={{ marginTop: 4 }}>
                      <span className="muted" style={{ fontSize: 13 }}>Group name</span>
                      <input type="text" maxLength={60} value={s.group} list="groupOptions" onChange={(e) => editSheet(i, { group: e.target.value })} />
                    </div>
                    <p className="hint">
                      {s.emails} addresses · {s.with_company} with a company · {s.with_name} with a contact name
                      {s.dnd ? ` · ${s.dnd} marked DND` : ""}{s.excluded ? ` · ${s.excluded} bounced before (left out)` : ""}
                      {s.exists ? " · adds to an existing group" : ""}
                    </p>
                    {s.warnings.map((w) => <div key={w} className="notice warn" style={{ margin: "6px 0 0" }}>{w}</div>)}
                    <details>
                      <summary>Examples</summary>
                      <div className="tablewrap" style={{ maxHeight: 180 }}>
                        <table>
                          <thead><tr><th>Email</th><th>Name</th><th>Company</th><th>City</th></tr></thead>
                          <tbody>{s.sample.map((r) => <tr key={r.email}><td>{r.email}</td><td>{r.name}</td><td>{r.company}</td><td>{r.city}</td></tr>)}</tbody>
                        </table>
                      </div>
                    </details>
                  </div>
                ))}
              </div>
              {check.skipped.length > 0 && <p className="hint">Sheets without email addresses, left out: {check.skipped.join(", ")}</p>}
              {tickedDnd > 0 && (
                <label className="chip" style={{ marginTop: 10 }}>
                  <input type="checkbox" checked={addDnd} onChange={(e) => set({ addDnd: e.target.checked })} />
                  Put the {tickedDnd} address{tickedDnd === 1 ? "" : "es"} marked DND on the do-not-email list
                </label>
              )}
              <div className="actions" style={{ marginTop: 14 }}>
                <button className="btn primary" type="button" disabled={busy || !ticked.length} onClick={() => apply("add")}>Add {tickedEmails} to my list</button>
                <button className="btn" type="button" disabled={busy || !ticked.length} onClick={() => apply("replace")}>Replace my whole list</button>
                <button className="btn" type="button" onClick={() => set({ check: null })}>Cancel</button>
              </div>
            </div>
          )}
          <details>
            <summary>What can my file look like?</summary>
            <ul>
              <li>Any columns: an <b>Email</b> column, or just addresses anywhere in the rows.</li>
              <li><b>Company</b>, <b>Contact name</b> and <b>City</b> are picked up when they clearly belong to the address, for <code>{"{company}"}</code>, <code>{"{first_name}"}</code> and <code>{"{city}"}</code> in templates.</li>
              <li>Rows saying <b>DND</b>, "do not email" or "not interested" can go straight onto the do-not-email list.</li>
              <li>A workbook with several sheets gives one group per sheet; rename them before adding.</li>
            </ul>
            <a className="btn small" href="/api/customers/example">⬇ Download an example file</a>
          </details>
        </div>

        <div className="card">
          <h2>Add one customer</h2>
          <div className="row">
            <label className="field grow"><span>Email</span>
              <input type="email" value={one.email} onChange={(e) => set({ one: { ...one, email: e.target.value } })} placeholder="jane@company.com" /></label>
            <label className="field grow"><span>Group</span>
              <input type="text" list="groupOptions" value={one.group} onChange={(e) => set({ one: { ...one, group: e.target.value } })} placeholder="e.g. Key accounts" /></label>
          </div>
          <div className="row">
            <label className="field grow"><span>Contact name <span className="opt">(optional)</span></span>
              <input type="text" value={one.name} onChange={(e) => set({ one: { ...one, name: e.target.value } })} /></label>
            <label className="field grow"><span>Company <span className="opt">(optional)</span></span>
              <input type="text" value={one.company} onChange={(e) => set({ one: { ...one, company: e.target.value } })} /></label>
            <label className="field grow"><span>City <span className="opt">(optional)</span></span>
              <input type="text" value={one.city} onChange={(e) => set({ one: { ...one, city: e.target.value } })} /></label>
          </div>
          <button className="btn primary" type="button" onClick={() =>
            post("/api/customers/add-one", one)
              .then((r) => { set({ one: { email: "", group: one.group, name: "", company: "", city: "" } }); return after(r.message); })
              .catch((e) => toast(e.message, "err"))
          }>Add customer</button>
        </div>
      </div>

      <div className="card panel fill-col">
        <div className="split">
          <h2>Customers ({total})</h2>
          <div className="inline-form" style={{ marginTop: 0, flex: "0 1 460px" }}>
            <select value={group} style={{ flex: "0 1 170px", width: "auto" }} onChange={(e) => set({ group: e.target.value })} aria-label="Group">
              <option value="">All groups</option>
              {groups.map((g) => <option key={g.name} value={g.name}>{g.name} ({g.count})</option>)}
            </select>
            <input type="text" value={q} onChange={(e) => set({ q: e.target.value })} placeholder="Search email, name, company or city" />
          </div>
        </div>
        <div className="tablewrap grow-list">
          <table>
            <thead><tr><th>Email</th><th>Name</th><th>Company</th><th>Group</th><th></th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.group + r.email}>
                  <td>{r.email}{r.city && <div className="hint" style={{ margin: 0 }}>{r.city}</div>}</td>
                  <td>{r.name}</td><td>{r.company}</td><td>{r.group}</td>
                  <td className="right">
                    <button className="btn small" type="button" onClick={() => {
                      if (window.confirm(`Remove ${r.email} from ${r.group}?`))
                        post("/api/customers/remove", { email: r.email, group: r.group }).then(() => after(`Removed ${r.email}.`)).catch((e) => toast(e.message, "err"));
                    }}>Remove</button>
                  </td>
                </tr>
              ))}
              {rows.length === 0 && <tr><td colSpan={5} className="empty">No customers{q || group ? " match" : " yet"}.</td></tr>}
            </tbody>
          </table>
        </div>
        {total > rows.length && <p className="hint">Showing the first {rows.length}. Search to find others.</p>}
      </div>

      <datalist id="groupOptions">{groups.map((g) => <option key={g.name} value={g.name} />)}</datalist>
    </div>
  );
}
