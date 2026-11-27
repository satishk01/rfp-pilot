import { useCallback, useEffect, useState } from "react";
import { useAuth, useApiGuard } from "../auth/AuthContext";
import { Pill } from "../components/ui";
import type { AuditEntry } from "../api/types";

export default function AuditPage() {
  const { api } = useAuth();
  const guard = useApiGuard();
  const [entries, setEntries] = useState<AuditEntry[]>([]);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(() => {
    api!.audit().then((r) => setEntries([...r.entries].reverse()))
      .catch((e) => { try { guard(e); } catch (e2) { setErr((e2 as Error).message); } });
  }, [api]);
  useEffect(load, [load]);

  return (
    <>
      <h1>Audit</h1>
      <p className="sub">Append-only structured log — every ingest, extraction, batch run,
        review, and export for this tenant.</p>
      {err && <div className="error">{err}</div>}
      <div className="card">
        <div className="row" style={{ marginBottom: 8 }}>
          <h2 style={{ margin: 0, flex: 1 }}>{entries.length} event(s)</h2>
          <button className="ghost sm narrow" onClick={load}>Refresh</button>
        </div>
        <table>
          <thead><tr><th>Time (UTC)</th><th>Event</th><th>Actor</th><th>Details</th></tr></thead>
          <tbody>
            {entries.map((e, i) => {
              const { ts, event, actor, tenant, ...rest } = e;
              void tenant;
              return (
                <tr key={i}>
                  <td className="mono muted" style={{ whiteSpace: "nowrap" }}>{ts.slice(0, 19).replace("T", " ")}</td>
                  <td><Pill kind="info">{event}</Pill></td>
                  <td className="mono">{actor}</td>
                  <td className="mono muted" style={{ fontSize: 11, maxWidth: 480 }}>
                    {Object.entries(rest).slice(0, 5)
                      .map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(" ")}
                  </td>
                </tr>
              );
            })}
            {entries.length === 0 && <tr><td colSpan={4} className="muted">No events yet.</td></tr>}
          </tbody>
        </table>
      </div>
    </>
  );
}
