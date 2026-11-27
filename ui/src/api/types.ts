// API response types — mirror discovery/api/app.py exactly.
// Kept dependency-free so this file can be shared with React Native later.

export interface Health {
  status: string;
  version: string;
  llm_provider: string;
  llm_data_boundary: string;
  embedding_provider: string;
  retrieval_backend: string;
  rate_limit_rpm: number;
}

export interface Providers {
  llms: string[];
  embeddings: string[];
  retrieval_backends: string[];
  active: { llm: string; embedding: string; retrieval: string };
}

export interface UploadResult {
  upload_id: string;
  filename: string;
  content_type: string;
  pages: number | null;
  chunks: number;
  doc_ids: string[];
  extraction_preview: Record<string, number | Record<string, number>>;
  deadlines_found: string[];
}

export interface DocInfo {
  doc_id: string;
  title: string;
  source_type: string;
  tenant: string;
  metadata: Record<string, unknown>;
  text_preview: string;
  text?: string;
}

export interface Page<T> {
  count: number;
  limit: number;
  offset: number;
  items: T[];
}

export interface Requirement {
  seq: number;
  text: string;
  kind: string;
  section: string;
  category: string;
  mandatory: boolean;
  source_line: number;
}

export interface ExtractionResult {
  requirements: Requirement[];
  sections: string[];
  deadlines: string[];
  stats: Record<string, number | Record<string, number>>;
}

export interface LibraryRecord {
  answer_id: string;
  tenant: string;
  question: string;
  answer: string;
  category: string;
  tags: string[];
  status: string;
  source: string;
  version: number;
  usage_count: number;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface LibraryMatch {
  answer_id: string;
  score: number;
  would_autofill: boolean;
  question: string;
  answer: string;
  category: string;
}

export interface Citation {
  doc_id: string;
  title: string;
  snippet: string;
  score: number;
}

export interface HistoryEvent {
  ts: string;
  event: string;
  [k: string]: unknown;
}

export interface ProjectQuestion {
  question_id: string;
  seq: number;
  text: string;
  section: string;
  category: string;
  kind: string;
  mandatory: boolean;
  status: string;
  answer: string | null;
  answer_source: string | null;
  confidence: number;
  citations: Citation[];
  library_id: string | null;
  assignee: string | null;
  reviewed_by: string | null;
  history: HistoryEvent[];
}

export interface ProjectProgress {
  total_questions: number;
  by_status: Record<string, number>;
  answered: number;
  completion_pct: number;
  draft_coverage_pct: number;
}

export interface Project {
  project_id: string;
  tenant: string;
  name: string;
  kind: string;
  status: string;
  due_date: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
  progress: ProjectProgress;
  questions?: ProjectQuestion[];
}

export interface RunSummary {
  answered_library: number;
  answered_generated: number;
  unanswered: number;
  skipped: number;
  errors: number;
  boundary_refused: boolean;
}

export interface Job {
  job_id: string;
  project_id: string;
  tenant: string;
  status: "queued" | "running" | "done" | "failed" | "interrupted";
  processed: number;
  progress?: ProjectProgress;
  summary?: RunSummary;
  error?: string;
  created_at?: string;
  started_at?: string;
  finished_at?: string;
}

export interface EntityIndex {
  entity: string;
  count: number;
  docs: string[];
  library: string[];
  questions: { project_id: string; question_id: string }[];
}

export interface LineageNode {
  id: string;
  type: "project" | "question" | "document" | "upload" | "library" | "artifact" | "actor";
  label: string;
  meta: Record<string, unknown>;
}

export interface LineageEdge {
  src: string;
  dst: string;
  rel: string;
}

export interface Lineage {
  kind: string;
  id: string;
  nodes: LineageNode[];
  edges: LineageEdge[];
}

export interface FitAnalysis {
  project_id: string;
  fit_score: number;
  recommendation: string;
  library_coverage: { covered: number; total: number };
  category_coverage: Record<string, { total: number; covered: number }>;
  mandatory: { total: number; uncovered: number };
  days_until_due: number | null;
  red_flags: { severity: string; flag: string }[];
}

export interface ComplianceMatrix {
  project_id: string;
  name: string;
  progress: ProjectProgress;
  sections: Record<string, MatrixRow[]>;
  mandatory_open: string[];
  mandatory_open_count: number;
}

export interface MatrixRow {
  seq: number;
  question_id: string;
  requirement: string;
  kind: string;
  category: string;
  mandatory: boolean;
  status: string;
  answer_source: string | null;
  confidence: number;
  assignee: string | null;
  citations: number;
}

export interface Artifact {
  artifact_id: string;
  tenant: string;
  kind: string;
  statement: string;
  citations: Citation[];
  grounding_score: number;
  coverage: number;
  provider: string;
  model: string;
  status: string;
  reviewed_by: string | null;
}

export interface QueryResult {
  grounded: boolean;
  artifact: Artifact | null;
  message: string;
  grounding_score?: number;
}

export interface SearchHit {
  doc_id: string;
  title: string;
  source_type: string;
  score: number;
  snippet: string;
  metadata: Record<string, unknown>;
}

export interface Metrics {
  tenant: string;
  documents: number;
  library_answers: number;
  library_reuse_total: number;
  projects: number;
  project_questions: number;
  project_questions_approved: number;
  artifacts_total: number;
  artifacts_approved: number;
  approval_rate: number;
  avg_grounding_score: number;
  active_provider: string;
}

export interface AuditEntry {
  ts: string;
  event: string;
  actor: string;
  tenant: string;
  [k: string]: unknown;
}
