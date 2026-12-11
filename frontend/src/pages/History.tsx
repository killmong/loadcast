import { Fragment, useEffect, useState } from "react";
import { get, fmtDate } from "../api";

type Campaign = { campaign: string; sent: number; failed: number; first: string; last: string };
type Row = { at: string; email: string; port: string; services: string; status: string; detail: string };

export default function HistoryPage() {
  const [data, setData] = useState<{ campaigns: Campaign[]; sent_today: number; cap: number } | null>(null);
  const [open, setOpen] = useState("");
  const [rows, setRows] = useState<Row[]>([]);
  const [err, setErr] = useState("");

  const load = () => get("/api/history").then(setData).catch((e) => setErr(e.message));
  useEffect(() => {
    load();
  }, []);

  const toggle = (c: string) => {
    if (open === c) return setOpen("");
    setOpen(c);
    setRows([]);
    get("/api/history/campaign", { name: c }).then((r) => setRows(r.rows)).catch((e) => setErr(e.message));
  };

  const downloadCsv = (c: string) => {
    const esc = (v: string) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const lines = [["time", "email", "port", "services", "status", "detail"].join(",")].concat(
      rows.map((r) => [fmtDate(r.at), r.email, r.port, r.services, r.status, r.detail].map(esc).join(",")),
    );
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob(["﻿" + lines.join("\r\n")], { type: "text/csv" }));
    a.download = c.replace(/[^\w-]+/g, "_").slice(0, 80) + ".csv";
    a.click();
  };

  return (
    <div className="card">
      <div className="split" style={{ marginBottom: 8 }}>
        <h2>What you have sent</h2>
        <button className="btn small" type="button" onClick={load}>Refresh</button>
      </div>
      {err && <div className="notice err">{err}</div>}
      {data && <p className="hint">Today: {data.sent_today} of {data.cap} sent.</p>}
      {data && data.campaigns.length === 0 && <div className="empty">Nothing sent yet.</div>}
      {data && data.campaigns.length > 0 && (
        <div className="tablewrap" style={{ maxHeight: "none" }}>
          <table>
            <thead><tr><th>Campaign</th><th className="num">Sent</th><th className="num">Failed</th><th>Last sent</th><th></th></tr></thead>
            <tbody>
              {data.campaigns.map((c) => (
                <Fragment key={c.campaign}>
                  <tr>
                    <td>{c.campaign}</td>
                    <td className="num">{c.sent}</td>
                    <td className="num">{c.failed || ""}</td>
                    <td className="nowrap">{fmtDate(c.last)}</td>
                    <td className="right"><button className="btn small" type="button" onClick={() => toggle(c.campaign)}>{open === c.campaign ? "Hide" : "Details"}</button></td>
                  </tr>
                  {open === c.campaign && (
                    <tr>
                      <td colSpan={5} style={{ background: "var(--subtle)" }}>
                        <div className="actions" style={{ margin: "0 0 6px" }}>
                          <button className="btn small" type="button" disabled={!rows.length} onClick={() => downloadCsv(c.campaign)}>⬇ Download as CSV</button>
                        </div>
                        <table>
                          <thead><tr><th>Time</th><th>Email</th><th>Services</th><th>Status</th></tr></thead>
                          <tbody>
                            {rows.map((r, i) => (
                              <tr key={i}>
                                <td className="nowrap">{fmtDate(r.at)}</td>
                                <td>{r.email}</td>
                                <td>{r.services}</td>
                                <td>{r.status === "sent" ? <span className="st send">sent</span> : <span className="st later" title={r.detail}>failed: {r.detail}</span>}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
