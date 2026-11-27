import { useCallback, useEffect, useState } from "react";
import { useAuth, useApiGuard } from "../auth/AuthContext";
import { Conf, StatusPill } from "../components/ui";
import type { Artifact, QueryResult } from "../api/types";

export default function QueryPage() {
  const { api } = useAuth();
  const guard = useApiGuard();
  const [q, setQ] = useState("");
  const [res, setRes] = useState<QueryResult | null>(null);
  const [arts, setArts] = useState<Artifact[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadArts = useCallback(() => {
    api!.listArtifacts().then((p) => setArts(p.items)).catch(() => {});
  }, [api]);
  useEffect(loadArts, [loadArts]);

  const ask = async () => {
    setBusy(true); setErr(null);
    try {
      setRes(await api!.query(q));
      loadArts();
    } catch (e) { try { guard(e); } catch (e2) { setErr((e2 as Error).message); } }
    finally { setBusy(false); }
  };

  const review = async (id: string, decision: "approved" | "rejected") => {
    try { await api!.reviewArtifact(id, decision); loadArts(); }
    catch (e) { try { guard(e); } catch (e2) { setErr((e2 as Error).message); } }
  };

  return (
    <>
      <h1>Ask & Review</h1>
      <p className="sub">Grounded Q&A over your corpus. Every answer is a <b>proposal</b>
        with citations — nothing is trusted until a reviewer signs off.</p>

      <div className="card">
        <div className="row">
          <div style={{ flex: 4 }}>
            <textarea rows={2} value={q} onChange={(e) => setQ(e.target.value)}
                      placeholder="e.g. How are large dealer orders that fail automatic release handled?" />
          </div>
          <div className="narrow"><button onClick={ask} disabled={busy || !q.trim()}>
            {busy ? "Thinking…" : "Ask"}</button></div>
        </div>
        {err && <div className="error">{err}</div>}

        {res && !res.grounded && <div className="error">Refusal — {res.message}</div>}
        {res?.grounded && res.artifact && (
          <div className="answer-box" style={{ marginTop: 14 }}>
            <div className="row" style={{ alignItems: "center" }}>
              <StatusPill status={res.artifact.status} />
              <span className="mono muted">grounding <Conf value={res.artifact.grounding_score} /></span>
              <span className="mono muted">{res.artifact.provider}/{res.artifact.model}</span>
            </div>
            <p style={{ marginTop: 10 }}>{res.artifact.statement}</p>
            {res.artifact.citations.map((c, i) => (
              <div key={i} className="cite"><b>{c.title}</b> ({c.score.toFixed(2)}) — {c.snippet.slice(0, 160)}</div>
            ))}
            <div className="row" style={{ marginTop: 10 }}>
              <button className="ok sm" onClick={() => review(res.artifact!.artifact_id, "approved")}>Approve</button>
              <button className="danger sm" onClick={() => review(res.artifact!.artifact_id, "rejected")}>Reject</button>
            </div>
          </div>
        )}
      </div>

      <div className="card">
        <h2 style={{ marginTop: 0 }}>Recent artifacts ({arts.length})</h2>
        <table>
          <thead><tr><th>Statement</th><th>Provider</th><th>Grounding</th><th>Status</th><th></th></tr></thead>
          <tbody>
            {arts.map((a) => (
              <tr key={a.artifact_id}>
                <td style={{ maxWidth: 420 }}>
                  <details><summary>{a.statement.slice(0, 90)}…</summary>
                    <div className="answer-box">{a.statement}</div>
                    {a.citations.map((c, i) => (
                      <div key={i} className="cite"><b>{c.title}</b> — {c.snippet.slice(0, 120)}</div>))}
                  </details>
                </td>
                <td className="mono muted">{a.provider}</td>
                <td><Conf value={a.grounding_score} /></td>
                <td><StatusPill status={a.status} /></td>
                <td className="narrow">
                  {a.status === "proposed" && (<>
                    <button className="ok sm" onClick={() => review(a.artifact_id, "approved")}>✓</button>{" "}
                    <button className="danger sm" onClick={() => review(a.artifact_id, "rejected")}>✗</button>
                  </>)}
                  {a.reviewed_by && <span className="muted mono" style={{ fontSize: 11 }}>by {a.reviewed_by}</span>}
                </td>
              </tr>
            ))}
            {arts.length === 0 && <tr><td colSpan={5} className="muted">No artifacts yet — ask a question.</td></tr>}
          </tbody>
        </table>
      </div>
    </>
  );
}
