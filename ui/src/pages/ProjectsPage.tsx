import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth, useApiGuard } from "../auth/AuthContext";
import { StatusPill } from "../components/ui";
import type { Project } from "../api/types";

const KINDS = ["rfp", "rfi", "rfq", "ddq", "security_questionnaire", "questionnaire"];

export default function ProjectsPage() {
  const { api } = useAuth();
  const guard = useApiGuard();
  const [items, setItems] = useState<Project[]>([]);
  const [name, setName] = useState("");
  const [kind, setKind] = useState("rfp");
  const [due, setDue] = useState("");
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(() => {
    api!.listProjects().then((p) => setItems(p.items))
      .catch((e) => { try { guard(e); } catch (e2) { setErr((e2 as Error).message); } });
  }, [api]);
  useEffect(load, [load]);

  const create = async () => {
    try {
      await api!.createProject({ name, kind, due_date: due ? `${due}T00:00:00Z` : null });
      setName(""); setDue(""); load();
    } catch (e) { try { guard(e); } catch (e2) { setErr((e2 as Error).message); } }
  };

  const del = async (id: string) => {
    if (!confirm("Delete this project?")) return;
    try { await api!.deleteProject(id); load(); }
    catch (e) { try { guard(e); } catch (e2) { setErr((e2 as Error).message); } }
  };

  return (
    <>
      <h1>Projects</h1>
      <p className="sub">Each RFP/RFI/DDQ is a workspace: import → analyze → auto-answer → review → export.</p>

      <div className="card">
        <div className="row">
          <div style={{ flex: 2 }}><label>Name</label>
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Acme Fleet Telematics RFP" /></div>
          <div><label>Kind</label>
            <select value={kind} onChange={(e) => setKind(e.target.value)}>
              {KINDS.map(k => <option key={k}>{k}</option>)}
            </select></div>
          <div><label>Due date</label>
            <input type="date" value={due} onChange={(e) => setDue(e.target.value)} /></div>
          <div className="narrow"><button onClick={create} disabled={!name.trim()}>Create project</button></div>
        </div>
        {err && <div className="error">{err}</div>}
      </div>

      <div className="card">
        <table>
          <thead><tr><th>Name</th><th>Kind</th><th>Status</th><th>Progress</th><th>Due</th><th></th></tr></thead>
          <tbody>
            {items.map((p) => (
              <tr key={p.project_id}>
                <td><Link to={`/projects/${p.project_id}`}>{p.name}</Link></td>
                <td className="mono">{p.kind}</td>
                <td><StatusPill status={p.status} /></td>
                <td style={{ minWidth: 160 }}>
                  <div className="bar"><i style={{ width: `${p.progress.draft_coverage_pct}%` }} /></div>
                  <span className="muted" style={{ fontSize: 12 }}>
                    {p.progress.answered}/{p.progress.total_questions} drafted · {p.progress.completion_pct}% approved
                  </span>
                </td>
                <td className="mono muted">{p.due_date?.slice(0, 10) ?? "—"}</td>
                <td><button className="danger sm" onClick={() => del(p.project_id)}>Delete</button></td>
              </tr>
            ))}
            {items.length === 0 && <tr><td colSpan={6} className="muted">No projects yet — create one above.</td></tr>}
          </tbody>
        </table>
      </div>
    </>
  );
}
