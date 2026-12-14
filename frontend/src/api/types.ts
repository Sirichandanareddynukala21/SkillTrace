// Shapes returned by the backend. Kept next to the client so pages share one definition.

export type Repo = {
  id: string;
  owner_id: string;
  source_type: string;
  url: string | null;
  commit_sha: string | null;
  branch: string | null;
  status: "pending" | "processing" | "completed" | "partially_completed" | "failed";
  stage: string | null;
  progress: number;
  error_message: string | null;
  file_count: number;
  loc: number;
  primary_language: string | null;
  embedding_model: string | null;
  index_status: "current" | "stale" | "none";
  stats: { files_indexed: number; chunks: number; skipped: Record<string, number>; failed_file_count: number } | null;
  created_at: string;
  ingested_at: string | null;
};

export type RepoRef = Pick<Repo, "id" | "url" | "commit_sha" | "status" | "index_status">;

export type Evidence = {
  chunk_id: string;
  repo_id: string;
  commit_sha: string;
  file_path: string;
  start_line: number;
  end_line: number;
  symbol_name: string | null;
  chunk_type: string;
  language: string | null;
  content: string;
  rank: number;
  found_by: string[];
};

export type Citation = { file_path: string; start_line: number; end_line: number };

export type Question = {
  id: string;
  position: number;
  text: string;
  type: string;
  difficulty: string;
  rubric: string[];
  key_identifiers: string[];
  reference_answer: string;
  evidence_chunk_ids: string[];
  generation: { provider: string; model: string } | null;
};

export type Assessment = {
  id: string;
  title: string;
  description: string;
  repo_id: string;
  status: "draft" | "published" | "archived";
  duration_minutes: number;
  question_count: number;
  generation_status: "idle" | "running" | "done" | "failed";
  generation_error: string | null;
  created_at: string;
  published_at: string | null;
};

export type AssessmentRow = Assessment & { questions: number; assignments: number; repo: RepoRef | null };
export type AssessmentDetail = Assessment & {
  repo: RepoRef | null;
  questions: Question[];
  evidence: Record<string, Evidence>;
};

export type Assignment = {
  id: string;
  assessment_id: string;
  assessment_title: string;
  assessment_status: string;
  duration_minutes: number;
  question_count: number;
  status: "assigned" | "in_progress" | "completed" | "expired";
  assigned_at: string;
  started_at: string | null;
  expires_at: string | null;
  completed_at: string | null;
  seconds_remaining: number;
  candidate_name: string | null;
  candidate_email: string | null;
  evaluation_status: "none" | "running" | "done" | "failed" | null;
  score: number | null;
  answered: number | null;
  authenticity: { score: number; supported: number; unverified: number; contradicted: number } | null;
  assigned_by: string | null;
  invite_status?: "none" | "sent" | "failed" | null;
  invite_error?: string | null;
};

export type CandidateQuestion = { id: string; position: number; text: string; type: string; files: string[] };

export type Session = {
  assignment_id: string;
  assessment_title: string;
  assessment_description: string;
  status: Assignment["status"];
  duration_minutes: number;
  question_count: number;
  seconds_remaining: number;
  questions: CandidateQuestion[];
  answers: Record<string, string>;
};

export type RubricResult = {
  point: number;
  verdict: "met" | "partial" | "missed" | "contradicted";
  candidate_said: string;
  citations: Citation[];
  note: string;
};

export type Evaluation = {
  id: string;
  answer_id: string;
  status: "done" | "failed";
  error: string | null;
  score: number | null;
  summary: string | null;
  rubric_results: RubricResult[] | null;
  observed: { text: string; citations: Citation[] }[] | null;
  candidate_claims: { claim: string; status: "supported" | "contradicted" | "unverified"; citations: Citation[] }[] | null;
  inferences: string[] | null;
  strengths: string[] | null;
  gaps: string[] | null;
  evidence_chunk_ids: string[] | null;
  provenance: { commit_sha: string; provider: string; model: string; fallback_used: boolean } | null;
};

export type Desk = {
  assignment: Assignment;
  repo: RepoRef | null;
  items: {
    question: Question;
    answer: { id: string; text: string; submitted_at: string } | null;
    evaluation: Evaluation | null;
  }[];
  evidence: Record<string, Evidence>;
};

export type Resume = {
  id: string;
  version: number;
  filename: string;
  content_type: string;
  size_bytes: number;
  github_links: string[];
  uploaded_at: string;
};

export type ComparisonSummary = {
  id: string;
  resume_id: string;
  jd_title: string;
  with_github: boolean;
  repo_urls: string[];
  status: "running" | "done" | "failed";
  stage: string | null;
  error: string | null;
  jd_score: number | null;
  github_score: number | null;
  created_at: string;
};

export type ResumeRow = Resume & { candidate_name: string; candidate_email: string; comparisons: number; latest: ComparisonSummary | null };
export type ResumeDetail = ResumeRow & { text: string; history: ComparisonSummary[] };

export type ClaimStatus = "supported" | "contradicted" | "unverified";
export type CheckedClaim = { claim: string; status: ClaimStatus; note: string; citations: Citation[]; repository?: string };
export type RepositoryCheck = {
  url: string;
  name: string;
  error?: string;
  commit_sha?: string;
  summary?: string;
  languages?: Record<string, number>;
  tech?: { name: string; citations: Citation[] }[];
  claims?: CheckedClaim[];
  implementation?: { topic: string; detail: string; citations: Citation[] }[];
  evidence?: Evidence[];
};
export type Comparison = ComparisonSummary & {
  result: {
    jd: {
      summary: string;
      tech_stack: { name: string; in_jd: boolean; in_resume: boolean; resume_quote: string }[];
      requirements: { requirement: string; status: "matched" | "partial" | "missing"; resume_quote: string; explanation: string }[];
      claims: { claim: string; resume_quote: string }[];
    };
    repositories: RepositoryCheck[];
    claims: CheckedClaim[];
  } | null;
  provenance: { provider: string; model: string } | null;
};
