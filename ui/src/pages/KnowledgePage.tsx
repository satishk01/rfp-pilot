import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useAuth, useApiGuard } from "../auth/AuthContext";
import type { EntityIndex, Lineage, LineageNode } from "../api/types";

const TYPE_COLOR: Record<string, string> = {
  project: "#6366f1", question: "#0ea5e9", document: "#10b981",
  upload: "#059669", library: "#f59e0b", artifact: "#a855f7",
  actor: "#64748b",
};

const REL_LABEL: Record<string, string> = {
  has_question: "has", shredded_to: "shredded →", evidence_for: "evidence →",
  auto_filled: "auto-fill →", promoted_to: "promoted →", contains: "contains →",
  assigned: "assigned →", reviewed: "reviewed →",
};

/* Deterministic layered layout: edges flow left→right.
   layer(n) = longest directed path from any source — cycles are ignored after
   one relaxation pass (provenance graphs are effectively DAGs). */
function layout(g: Lineage) {
  const layer: Record<string, number> = {};
  g.nodes.forEach((n) => (layer[n.id] = 0));
  for (let i = 0; i < g.nodes.length; i++)
    g.edges.forEach((e) => {
      if (e.src in layer && e.dst in layer)
        layer[e.dst] = Math.max(layer[e.dst], layer[e.src] + 1);
    });
  const cols = new Map<number, LineageNode[]>();
  g.nodes.forEach((n) => {
    const l = layer[n.id];
    if (!cols.has(l)) cols.set(l, []);
    cols.get(l)!.push(n);
  });
  const COL_W = 300, ROW_H = 110, X0 = 30, Y0 = 30;
  const pos: Record<string, { x: number; y: number }> = {};
  const minLayer = Math.min(...g.nodes.map((n) => layer[n.id]), 0);
  for (const [l, ns] of cols) {
    const col = l - minLayer;
    ns.forEach((n, i) => (pos[n.id] = { x: X0 + col * COL_W, y: Y0 + i * ROW_H }));
  }
  const width = X0 * 2 + (Math.max(...cols.keys()) - minLayer + 1) * COL_W;
  const height = Y0 * 2 + Math.max(...[...cols.values()].map((ns) => ns.length)) * ROW_H;
  return { pos, width, height, layer, minLayer };
}

function GraphView({ g }: { g: Lineage }) {
  const { pos, width, height } = useMemo(() => layout(g), [g]);
  const NW = 260, NH = 64;
  return (
    <svg width="100%" height={height} viewBox={`0 0 ${width} ${height}`}
         style={{ background: "var(--panel)", borderRadius: 8, border: "1px solid var(--border)" }}>
      <defs>
        <marker id="arr" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
          <path d="M0,0 L8,4 L0,8 Z" fill="#94a3b8" />
        </marker>
      </defs>
      {g.edges.map((e, i) => {
        const a = pos[e.src], b = pos[e.dst];
        if (!a || !b) return null;
        const x1 = a.x + NW, y1 = a.y + NH / 2, x2 = b.x, y2 = b.y + NH / 2;
        const mx = (x1 + x2) / 2;
        return (
          <g key={i}>
            <path d={`M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`}
                  fill="none" stroke="#94a3b8" strokeWidth="1.4"
                  markerEnd="url(#arr)" />
            <text x={mx} y={(y1 + y2) / 2 - 4} fontSize="10" fill="#64748b"
                  textAnchor="middle">{REL_LABEL[e.rel] ?? e.rel}</text>
          </g>
        );
      })}
      {g.nodes.map((n) => {
        const p = pos[n.id];
        const focus = n.id === g.id;
        return (
          <g key={n.id}>
            <rect x={p.x} y={p.y} width={NW} height={NH} rx={8}
                  fill={focus ? "#eff6ff" : "#fff"}
                  stroke={TYPE_COLOR[n.type] ?? "#94a3b8"}
                  strokeWidth={focus ? 2.5 : 1.5} />
            <rect x={p.x} y={p.y} width={NW} height={20} rx={8}
                  fill={TYPE_COLOR[n.type] ?? "#94a3b8"} opacity={0.14} />
            <text x={p.x + 8} y={p.y + 14} fontSize="10" fontWeight={700}
                  fill={TYPE_COLOR[n.type] ?? "#475569"}>{n.type.toUpperCase()}</text>
            <text x={p.x + 8} y={p.y + 38} fontSize="11.5" fill="#0f172a">
              {n.label.length > 38 ? n.label.slice(0, 38) + "…" : n.label}
            </text>
            {"status" in n.meta && (
              <text x={p.x + 8} y={p.y + 55} fontSize="10" fill="#64748b">
                {String(n.meta.status ?? "")}</text>)}
          </g>
        );
      })}
    </svg>
  );
}

export default function KnowledgePage() {
  const { api } = useAuth();
  const guard = useApiGuard();
  const { kind, id } = useParams();
  const [entities, setEntities] = useState<EntityIndex[] | null>(null);
  const [graph, setGraph] = useState<Lineage | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(() => {
    if (kind && id) {
      api!.getLineage(kind, id).then(setGraph)
        .catch((e) => { try { guard(e); } catch (e2) { setErr((e2 as Error).message); } });
    } else {
      api!.getEntities().then((r) => setEntities(r.items))
        .catch((e) => { try { guard(e); } catch (e2) { setErr((e2 as Error).message); } });
    }
  }, [api, kind, id]);
  useEffect(load, [load]);

  if (err) return <div className="error">{err}</div>;

  if (kind && id) {
    if (!graph) return <p className="muted">Loading lineage…</p>;
    return (
      <>
        <p className="muted"><Link to="/knowledge">← Knowledge</Link></p>
        <h1>Lineage — {graph.kind}</h1>
        <p className="sub">Provenance graph — every edge reconstructed from real
          platform state (citations, history, links). Left → right = flow of evidence.</p>
        <GraphView g={graph} />
      </>
    );
  }

  const selEntity = entities?.find((e) => e.entity === sel) ?? null;
  return (
    <>
      <h1>Knowledge</h1>
      <p className="sub">Named things found across your corpus, library, and
        projects — click one to see everything connected to it.</p>
      {!entities ? <p className="muted">Loading…</p> : (
        <div className="row" style={{ alignItems: "start" }}>
          <div className="card" style={{ flex: 1 }}>
            <table>
              <thead><tr><th>Entity</th><th>Mentions</th><th>Docs</th><th>Library</th><th>Questions</th></tr></thead>
              <tbody>
                {entities.map((e) => (
                  <tr key={e.entity} onClick={() => setSel(e.entity)}
                      style={{ cursor: "pointer", background: sel === e.entity ? "#eff6ff" : undefined }}>
                    <td><b>{e.entity}</b></td><td>{e.count}</td>
                    <td>{e.docs.length}</td><td>{e.library.length}</td>
                    <td>{e.questions.length}</td>
                  </tr>
                ))}
                {entities.length === 0 &&
                  <tr><td colSpan={5} className="muted">No entities yet — ingest documents.</td></tr>}
              </tbody>
            </table>
          </div>
          {selEntity && (
            <div className="card" style={{ flex: 1 }}>
              <h2 style={{ marginTop: 0 }}>{selEntity.entity}</h2>
              {selEntity.library.length > 0 && (
                <><h3>Library answers</h3>
                  {selEntity.library.map((aid) => (
                    <div key={aid} className="row" style={{ justifyContent: "space-between" }}>
                      <span className="mono" style={{ fontSize: 12 }}>{aid.slice(0, 8)}…</span>
                      <Link to={`/knowledge/lineage/library/${aid}`}>lineage →</Link>
                    </div>))}</>)}
              {selEntity.questions.length > 0 && (
                <><h3>Project questions</h3>
                  {selEntity.questions.map((qr) => (
                    <div key={qr.question_id} className="row" style={{ justifyContent: "space-between" }}>
                      <span className="mono" style={{ fontSize: 12 }}>{qr.question_id.slice(0, 8)}…</span>
                      <Link to={`/knowledge/lineage/question/${qr.question_id}`}>lineage →</Link>
                    </div>))}</>)}
              {selEntity.docs.length > 0 && (
                <><h3>Corpus documents</h3>
                  {selEntity.docs.slice(0, 10).map((d) => (
                    <div key={d} className="row" style={{ justifyContent: "space-between" }}>
                      <span className="mono" style={{ fontSize: 12 }}>{d.slice(0, 8)}…</span>
                      <Link to={`/knowledge/lineage/document/${d}`}>lineage →</Link>
                    </div>))}</>)}
            </div>
          )}
        </div>
      )}
    </>
  );
}
