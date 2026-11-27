import { useCallback, useEffect, useState } from "react";
import { useAuth, useApiGuard } from "../auth/AuthContext";
import type { DocInfo, UploadResult } from "../api/types";

export default function DocumentsPage() {
  const { api } = useAuth();
  const guard = useApiGuard();
  const [docs, setDocs] = useState<DocInfo[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [upload, setUpload] = useState<UploadResult | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [stype, setStype] = useState("rfp_doc");
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    api!.listDocuments().then((p) => setDocs(p.items))
      .catch((e) => { try { guard(e); } catch (e2) { setErr((e2 as Error).message); } });
  }, [api]);
  useEffect(load, [load]);

  const doUpload = async () => {
    if (!file) return;
    setBusy(true); setErr(null);
    try {
      setUpload(await api!.uploadDocument(file, stype));
      load();
    } catch (e) {
      try { guard(e); } catch (e2) { setErr((e2 as Error).message); }
    } finally { setBusy(false); }
  };

  const del = async (id: string) => {
    try { await api!.deleteDocument(id); load(); }
    catch (e) { try { guard(e); } catch (e2) { setErr((e2 as Error).message); } }
  };

  return (
    <>
      <h1>Documents</h1>
      <p className="sub">Upload RFPs and reference docs — pdf, docx, xlsx, csv, txt. Files are
        parsed, chunked, and embedded into the tenant corpus.</p>

      <div className="card">
        <div className="row">
          <div><label>File</label>
            <input type="file" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></div>
          <div><label>Source type</label>
            <select value={stype} onChange={(e) => setStype(e.target.value)}>
              {["rfp_doc", "policy", "past_proposal", "product_doc", "security", "pricing", "other"]
                .map(s => <option key={s}>{s}</option>)}
            </select></div>
          <div className="narrow"><button onClick={doUpload} disabled={!file || busy}>
            {busy ? "Uploading…" : "Upload & index"}</button></div>
        </div>
        {err && <div className="error">{err}</div>}
        {upload && (
          <div className="notice">
            <b>{upload.filename}</b> ({upload.content_type}{upload.pages ? `, ${upload.pages} pages` : ""})
            → {upload.chunks} chunk(s) indexed.
            Extraction preview: <b>{upload.extraction_preview.total as number}</b> requirements
            {upload.deadlines_found.length > 0 && <> · deadlines: {upload.deadlines_found.join(", ")}</>}
            <div className="mono muted">upload_id: {upload.upload_id}</div>
          </div>
        )}
      </div>

      <div className="card">
        <h2 style={{ marginTop: 0 }}>Indexed chunks ({docs.length})</h2>
        <table>
          <thead><tr><th>Title</th><th>Type</th><th>Chunk</th><th>Preview</th><th></th></tr></thead>
          <tbody>
            {docs.map((d) => (
              <tr key={d.doc_id}>
                <td>{d.title}</td>
                <td className="mono">{d.source_type}</td>
                <td className="mono muted">
                  {typeof d.metadata.chunk === "number"
                    ? `${(d.metadata.chunk as number) + 1}/${d.metadata.total_chunks}` : "—"}
                </td>
                <td className="muted" style={{ maxWidth: 420 }}>
                  <details><summary>{d.text_preview.slice(0, 80)}…</summary>
                    <div className="answer-box">{d.text_preview}</div></details>
                </td>
                <td><button className="danger sm" onClick={() => del(d.doc_id)}>Delete</button></td>
              </tr>
            ))}
            {docs.length === 0 && <tr><td colSpan={5} className="muted">No documents yet.</td></tr>}
          </tbody>
        </table>
      </div>
    </>
  );
}
