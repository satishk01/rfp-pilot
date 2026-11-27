// Typed API client — fetch-only, zero DOM dependencies.
// This module (plus types.ts) is portable to React Native as-is.

import type {
  Artifact, AuditEntry, ComplianceMatrix, DocInfo, EntityIndex,
  ExtractionResult, FitAnalysis, Health, Job, LibraryMatch, LibraryRecord,
  Lineage, Metrics, Page, Project, Providers, QueryResult, RunSummary,
  SearchHit, UploadResult,
} from "./types";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
    this.name = "ApiError";
  }
}

const BASE = (import.meta.env?.VITE_API_URL as string | undefined) ?? "";

export class Api {
  constructor(private apiKey: string) {}

  private async req<T>(path: string, init: RequestInit = {}): Promise<T> {
    const res = await fetch(`${BASE}${path}`, {
      ...init,
      headers: {
        "X-API-Key": this.apiKey,
        ...(init.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
        ...init.headers,
      },
    });
    if (!res.ok) {
      let detail = res.statusText;
      try { detail = (await res.json()).detail ?? detail; } catch { /* non-JSON */ }
      throw new ApiError(res.status, String(detail));
    }
    return res.json() as Promise<T>;
  }

  // ---------- platform ----------
  health = () => this.req<Health>("/health");
  providers = () => this.req<Providers>("/providers");
  metrics = () => this.req<Metrics>("/metrics");
  audit = () => this.req<{ entries: AuditEntry[] }>("/audit");

  // ---------- documents ----------
  uploadDocument = (file: File, sourceType = "rfp_doc") => {
    const fd = new FormData();
    fd.append("file", file);
    return this.req<UploadResult>(`/documents/upload?source_type=${encodeURIComponent(sourceType)}`,
      { method: "POST", body: fd });
  };
  listDocuments = (limit = 100, offset = 0) =>
    this.req<Page<DocInfo>>(`/documents?limit=${limit}&offset=${offset}`);
  getDocument = (id: string) => this.req<DocInfo>(`/documents/${id}`);
  deleteDocument = (id: string) =>
    this.req<{ deleted: string }>(`/documents/${id}`, { method: "DELETE" });

  // ---------- extraction ----------
  extract = (body: { text?: string; document_id?: string }) =>
    this.req<ExtractionResult>("/extract", { method: "POST", body: JSON.stringify(body) });

  // ---------- answer library ----------
  createAnswer = (body: { question: string; answer: string; category?: string;
                          tags?: string[]; status?: string }) =>
    this.req<LibraryRecord>("/library", { method: "POST", body: JSON.stringify(body) });
  listAnswers = (limit = 100, offset = 0, filters: Record<string, string> = {}) => {
    const qs = new URLSearchParams({ limit: String(limit), offset: String(offset), ...filters });
    return this.req<Page<LibraryRecord>>(`/library?${qs}`);
  };
  updateAnswer = (id: string, body: Partial<LibraryRecord>) =>
    this.req<LibraryRecord>(`/library/${id}`, { method: "PATCH", body: JSON.stringify(body) });
  deleteAnswer = (id: string) =>
    this.req<{ deleted: string }>(`/library/${id}`, { method: "DELETE" });
  matchAnswers = (question: string, top_k = 3) =>
    this.req<{ question: string; autofill_threshold: number; matches: LibraryMatch[] }>(
      "/library/match", { method: "POST", body: JSON.stringify({ question, top_k }) });

  // ---------- projects ----------
  createProject = (body: { name: string; kind?: string; due_date?: string | null }) =>
    this.req<Project>("/projects", { method: "POST", body: JSON.stringify(body) });
  listProjects = (limit = 100, offset = 0) =>
    this.req<Page<Project>>(`/projects?limit=${limit}&offset=${offset}`);
  getProject = (id: string) => this.req<Project>(`/projects/${id}`);
  deleteProject = (id: string) =>
    this.req<{ deleted: string }>(`/projects/${id}`, { method: "DELETE" });
  importQuestions = (id: string, body: { text?: string; document_id?: string; questions?: string[] }) =>
    this.req<{ project_id: string; questions_added: number; total_questions: number }>(
      `/projects/${id}/import`, { method: "POST", body: JSON.stringify(body) });
  runProject = (id: string, onlyPending = true) =>
    this.req<{ project_id: string; summary: RunSummary; progress: Project["progress"] }>(
      `/projects/${id}/run`, { method: "POST", body: JSON.stringify({ only_pending: onlyPending }) });
  startProjectRun = (id: string, onlyPending = true) =>
    this.req<{ job_id: string; status: string; poll: string }>(
      `/projects/${id}/run`,
      { method: "POST", body: JSON.stringify({ only_pending: onlyPending, wait: false }) });
  getJob = (jobId: string) => this.req<Job>(`/jobs/${jobId}`);
  /** Start a background batch run and poll until it finishes. */
  runProjectAsync = async (id: string, onlyPending = true,
                           onTick?: (job: Job) => void): Promise<Job> => {
    const { job_id } = await this.startProjectRun(id, onlyPending);
    for (;;) {
      const job = await this.getJob(job_id);
      onTick?.(job);
      if (job.status !== "queued" && job.status !== "running") return job;
      await new Promise((r) => setTimeout(r, 800));
    }
  };
  analyzeProject = (id: string) => this.req<FitAnalysis>(`/projects/${id}/analyze`);
  projectMatrix = (id: string) => this.req<ComplianceMatrix>(`/projects/${id}/matrix`);
  exportUrl = (id: string, format: "json" | "csv" | "markdown" | "docx") =>
    `${BASE}/projects/${id}/export?format=${format}`;

  // ---------- question actions ----------
  answerQuestion = (pid: string, qid: string, answer: string) =>
    this.req(`/projects/${pid}/questions/${qid}/answer`,
      { method: "POST", body: JSON.stringify({ answer }) });
  assignQuestion = (pid: string, qid: string, assignee: string) =>
    this.req(`/projects/${pid}/questions/${qid}/assign`,
      { method: "POST", body: JSON.stringify({ assignee }) });
  reviewQuestion = (pid: string, qid: string, decision: "approved" | "rejected", comment?: string) =>
    this.req(`/projects/${pid}/questions/${qid}/review`,
      { method: "POST", body: JSON.stringify({ decision, comment }) });
  promoteQuestion = (pid: string, qid: string) =>
    this.req(`/projects/${pid}/questions/${qid}/promote`, { method: "POST" });

  // ---------- knowledge graph ----------
  getEntities = () => this.req<{ count: number; items: EntityIndex[] }>("/knowledge/entities");
  getLineage = (kind: string, id: string) =>
    this.req<Lineage>(`/knowledge/lineage/${kind}/${id}`);

  // ---------- grounded query + artifacts ----------
  query = (query: string, kind = "answer") =>
    this.req<QueryResult>("/query", { method: "POST", body: JSON.stringify({ query, kind }) });
  listArtifacts = (limit = 100, offset = 0) =>
    this.req<Page<Artifact>>(`/artifacts?limit=${limit}&offset=${offset}`);
  reviewArtifact = (id: string, decision: "approved" | "rejected") =>
    this.req<Artifact>(`/artifacts/${id}/review`,
      { method: "POST", body: JSON.stringify({ decision }) });

  // ---------- search ----------
  search = (q: string, top_k = 5) =>
    this.req<{ query: string; count: number; hits: SearchHit[] }>(
      `/search?q=${encodeURIComponent(q)}&top_k=${top_k}`);
}
