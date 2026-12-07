import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";

// An Outlook-style editor: fonts, sizes, bold, colours, lists, links and pictures.
// It edits plain HTML; the server cleans it (sanitizes) on save.

export type RichEditorHandle = {
  insertText: (text: string) => void;
  focus: () => void;
};

type Props = {
  html: string; // initial content; changing `resetKey` reloads it
  resetKey: string;
  onChange: (html: string) => void;
  minHeight?: number;
};

const MAX_PICTURE = 1024 * 1024;

const RichEditor = forwardRef<RichEditorHandle, Props>(function RichEditor({ html, resetKey, onChange, minHeight }, ref) {
  const el = useRef<HTMLDivElement>(null);
  const saved = useRef<Range | null>(null);
  const picked = useRef<HTMLImageElement | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const [linkOpen, setLinkOpen] = useState(false);
  const [linkUrl, setLinkUrl] = useState("");
  const [msg, setMsg] = useState("");

  useEffect(() => {
    if (el.current) el.current.innerHTML = html || "";
    document.execCommand("defaultParagraphSeparator", false, "div");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resetKey]);

  const changed = () => onChange(el.current?.innerHTML || "");

  const saveSel = () => {
    const s = window.getSelection();
    if (s && s.rangeCount && el.current?.contains(s.anchorNode)) saved.current = s.getRangeAt(0).cloneRange();
  };
  const restoreSel = () => {
    el.current?.focus();
    const s = window.getSelection();
    if (saved.current && s) {
      s.removeAllRanges();
      s.addRange(saved.current);
    }
  };

  const exec = (cmd: string, value?: string) => {
    restoreSel();
    document.execCommand("styleWithCSS", false, String(cmd === "hiliteColor"));
    document.execCommand(cmd, false, value);
    saveSel();
    changed();
  };

  useImperativeHandle(ref, () => ({
    insertText(text: string) {
      restoreSel();
      document.execCommand("insertText", false, text);
      saveSel();
      changed();
    },
    focus() {
      el.current?.focus();
    },
  }));

  const insertPicture = (file: File) => {
    if (!/^image\/(png|jpe?g|gif)$/.test(file.type)) return setMsg("Use a PNG, JPG or GIF picture.");
    if (file.size > MAX_PICTURE) return setMsg("That picture is over 1 MB. Use a smaller one (a logo is usually under 100 KB).");
    const reader = new FileReader();
    reader.onload = () => {
      exec("insertHTML", `<img src="${reader.result}" alt="" style="max-width:220px">`);
      setMsg("");
    };
    reader.readAsDataURL(file);
  };

  const resizePicked = (factor: number) => {
    const img = picked.current;
    if (!img || !el.current?.contains(img)) return setMsg("Click a picture in the email first.");
    const w = Math.max(24, Math.round((img.width || 200) * factor));
    img.style.maxWidth = "";
    img.style.width = w + "px";
    img.removeAttribute("width");
    img.removeAttribute("height");
    changed();
  };

  const addLink = () => {
    let url = linkUrl.trim();
    if (!url) return;
    if (/^[^@\s]+@[^@\s]+\.[a-z]{2,}$/i.test(url)) url = "mailto:" + url;
    else if (!/^(https?:|mailto:|tel:)/i.test(url)) url = "https://" + url;
    const s = saved.current;
    if (s && s.collapsed) exec("insertHTML", `<a href="${url.replace(/"/g, "&quot;")}">${linkUrl.trim().replace(/</g, "&lt;")}</a>`);
    else exec("createLink", url);
    setLinkOpen(false);
    setLinkUrl("");
  };

  return (
    <div>
      <div className="toolbar" onMouseDown={(e) => (e.target as HTMLElement).tagName === "BUTTON" && e.preventDefault()}>
        <select title="Font" value="" onChange={(e) => e.target.value && exec("fontName", e.target.value)}>
          <option value="">Font</option>
          {["Calibri", "Arial", "Verdana", "Tahoma", "Georgia", "Times New Roman", "Courier New"].map((f) => (
            <option key={f}>{f}</option>
          ))}
        </select>
        <select title="Size" value="" onChange={(e) => e.target.value && exec("fontSize", e.target.value)}>
          <option value="">Size</option>
          <option value="2">Small</option>
          <option value="3">Normal</option>
          <option value="4">Large</option>
          <option value="5">Larger</option>
          <option value="6">Huge</option>
        </select>
        <span className="sep" />
        <button type="button" title="Bold (Ctrl+B)" onClick={() => exec("bold")}><b>B</b></button>
        <button type="button" title="Italic (Ctrl+I)" onClick={() => exec("italic")}><i>I</i></button>
        <button type="button" title="Underline (Ctrl+U)" onClick={() => exec("underline")}><u>U</u></button>
        <button type="button" title="Strikethrough" onClick={() => exec("strikeThrough")}><s>S</s></button>
        <label title="Text colour">
          A <input type="color" defaultValue="#c00000" onChange={(e) => exec("foreColor", e.target.value)} />
        </label>
        <label title="Highlight">
          Mark <input type="color" defaultValue="#ffff00" onChange={(e) => exec("hiliteColor", e.target.value)} />
        </label>
        <span className="sep" />
        <button type="button" title="Bullet list" onClick={() => exec("insertUnorderedList")}>• List</button>
        <button type="button" title="Numbered list" onClick={() => exec("insertOrderedList")}>1. List</button>
        <button type="button" title="Align left" onClick={() => exec("justifyLeft")}>Left</button>
        <button type="button" title="Center" onClick={() => exec("justifyCenter")}>Center</button>
        <span className="sep" />
        <button type="button" title="Add a link" onClick={() => { saveSel(); setLinkOpen(true); }}>Link</button>
        <button type="button" title="Insert a picture, e.g. your logo" onClick={() => { saveSel(); fileInput.current?.click(); }}>Picture</button>
        <button type="button" title="Make the clicked picture smaller" onClick={() => resizePicked(0.8)}>Pic −</button>
        <button type="button" title="Make the clicked picture bigger" onClick={() => resizePicked(1.25)}>Pic +</button>
        <button type="button" title="Remove formatting from the selected text" onClick={() => exec("removeFormat")}>Clear format</button>
      </div>
      <div
        ref={el}
        className="editor"
        contentEditable
        suppressContentEditableWarning
        spellCheck
        style={minHeight ? { minHeight } : undefined}
        onInput={changed}
        onKeyUp={saveSel}
        onMouseUp={saveSel}
        onBlur={saveSel}
        onClick={(e) => {
          const t = e.target as HTMLElement;
          el.current?.querySelectorAll("img.picked").forEach((i) => i.classList.remove("picked"));
          if (t.tagName === "IMG") {
            picked.current = t as HTMLImageElement;
            t.classList.add("picked");
          }
        }}
        onPaste={(e) => {
          const img = Array.from(e.clipboardData.files).find((f) => f.type.startsWith("image/"));
          if (img) {
            e.preventDefault();
            saveSel();
            insertPicture(img);
          }
        }}
      />
      <input
        ref={fileInput}
        type="file"
        accept="image/png,image/jpeg,image/gif"
        className="hidden"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) insertPicture(f);
          e.target.value = "";
        }}
      />
      {linkOpen && (
        <div className="inline-form">
          <input
            type="text"
            autoFocus
            value={linkUrl}
            onChange={(e) => setLinkUrl(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && addLink()}
            placeholder="https://www.yourcompany.com  or  you@yourcompany.com"
          />
          <button className="btn small" type="button" onClick={addLink}>Add link</button>
          <button className="btn small" type="button" onClick={() => setLinkOpen(false)}>Cancel</button>
        </div>
      )}
      {msg && <div className="notice warn">{msg}</div>}
    </div>
  );
});

export default RichEditor;
