import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useAuth, useApiGuard } from "../auth/AuthContext";
import { Conf, Pill, StatusPill } from "../components/ui";
import type { ComplianceMatrix, FitAnalysis, Job, Project, ProjectQuestion, RunSummary } from "../api/types";

type Tab = "questions" | "matrix" | "analyze";

export default function ProjectDetailPage() {
  const { id = "" } = useParams();
  const { api } = useAuth();
  const guard = useApiGuard();
  const [p, setP] = useState<Project | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("questions");
  const [importMode, setImportMode] = useState<"text" | "document_id" | "questions">("text");
  const [importText, setImportText] = useState("");
  const [summary, setSummary] = useState<RunSummary | null>(null);
  const [analysis, setAnalysis] = useState<FitAnalysis | null>(null);
  const [matrix, setMatrix] = useState<ComplianceMatrix | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState("");
  const [job, setJob] = useState<Job | null>(null);

  const call = (fn: () => Promise<void>) => () => {
    fn().catch((e) => { try { guard(e); } catch (e2) { setErr((e2 as Error).message); } });
  };
  const load = useCallback(() => {
    api!.getProject(id).then(setP)
      .catch((e) => { try { guard(e); } catch (e2) { setErr((e2 as Error).message); } });
  }, [api, id]);
  useEffect(load, [load]);

  const doImport = call(async () => {
    const body = importMode === "questions"
      ? { questions: importText.split("\n").map(s => s.trim()).filter(Boolean) }
      : importMode === "document_id" ? { document_id: importText.trim() } : { text: importText };
    const r = await api!.importQuestions(id, body);
    setSummary(null); setImportText(""); load();
    setErr(r.questions_added ? null : "Nothing extracted.");
  });

  const doRun = call(async () => {
    setBusy("run"); setSummary(null); setJob(null);
    try {
      const j = await api!.runProjectAsync(id, true, setJob);
      if (j.status === "done") {
        setSummary(j.summary ?? null);
      } else {
        setErr(`Batch run ${j.status}${j.error ? ` — ${j.error}` : ""}`);
      }
      await reloadTab(); load();
    } finally { setBusy(""); setJob(null); }
  });

  const doAnalyze = call(async () => { setAnalysis(await api!.analyzeProject(id)); setTab("analyze"); });
  const doMatrix = call(async () => { setMatrix(await api!.projectMatrix(id)); setTab("matrix"); });

  const reloadTab = async () => {
    if (tab === "analyze") setAnalysis(await api!.analyzeProject(id));
    if (tab === "matrix") setMatrix(await api!.projectMatrix(id));
  };

  const qAction = (fn: () => Promise<unknown>) => call(async () => { await fn(); await reloadTab(); load(); });

  if (err && !p) return <div className="error">{err} — <Link to="/projects">back</Link></div>;
  if (!p) return <p className="muted">Loading…</p>;

  const qs = p.questions ?? [];

  return (
    <>
      <p className="muted"><Link to="/projects">← Projects</Link></p>
      <div className="row" style={{ alignItems: "center" }}>
        <div style={{ flex: 2 }}>
          <h1>{p.name}</h1>
          <p className="sub" style={{ marginBottom: 6 }}>
            <span className="mono">{p.kind.toUpperCase()}</span> · <StatusPill status={p.status} /> ·
            due <span className="mono">{p.due_date?.slice(0, 10) ?? "—"}</span>
          </p>
          <div className="bar"><i style={{ width: `${p.progress.draft_coverage_pct}%` }} /></div>
          <span className="muted" style={{ fontSize: 12 }}>
            {p.progress.answered}/{p.progress.total_questions} drafted · {p.progress.completion_pct}% approved
          </span>
        </div>
        <div className="narrow" style={{ display: "flex", gap: 8 }}>
          <button className="ghost" onClick={doAnalyze}>Go/No-Go</button>
          <button className="ghost" onClick={doMatrix}>Matrix</button>
          <button onClick={doRun} disabled={busy === "run" || qs.length === 0}>
            {busy === "run" ? `Answering… ${job?.processed ?? 0}/${qs.length}` : "Run auto-answer"}</button>
        </div>
      </div>

      {err && <div className="error">{err}</div>}
      {summary && (
        <div className="notice">
          Batch complete — <b>{summary.answered_library}</b> reused from library ·{" "}
          <b>{summary.answered_generated}</b> generated drafts ·{" "}
          <b>{summary.unanswered}</b> flagged for SME · {summary.skipped} skipped
          {(summary.errors ?? 0) > 0 && ` · ${summary.errors} provider error(s)`}
          {summary.boundary_refused && " · ⚠ boundary policy refused external LLM"}
        </div>
      )}

      <div className="card">
        <h2 style={{ marginTop: 0 }}>Import questions</h2>
        <div className="row">
          <div className="narrow"><label>Source</label>
            <select value={importMode} onChange={(e) => setImportMode(e.target.value as never)} style={{ width: 220 }}>
              <option value="text">Paste RFP text (auto-shred)</option>
              <option value="document_id">Stored upload ID</option>
              <option value="questions">Explicit question list</option>
            </select></div>
          <div style={{ flex: 3 }}><label>&nbsp;</label>
            <textarea rows={2} value={importText} onChange={(e) => setImportText(e.target.value)}
              placeholder={importMode === "questions"
                ? "One question per line"
                : importMode === "document_id" ? "upload_id from Documents" : "Paste the RFP text here…"} /></div>
          <div className="narrow"><button className="ghost" onClick={doImport} disabled={!importText.trim()}>Import</button></div>
        </div>
      </div>

      <div className="card">
        <div className="row" style={{ alignItems: "center", marginBottom: 8 }}>
          <h2 style={{ margin: 0, flex: 1 }}>Export</h2>
          {(["csv", "markdown", "docx", "json"] as const).map((f) => (
            <a key={f} className="narrow" href={api!.exportUrl(id, f)}
               onClick={(e) => {
                 if (f === "json") return;           // open in tab
                 e.preventDefault();                  // else fetch with key + download
                 fetch(api!.exportUrl(id, f), { headers: { "X-API-Key": apiKey! } })
                   .then(r => r.blob()).then(b => {
                     const a = document.createElement("a");
                     a.href = URL.createObjectURL(b);
                     a.download = `${p.name}.${f === "markdown" ? "md" : f}`;
                     a.click(); URL.revokeObjectURL(a.href);
                   });
               }}
               target={f === "json" ? "_blank" : undefined} rel="noreferrer">
            <button className="ghost sm">{f === "markdown" ? "Markdown" : f.toUpperCase()}</button></a>
          ))}
        </div>
      </div>

      {tab === "analyze" && analysis && <AnalyzeView a={analysis} />}
      {tab === "matrix" && matrix && <MatrixView m={matrix} />}

      {tab === "questions" && (
        <div className="card">
          <h2 style={{ marginTop: 0 }}>Questions ({qs.length})</h2>
          <table>
            <thead><tr>
              <th>#</th><th>Requirement</th><th>Status</th><th>Source</th><th>Conf.</th><th>Actions</th>
            </tr></thead>
            <tbody>
              {qs.map((q) => (
                <QuestionRow key={q.question_id} q={q} pid={id}
                  expanded={expanded === q.question_id}
                  onToggle={() => setExpanded(expanded === q.question_id ? null : q.question_id)}
                  draft={draft[q.question_id] ?? ""}
                  setDraft={(v) => setDraft({ ...draft, [q.question_id]: v })}
                  act={qAction} api={api!} />
              ))}
              {qs.length === 0 && <tr><td colSpan={6} className="muted">No questions — import above.</td></tr>}
            </tbody>
          </table>
        </div>
      )}
      {tab !== "questions" && (
        <button className="ghost" onClick={() => setTab("questions")}>← Back to questions</button>
      )}
    </>
  );
}

const apiKey = typeof window !== "undefined" ? localStorage.getItem("discovery.apiKey") : null;

function AnalyzeView({ a }: { a: FitAnalysis }) {
  return (
    <div className="card">
      <h2 style={{ marginTop: 0 }}>Go / No-Go analysis</h2>
      <div className="grid cols-3">
        <div><div className="stat">{a.fit_score}<span className="muted" style={{ fontSize: 14 }}>/100</span></div>
          <div className="stat-label">Fit score</div></div>
        <div><div className="stat">{a.recommendation.replace(/_/g, " ")}</div>
          <div className="stat-label">Recommendation</div></div>
        <div><div className="stat">{a.library_coverage.covered}/{a.library_coverage.total}</div>
          <div className="stat-label">Library coverage</div></div>
      </div>
      <h2>Mandatory</h2>
      <p>{a.mandatory.total} mandatory requirements · <b>{a.mandatory.uncovered} uncovered</b>
        {a.days_until_due != null && ` · due in ${a.days_until_due} day(s)`}</p>
      <h2>Red flags</h2>
      {a.red_flags.length === 0 && <p className="muted">None.</p>}
      {a.red_flags.map((f, i) => <div key={i} className={`flag ${f.severity}`}><b>{f.severity}</b> — {f.flag}</div>)}
      <h2>Coverage by category</h2>
      <table><tbody>
        {Object.entries(a.category_coverage).map(([c, s]) => (
          <tr key={c}><td><Pill kind="info">{c}</Pill></td>
            <td style={{ width: "70%" }}>
              <div className="bar"><i style={{ width: `${s.total ? (s.covered / s.total) * 100 : 0}%` }} /></div>
            </td><td className="mono">{s.covered}/{s.total}</td></tr>
        ))}
      </tbody></table>
    </div>
  );
}

function MatrixView({ m }: { m: ComplianceMatrix }) {
  return (
    <div className="card">
      <h2 style={{ marginTop: 0 }}>Compliance matrix</h2>
      <p className="muted">{m.mandatory_open_count} mandatory requirement(s) still open.</p>
      {Object.entries(m.sections).map(([sec, rows]) => (
        <div key={sec}>
          <h2>{sec}</h2>
          <table>
            <thead><tr><th>#</th><th>Requirement</th><th>Cat.</th><th>Mand.</th><th>Status</th><th>Src</th><th>Conf.</th><th>Owner</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.question_id}>
                  <td className="mono">{r.seq}</td>
                  <td>{r.requirement}</td>
                  <td><Pill kind="info">{r.category}</Pill></td>
                  <td>{r.mandatory ? <Pill kind="bad">YES</Pill> : <span className="muted">—</span>}</td>
                  <td><StatusPill status={r.status} /></td>
                  <td className="mono muted">{r.answer_source ?? "—"}</td>
                  <td><Conf value={r.confidence} /></td>
                  <td className="mono muted">{r.assignee ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
    </div>
  );
}

function QuestionRow({ q, pid, expanded, onToggle, draft, setDraft, act, api }: {
  q: ProjectQuestion; pid: string; expanded: boolean; onToggle: () => void;
  draft: string; setDraft: (v: string) => void;
  act: (fn: () => Promise<unknown>) => () => void; api: NonNullable<ReturnType<typeof useAuth>["api"]>;
}) {
  return (
    <>
      <tr>
        <td className="mono">{q.seq}</td>
        <td style={{ maxWidth: 380 }}>
          <details open={false}><summary style={{ fontWeight: 400, color: "var(--ink)" }}>
            {q.mandatory && <Pill kind="bad">M</Pill>} {q.text}
          </summary>
            <div className="muted" style={{ fontSize: 12, marginTop: 6 }}>
              {q.section} · <Pill kind="info">{q.category}</Pill>
              {q.assignee && <> · owner: {q.assignee}</>}
            </div>
          </details>
        </td>
        <td><StatusPill status={q.status} /></td>
        <td><StatusPill status={q.answer_source} /></td>
        <td><Conf value={q.confidence} /></td>
        <td className="narrow" style={{ whiteSpace: "nowrap" }}>
          <button className="ghost sm" onClick={onToggle}>{expanded ? "Close" : "Open"}</button>
        </td>
      </tr>
      {expanded && (
        <tr><td colSpan={6}>
          <div className="answer-box">
            <div className="stat-label">Answer</div>
            <div>{q.answer ?? <span className="muted">No answer yet.</span>}</div>
            {q.citations.map((c, i) => (
              <div key={i} className="cite"><b>{c.title}</b> ({c.score.toFixed(2)}) — {c.snippet.slice(0, 140)}</div>
            ))}
            <div className="row" style={{ marginTop: 10 }}>
              <div style={{ flex: 3 }}>
                <textarea rows={2} value={draft} onChange={(e) => setDraft(e.target.value)}
                          placeholder="Manual answer / override…" />
              </div>
              <div className="narrow" style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                <button className="sm" disabled={!draft.trim()}
                        onClick={act(() => api.answerQuestion(pid, q.question_id, draft))}>Save answer</button>
                <button className="ghost sm"
                        onClick={act(async () => {
                          const a = prompt("Assign to (SME):", q.assignee ?? "");
                          if (a) await api.assignQuestion(pid, q.question_id, a);
                        })}>Assign</button>
                <button className="ok sm" disabled={!q.answer || q.status === "approved"}
                        onClick={act(() => api.reviewQuestion(pid, q.question_id, "approved"))}>Approve</button>
                <button className="danger sm" disabled={q.status !== "drafted"}
                        onClick={act(() => api.reviewQuestion(pid, q.question_id, "rejected"))}>Reject</button>
                <button className="ghost sm" disabled={q.status !== "approved"}
                        onClick={act(() => api.promoteQuestion(pid, q.question_id))}>Promote → library</button>
                <Link to={`/knowledge/lineage/question/${q.question_id}`}>
                  <button className="ghost sm">Lineage</button></Link>
              </div>
            </div>
            {q.history.length > 0 && (
              <details style={{ marginTop: 8 }}><summary>History ({q.history.length})</summary>
                <pre>{JSON.stringify(q.history, null, 1)}</pre></details>
            )}
          </div>
        </td></tr>
      )}
    </>
  );
}
