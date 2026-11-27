import { useState } from "react";
import { useAuth, useApiGuard } from "../auth/AuthContext";
import type { SearchHit } from "../api/types";

export default function SearchPage() {
  const { api } = useAuth();
  const guard = useApiGuard();
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const go = async () => {
    setBusy(true); setErr(null);
    try {
      setHits((await api!.search(q, 10)).hits);
    } catch (e) { try { guard(e); } catch (e2) { setErr((e2 as Error).message); } }
    finally { setBusy(false); }
  };

  return (
    <>
      <h1>Search</h1>
      <p className="sub">Direct semantic search over the tenant corpus — raw evidence, no generation.</p>
      <div className="card">
        <div className="row">
          <div style={{ flex: 4 }}>
            <input value={q} onChange={(e) => setQ(e.target.value)}
                   onKeyDown={(e) => e.key === "Enter" && go()}
                   placeholder="e.g. encryption standards data at rest" />
          </div>
          <div className="narrow"><button onClick={go} disabled={busy || !q.trim()}>Search</button></div>
        </div>
        {err && <div className="error">{err}</div>}
      </div>

      {hits && (
        <div className="card">
          <h2 style={{ marginTop: 0 }}>{hits.length} hit(s)</h2>
          {hits.map((h) => (
            <div key={h.doc_id} className="answer-box" style={{ marginBottom: 10 }}>
              <div className="row" style={{ alignItems: "center" }}>
                <b>{h.title}</b>
                <span className="mono muted">{h.source_type}</span>
                <div style={{ width: 140 }}><div className="bar"><i style={{ width: `${h.score * 100}%` }} /></div></div>
                <span className="mono">{(h.score * 100).toFixed(0)}%</span>
              </div>
              <div className="muted" style={{ marginTop: 6 }}>{h.snippet}</div>
            </div>
          ))}
          {hits.length === 0 && <p className="muted">No documents matched.</p>}
        </div>
      )}
    </>
  );
}
