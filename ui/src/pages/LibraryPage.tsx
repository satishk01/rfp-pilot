import { useCallback, useEffect, useState } from "react";
import { useAuth, useApiGuard } from "../auth/AuthContext";
import { Pill, StatusPill } from "../components/ui";
import type { LibraryMatch, LibraryRecord } from "../api/types";

const EMPTY = { question: "", answer: "", category: "", tags: "", status: "approved" };

export default function LibraryPage() {
  const { api } = useAuth();
  const guard = useApiGuard();
  const [items, setItems] = useState<LibraryRecord[]>([]);
  const [form, setForm] = useState(EMPTY);
  const [editId, setEditId] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [matchQ, setMatchQ] = useState("");
  const [matches, setMatches] = useState<{ threshold: number; hits: LibraryMatch[] } | null>(null);
  const [filter, setFilter] = useState("");

  const load = useCallback(() => {
    api!.listAnswers(100, 0, filter ? { category: filter } : {})
      .then((p) => setItems(p.items))
      .catch((e) => { try { guard(e); } catch (e2) { setErr((e2 as Error).message); } });
  }, [api, filter]);
  useEffect(load, [load]);

  const save = async () => {
    try {
      const body = {
        question: form.question, answer: form.answer,
        category: form.category || undefined,
        tags: form.tags ? form.tags.split(",").map(t => t.trim()).filter(Boolean) : [],
        status: form.status,
      };
      if (editId) await api!.updateAnswer(editId, body);
      else await api!.createAnswer(body);
      setForm(EMPTY); setEditId(null); load();
    } catch (e) { try { guard(e); } catch (e2) { setErr((e2 as Error).message); } }
  };

  const startEdit = (r: LibraryRecord) => {
    setEditId(r.answer_id);
    setForm({ question: r.question, answer: r.answer, category: r.category,
              tags: r.tags.join(", "), status: r.status });
    window.scrollTo(0, 0);
  };

  const del = async (id: string) => {
    try { await api!.deleteAnswer(id); load(); }
    catch (e) { try { guard(e); } catch (e2) { setErr((e2 as Error).message); } }
  };

  const doMatch = async () => {
    try {
      const r = await api!.matchAnswers(matchQ);
      setMatches({ threshold: r.autofill_threshold, hits: r.matches });
    } catch (e) { try { guard(e); } catch (e2) { setErr((e2 as Error).message); } }
  };

  return (
    <>
      <h1>Answer Library</h1>
      <p className="sub">Versioned, approved Q&A — the wording the AI reuses verbatim
        instead of regenerating. Only <b>approved</b> records auto-fill.</p>

      {err && <div className="error">{err}</div>}

      <div className="grid cols-2">
        <div className="card">
          <h2 style={{ marginTop: 0 }}>{editId ? "Edit answer" : "Add answer"}</h2>
          <label>Question</label>
          <textarea rows={2} value={form.question}
                    onChange={(e) => setForm({ ...form, question: e.target.value })} />
          <label>Approved answer</label>
          <textarea rows={3} value={form.answer}
                    onChange={(e) => setForm({ ...form, answer: e.target.value })} />
          <div className="row">
            <div><label>Category (blank = auto)</label>
              <input value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} /></div>
            <div><label>Tags (comma-sep)</label>
              <input value={form.tags} onChange={(e) => setForm({ ...form, tags: e.target.value })} /></div>
            <div><label>Status</label>
              <select value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value })}>
                <option>approved</option><option>draft</option><option>retired</option>
              </select></div>
          </div>
          <div className="row" style={{ marginTop: 12 }}>
            <button onClick={save} disabled={!form.question.trim() || !form.answer.trim()}>
              {editId ? "Save (bumps version)" : "Add to library"}</button>
            {editId && <button className="ghost" onClick={() => { setEditId(null); setForm(EMPTY); }}>Cancel</button>}
          </div>
        </div>

        <div className="card">
          <h2 style={{ marginTop: 0 }}>Match tester</h2>
          <p className="muted" style={{ marginTop: 0 }}>Dry-run what a new RFP question would match.</p>
          <label>Incoming question</label>
          <textarea rows={2} value={matchQ} onChange={(e) => setMatchQ(e.target.value)} />
          <button style={{ marginTop: 10 }} onClick={doMatch} disabled={!matchQ.trim()}>Match</button>
          {matches && (
            <div style={{ marginTop: 12 }}>
              <div className="muted" style={{ fontSize: 12 }}>auto-fill threshold: {matches.threshold}</div>
              {matches.hits.map((m) => (
                <div key={m.answer_id} className="answer-box">
                  <div className="row" style={{ alignItems: "center" }}>
                    <b>{(m.score * 100).toFixed(0)}%</b>
                    {m.would_autofill ? <Pill kind="ok">would auto-fill</Pill> : <Pill kind="gray">below threshold</Pill>}
                    <Pill kind="info">{m.category}</Pill>
                  </div>
                  <div style={{ marginTop: 6 }}>{m.question}</div>
                  <div className="muted">{m.answer.slice(0, 160)}</div>
                </div>
              ))}
              {matches.hits.length === 0 && <div className="muted">No approved answers in library.</div>}
            </div>
          )}
        </div>
      </div>

      <div className="card">
        <div className="row" style={{ alignItems: "center", marginBottom: 8 }}>
          <h2 style={{ margin: 0, flex: 1 }}>Records ({items.length})</h2>
          <div className="narrow">
            <select value={filter} onChange={(e) => setFilter(e.target.value)} style={{ width: 160 }}>
              <option value="">all categories</option>
              {["security","privacy","pricing","delivery","support","legal","compliance","company","technical","functional","general"]
                .map(c => <option key={c}>{c}</option>)}
            </select>
          </div>
        </div>
        <table>
          <thead><tr><th>Question</th><th>Category</th><th>Status</th><th>v</th><th>Used</th><th></th></tr></thead>
          <tbody>
            {items.map((r) => (
              <tr key={r.answer_id}>
                <td style={{ maxWidth: 420 }}>
                  <div>{r.question}</div>
                  <div className="muted" style={{ fontSize: 12 }}>{r.answer.slice(0, 120)}{r.answer.length > 120 ? "…" : ""}</div>
                </td>
                <td><Pill kind="info">{r.category}</Pill></td>
                <td><StatusPill status={r.status} />{r.source === "promoted" && <Pill kind="ok">promoted</Pill>}</td>
                <td className="mono">{r.version}</td>
                <td className="mono">{r.usage_count}</td>
                <td className="narrow">
                  <button className="ghost sm" onClick={() => startEdit(r)}>Edit</button>{" "}
                  <button className="danger sm" onClick={() => del(r.answer_id)}>Delete</button>
                </td>
              </tr>
            ))}
            {items.length === 0 && <tr><td colSpan={6} className="muted">Library is empty.</td></tr>}
          </tbody>
        </table>
      </div>
    </>
  );
}
