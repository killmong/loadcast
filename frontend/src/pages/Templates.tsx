import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { del, get, post, upload, fmtSize, type Field } from "../api";
import RichEditor, { type RichEditorHandle } from "../components/RichEditor";
import { useApp } from "../context";
import { useTemplatesStore } from "../store";

const SIGNATURE = "__signature__";
type Tpl = { name: string; subject: string; body: string; fields: Field[]; files: { name: string; size: number }[] };

export default function TemplatesPage() {
  const { me, refresh, toast } = useApp();
  const [params, setParams] = useSearchParams();
  const templates = me.templates || [];
  // with no choice in the address, open the template you had open last (or its unsaved draft)
  const last = useTemplatesStore((s) => s.last);
  const draftKey = useTemplatesStore((s) => s.key);
  const remembered = draftKey ?? last;
  const fallback = remembered === SIGNATURE || remembered === "" && draftKey === "" || templates.includes(remembered) ? remembered : templates[0] || "";
  const current = params.get("signature") ? SIGNATURE : params.get("new") ? "" : params.get("name") || fallback;
  const [tpl, setTpl] = useState<Tpl | null>(null);
  const [name, setName] = useState("");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [loadedKey, setLoadedKey] = useState("");
  const [fields, setFields] = useState<Field[]>([]);
  const [dirty, setDirty] = useState(false);
  const [newField, setNewField] = useState("");
  const [newOpt, setNewOpt] = useState(false);
  const [err, setErr] = useState("");
  const editor = useRef<RichEditorHandle>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const isSig = current === SIGNATURE;
  const isNew = current === "";

  // an unsaved edit is kept in the store, so it is still there after visiting another page
  const saveDraft = (p: { name?: string; subject?: string; body?: string }) => {
    setDirty(true);
    useTemplatesStore.getState().set((d) => ({
      key: current,
      name: p.name ?? (d.key === current ? d.name : name),
      subject: p.subject ?? (d.key === current ? d.subject : subject),
      body: p.body ?? (d.key === current ? d.body : body),
    }));
  };
  const dropDraft = () => useTemplatesStore.getState().set({ key: null, name: "", subject: "", body: "" });

  useEffect(() => {
    useTemplatesStore.getState().set({ last: current });
    setErr("");
    setDirty(false);
    const draft = useTemplatesStore.getState();
    if (draft.key === current) {
      // come back to an unsaved edit
      setName(draft.name);
      setSubject(draft.subject);
      setBody(draft.body);
      setDirty(true);
      setLoadedKey("draft" + Date.now());
      if (current && !isSig) get<Tpl>(`/api/templates/${encodeURIComponent(current)}`).then(setTpl).catch(() => setTpl(null));
      else setTpl(null);
      return;
    }
    if (isSig) {
      get("/api/signature").then((r) => {
        setTpl(null);
        setBody(r.body);
        setLoadedKey("sig" + Date.now());
      });
    } else if (current) {
      get<Tpl>(`/api/templates/${encodeURIComponent(current)}`)
        .then((t) => {
          setTpl(t);
          setName(t.name);
          setSubject(t.subject);
          setBody(t.body);
          setFields(t.fields);
          setLoadedKey(t.name + Date.now());
        })
        .catch((e) => setErr(e.message));
    } else {
      setTpl(null);
      setName("");
      setSubject("");
      setBody("<div>Hi {name|there},</div><div><br></div><div></div>");
      setFields([]);
      setLoadedKey("new" + Date.now());
    }
  }, [current, isSig]);

  // keep the shipment-detail list up to date while typing
  useEffect(() => {
    if (isSig) return;
    const t = window.setTimeout(() => {
      post("/api/templates-fields", { subject, body }).then((r) => setFields(r.fields)).catch(() => {});
    }, 500);
    return () => window.clearTimeout(t);
  }, [subject, body, isSig]);

  const go = (key: string) => {
    if (dirty && !window.confirm("You have unsaved changes. Leave without saving?")) return;
    dropDraft();
    setParams(key === SIGNATURE ? { signature: "1" } : key ? { name: key } : { new: "1" });
  };

  const save = async () => {
    setErr("");
    try {
      if (isSig) {
        await post("/api/signature", { body });
        dropDraft();
        toast("Signature saved.");
      } else {
        const t = await post<Tpl>("/api/templates", { name, subject, body, old_name: tpl?.name });
        dropDraft();
        toast(`Template "${t.name}" saved.`);
        setDirty(false);
        await refresh();
        if (t.name !== current) setParams({ name: t.name });
        else setTpl(t);
      }
      setDirty(false);
      refresh();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const remove = async () => {
    if (!tpl || !window.confirm(`Delete the template "${tpl.name}"? This cannot be undone.`)) return;
    try {
      await del(`/api/templates/${encodeURIComponent(tpl.name)}`);
      dropDraft();
      toast("Template deleted.");
      await refresh();
      setParams({});
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const addFile = async (files: FileList | null) => {
    if (!tpl) return;
    for (const f of Array.from(files || [])) {
      try {
        const r = await upload(`/api/templates/${encodeURIComponent(tpl.name)}/files`, f);
        setTpl({ ...tpl, files: r.files });
      } catch (e) {
        toast((e as Error).message, "err");
      }
    }
  };

  const insertField = () => {
    const n = newField.trim().toLowerCase().replace(/[^a-z0-9_]+/g, "_").replace(/^_+|_+$/g, "");
    if (!n || /^\d/.test(n)) return toast("Type a name for the box, e.g. delivery or weight.", "err");
    editor.current?.insertText(newOpt ? `{${n}|}` : `{${n}}`);
    setNewField("");
  };

  return (
    <div className="card panel fill-page">
      <div className="tpl-layout">
        <div>
          <div className="tpl-list sticky-list">
            <button type="button" className={isSig ? "active" : ""} onClick={() => go(SIGNATURE)}>✎ My signature</button>
            <hr style={{ border: 0, borderTop: "1px solid var(--line)" }} />
            {templates.map((t) => (
              <button key={t} type="button" className={t === current ? "active" : ""} onClick={() => go(t)}>{t}</button>
            ))}
            {isNew && <button type="button" className="active">New template</button>}
          </div>
          <button className="btn small" type="button" style={{ marginTop: 8 }} onClick={() => go("")}>+ New template</button>
        </div>
        <div>
          <h2>{isSig ? "My signature" : isNew ? "New template" : `Template: ${current}`}</h2>
          {isSig && (
            <p className="hint" style={{ margin: "0 0 12px" }}>
              Your signature goes under every email (you can switch it off for a send). Put your sign-off, name, title, phone and MC number here.
              To add a logo, use <b>Picture</b> or paste an image.
            </p>
          )}
          {!isSig && (
            <>
              <label className="field">
                <span>Template name</span>
                <input type="text" maxLength={60} value={name} onChange={(e) => { setName(e.target.value); saveDraft({ name: e.target.value }); }} placeholder="e.g. rate_request" />
                {!isNew && <p className="hint">Changing the name saves a new copy and keeps the old one.</p>}
              </label>
              <label className="field">
                <span>Subject</span>
                <input type="text" value={subject} onChange={(e) => { setSubject(e.target.value); saveDraft({ subject: e.target.value }); }} placeholder="e.g. Rate request - Port of {port} - {equipment}" />
              </label>
            </>
          )}
          <div className="field">
            <span>{isSig ? "Signature" : "Email text"}</span>
            <RichEditor ref={editor} html={body} resetKey={loadedKey} minHeight={isSig ? 160 : undefined} onChange={(h) => { setBody(h); saveDraft({ body: h }); }} />
          </div>
          {!isSig && (
            <>
              <div className="insert">
                Filled in for each person:
                {["{name|there}", "{first_name|there}", "{company|your company}", "{city|}", "{port}", "{service}", "{group}", "{email}"].map((x) => (
                  <button key={x} className="btn small" type="button" onClick={() => editor.current?.insertText(x)}>{x}</button>
                ))}
              </div>
              <div className="insert">
                Shipment detail box:
                <input type="text" value={newField} onChange={(e) => setNewField(e.target.value)} onKeyDown={(e) => e.key === "Enter" && insertField()} placeholder="e.g. delivery, weight" />
                <label className="chip" style={{ padding: "3px 10px" }} title="The box may be left empty; then the whole line is left out of the email">
                  <input type="checkbox" checked={newOpt} onChange={(e) => setNewOpt(e.target.checked)} /> optional
                </label>
                <button className="btn small" type="button" onClick={insertField}>Insert</button>
              </div>
              {fields.length > 0 && (
                <p className="hint">Boxes to fill in when sending: {fields.map((f) => f.label + (f.optional ? " (optional)" : "")).join(", ")}</p>
              )}
              <details className="hint">
                <summary>How do these work?</summary>
                <ul>
                  <li><code>{"{delivery}"}</code> becomes a box on the Send emails page, which you fill in for each shipment.</li>
                  <li><code>{"{notes|}"}</code> is an <b>optional</b> box: leave it empty and that whole line (or table row) is left out of the email.</li>
                  <li><code>{"{pickup_date|ASAP}"}</code> is optional too: left empty, the email says "ASAP".</li>
                  <li><code>{"{port}"}</code> becomes "Savannah, GA", <code>{"{service}"}</code> becomes "Hazmat".</li>
                  <li>For customers: <code>{"{first_name}"}</code>, <code>{"{company}"}</code> and <code>{"{city}"}</code> come from the customer list, <code>{"{group}"}</code> is their group. Give them a fallback, e.g. <code>{"{company|your company}"}</code>, for people without one.</li>
                  <li><code>{"{name}"}</code> is the carrier's name when known, so write <code>{"Hi {name|there},"}</code> to get "Hi there," when there is no name.</li>
                </ul>
              </details>
              {tpl && (
                <div className="field" style={{ marginTop: 12 }}>
                  <span>Files always attached with this template</span>
                  <div className="chips">
                    {tpl.files.map((f) => (
                      <span key={f.name} className="file-chip">
                        {f.name} <span className="muted">{fmtSize(f.size)}</span>
                        <button type="button" title="Remove" onClick={() =>
                          del(`/api/templates/${encodeURIComponent(tpl.name)}/files/${encodeURIComponent(f.name)}`).then((r) => setTpl({ ...tpl, files: r.files })).catch((e) => toast(e.message, "err"))
                        }>×</button>
                      </span>
                    ))}
                  </div>
                  <div className="actions">
                    <button className="btn small" type="button" onClick={() => fileInput.current?.click()}>+ Add a file</button>
                    <span className="hint" style={{ margin: 0 }}>For example your rate sheet or company profile. Up to 3 MB in total.</span>
                  </div>
                  <input ref={fileInput} type="file" multiple className="hidden" onChange={(e) => { addFile(e.target.files); e.target.value = ""; }} />
                </div>
              )}
              {isNew && <p className="hint">Save the template first, then you can attach files to it.</p>}
            </>
          )}
          {err && <div className="notice err">{err}</div>}
          <div className="actions" style={{ marginTop: 12 }}>
            <button className="btn primary" type="button" onClick={save}>{isSig ? "Save signature" : "Save template"}</button>
            {tpl && <button className="btn danger" type="button" onClick={remove}>Delete template</button>}
            {dirty && <span className="muted">Unsaved changes (kept if you switch pages)</span>}
          </div>
        </div>
      </div>
    </div>
  );
}
