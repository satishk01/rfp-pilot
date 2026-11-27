import { useEffect, useState } from "react";
import { useAuth, useApiGuard } from "../auth/AuthContext";
import type { Health, Metrics, Providers } from "../api/types";

export default function DashboardPage() {
  const { api } = useAuth();
  const guard = useApiGuard();
  const [health, setHealth] = useState<Health | null>(null);
  const [prov, setProv] = useState<Providers | null>(null);
  const [m, setM] = useState<Metrics | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api!.health(), api!.providers(), api!.metrics()])
      .then(([h, p, mm]) => { setHealth(h); setProv(p); setM(mm); })
      .catch((e) => { try { guard(e); } catch (e2) { setErr((e2 as Error).message); } });
  }, [api]);

  if (err) return <div className="error">{err}</div>;

  return (
    <>
      <h1>Dashboard</h1>
      <p className="sub">Platform status, active vendors, and tenant metrics.</p>

      <div className="grid cols-4">
        <div className="card"><div className="stat">{m?.documents ?? "—"}</div><div className="stat-label">Documents</div></div>
        <div className="card"><div className="stat">{m?.library_answers ?? "—"}</div><div className="stat-label">Library Answers</div></div>
        <div className="card"><div className="stat">{m?.projects ?? "—"}</div><div className="stat-label">Projects</div></div>
        <div className="card"><div className="stat">{m ? `${Math.round(m.approval_rate * 100)}%` : "—"}</div><div className="stat-label">Approval Rate</div></div>
      </div>

      <div className="grid cols-2" style={{ marginTop: 14 }}>
        <div className="card">
          <h2 style={{ marginTop: 0 }}>Active vendors</h2>
          {health && (
            <table>
              <tbody>
                <tr><td className="muted">LLM</td><td className="mono">{health.llm_provider}
                  <span className={`pill ${health.llm_data_boundary === "private" ? "ok" : "warn"}`} style={{ marginLeft: 8 }}>
                    {health.llm_data_boundary}</span></td></tr>
                <tr><td className="muted">Embeddings</td><td className="mono">{health.embedding_provider}</td></tr>
                <tr><td className="muted">Vector store</td><td className="mono">{health.retrieval_backend}</td></tr>
                <tr><td className="muted">Rate limit</td><td className="mono">{health.rate_limit_rpm || "off"} rpm</td></tr>
                <tr><td className="muted">Version</td><td className="mono">{health.version}</td></tr>
              </tbody>
            </table>
          )}
        </div>
        <div className="card">
          <h2 style={{ marginTop: 0 }}>Tenant metrics</h2>
          {m && (
            <table><tbody>
              <tr><td className="muted">Tenant</td><td className="mono">{m.tenant}</td></tr>
              <tr><td className="muted">Project questions</td><td>{m.project_questions} ({m.project_questions_approved} approved)</td></tr>
              <tr><td className="muted">Library reuse</td><td>{m.library_reuse_total} auto-fills</td></tr>
              <tr><td className="muted">Artifacts</td><td>{m.artifacts_approved}/{m.artifacts_total} approved</td></tr>
              <tr><td className="muted">Avg grounding</td><td className="mono">{m.avg_grounding_score}</td></tr>
            </tbody></table>
          )}
        </div>
      </div>

      {prov && (
        <div className="card">
          <h2 style={{ marginTop: 0 }}>Available vendors & backends</h2>
          <div className="grid cols-3">
            <div><div className="stat-label">LLMs</div>{prov.llms.map(x => <div key={x} className="mono">{x}</div>)}</div>
            <div><div className="stat-label">Embeddings</div>{prov.embeddings.map(x => <div key={x} className="mono">{x}</div>)}</div>
            <div><div className="stat-label">Vector stores</div>{prov.retrieval_backends.map(x => <div key={x} className="mono">{x}</div>)}</div>
          </div>
        </div>
      )}
    </>
  );
}
