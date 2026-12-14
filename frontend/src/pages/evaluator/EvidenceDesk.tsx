import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useCallback, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { toast } from "sonner";
import { api } from "../../api/client";
import type { Citation, Desk, Evaluation, RubricResult } from "../../api/types";
import { CodeBlock } from "../../components/CodeBlock";
import { TraceLine } from "../../components/TraceLine";
import { Button, Chip, ErrorNote, Loading, PageTitle, repoName, shortSha, type Tone, when } from "../../components/ui";
import { Authenticity, scoreText } from "./Assignments";

const VERDICT: Record<RubricResult["verdict"], { label: string; tone: Tone }> = {
  met: { label: "Met", tone: "verified" },
  partial: { label: "Partly", tone: "review" },
  missed: { label: "Missed", tone: "neutral" },
  contradicted: { label: "Contradicted", tone: "redpen" },
};
const CLAIM: Record<string, { label: string; tone: Tone }> = {
  supported: { label: "Supported by the code", tone: "verified" },
  contradicted: { label: "Contradicted by the code", tone: "redpen" },
  unverified: { label: "Not verifiable from the evidence", tone: "neutral" },
};

type Active = { key: string; citation: Citation; red: boolean };

/** A statement that can be traced to code. Clicking it highlights the cited lines and draws the trace. */
function Traceable({ id, citations, red = false, active, onTrace, register, children }: {
  id: string; citations: Citation[]; red?: boolean; active: Active | null;
  onTrace: (next: Active) => void; register: (key: string, element: HTMLElement | null) => void; children: ReactNode;
}) {
  if (citations.length === 0) return <div className="py-2">{children}</div>;
  const citation = citations[0];
  const selected = active?.key === id;
  return (
    <button
      type="button"
      ref={(element) => register(id, element)}
      aria-pressed={selected}
      onClick={() => onTrace({ key: id, citation, red })}
      className={`block w-full rounded-xl px-3 py-2 text-left hover:bg-paper ${selected ? "bg-paper" : ""}`}
    >
      {children}
      <span className="mt-1 block font-mono text-sm text-pencil">
        {citation.file_path}:{citation.start_line}–{citation.end_line} · show in code
      </span>
    </button>
  );
}

function Section({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return (
    <section className="mt-6">
      <h3 className="font-bold">{title}</h3>
      {hint && <p className="text-sm text-pencil">{hint}</p>}
      <div className="mt-1">{children}</div>
    </section>
  );
}

function EvaluationView({ evaluation, rubric, prefix, active, onTrace, register }: {
  evaluation: Evaluation; rubric: string[]; prefix: string; active: Active | null;
  onTrace: (next: Active) => void; register: (key: string, element: HTMLElement | null) => void;
}) {
  if (evaluation.status === "failed") return <ErrorNote error={`Evaluation failed: ${evaluation.error}`} />;
  const trace = { active, onTrace, register };
  return (
    <>
      <p className="mt-2">{evaluation.summary}</p>
      <Section title="Rubric" hint="Each point is marked from the answer and the code. Score = points met (partly met counts half).">
        {evaluation.rubric_results?.map((r) => (
          <Traceable key={r.point} id={`${prefix}-rubric-${r.point}`} citations={r.citations} red={r.verdict === "contradicted"} {...trace}>
            <span className="flex flex-wrap items-baseline gap-2">
              <Chip tone={VERDICT[r.verdict].tone}>{VERDICT[r.verdict].label}</Chip>
              <span>{rubric[r.point - 1]}</span>
            </span>
            {r.candidate_said && <span className="mt-1 block text-pencil">Candidate wrote: “{r.candidate_said}”</span>}
            {r.note && <span className="block text-sm text-pencil">{r.note}</span>}
          </Traceable>
        ))}
      </Section>
      <Section title="Observed in the repository" hint="Facts the cited code shows directly.">
        {evaluation.observed?.length ? evaluation.observed.map((o, i) => (
          <Traceable key={i} id={`${prefix}-observed-${i}`} citations={o.citations} {...trace}>{o.text}</Traceable>
        )) : <p className="py-2 text-pencil">Nothing recorded.</p>}
      </Section>
      <Section title="Candidate claimed" hint="What the candidate said, checked against the code.">
        {evaluation.candidate_claims?.length ? evaluation.candidate_claims.map((c, i) => (
          <Traceable key={i} id={`${prefix}-claim-${i}`} citations={c.citations} red={c.status === "contradicted"} {...trace}>
            <span className="flex flex-wrap items-baseline gap-2">
              <Chip tone={CLAIM[c.status].tone}>{CLAIM[c.status].label}</Chip>
              <span>{c.claim}</span>
            </span>
          </Traceable>
        )) : <p className="py-2 text-pencil">No specific claims recorded.</p>}
      </Section>
      <Section title="Evaluator inference" hint="The AI judge's reasoning beyond the evidence. Not a fact about the repository.">
        {evaluation.inferences?.length ? (
          <ul className="ml-5 list-disc">{evaluation.inferences.map((text) => <li key={text}>{text}</li>)}</ul>
        ) : <p className="py-2 text-pencil">None.</p>}
      </Section>
      {(!!evaluation.strengths?.length || !!evaluation.gaps?.length) && (
        <div className="mt-6 grid gap-6 sm:grid-cols-2">
          <div><h3 className="font-bold">Explained correctly</h3><ul className="ml-5 list-disc">{evaluation.strengths?.map((s) => <li key={s}>{s}</li>)}</ul></div>
          <div><h3 className="font-bold">Missing or incorrect</h3><ul className="ml-5 list-disc">{evaluation.gaps?.map((g) => <li key={g}>{g}</li>)}</ul></div>
        </div>
      )}
    </>
  );
}

export function EvidenceDesk() {
  const { id } = useParams();
  const client = useQueryClient();
  const [current, setCurrent] = useState(0);
  const [active, setActive] = useState<Active | null>(null);
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const container = useRef<HTMLDivElement>(null);
  const sources = useRef(new Map<string, HTMLElement>());
  const fromRef = useRef<HTMLElement | null>(null);
  const toRef = useRef<HTMLElement | null>(null);

  const desk = useQuery({
    queryKey: ["desk", id],
    queryFn: async () => (await api.get<Desk>(`/assignments/${id}/evidence-desk`)).data,
    refetchInterval: (q) => (q.state.data?.assignment.evaluation_status === "running" ? 3000 : false),
  });
  const rerun = useMutation({
    mutationFn: async () => (await api.post(`/assignments/${id}/evaluate`)).data,
    onSuccess: () => { toast.success("Evaluation started"); void client.invalidateQueries({ queryKey: ["desk", id] }); },
  });
  const register = useCallback((key: string, element: HTMLElement | null) => {
    if (element) sources.current.set(key, element);
    else sources.current.delete(key);
  }, []);
  const onAnchor = useCallback((element: HTMLElement | null) => {
    if (!element) return;
    element.scrollIntoView({ block: "center", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    setAnchor(element);
    // Depends on the selection so React calls it again even when two statements cite the same line.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active?.key]);

  if (desk.isPending) return <Loading>Loading the Evidence Desk…</Loading>;
  if (desk.error) return <ErrorNote error={desk.error} />;
  const { assignment, repo, items, evidence } = desk.data;
  const item = items[Math.min(current, items.length - 1)];
  if (!item) return <ErrorNote error="This assessment has no questions." />;
  const { question, answer, evaluation } = item;
  const questionIds = new Set(question.evidence_chunk_ids);
  const chunkIds = [...new Set([...question.evidence_chunk_ids, ...(evaluation?.evidence_chunk_ids ?? [])])];
  fromRef.current = active ? sources.current.get(active.key) ?? null : null;
  toRef.current = anchor;

  const select = (index: number) => { setCurrent(index); setActive(null); setAnchor(null); };

  return (
    <div ref={container} className="relative">
      <PageTitle title="Evidence Desk" hint="One candidate's result. Rubric score = how complete the answers are. Authenticity = how much of what they said the code confirms.">
        {assignment.evaluation_status === "failed" && (
          <Button quiet disabled={rerun.isPending} onClick={() => rerun.mutate()}>Run evaluation again</Button>
        )}
      </PageTitle>
      <ErrorNote error={rerun.error} />
      <dl className="mt-4 grid gap-x-8 gap-y-2 border-y border-rule py-4 sm:grid-cols-2 lg:grid-cols-5">
        <div><dt className="text-pencil">Candidate</dt><dd>{assignment.candidate_name} · {assignment.candidate_email}</dd></div>
        <div><dt className="text-pencil">Assessment</dt><dd><Link className="underline underline-offset-4" to={`/assessments/${assignment.assessment_id}`}>{assignment.assessment_title}</Link></dd></div>
        <div><dt className="text-pencil">Rubric score</dt><dd className="font-bold">{scoreText(assignment)} <span className="font-normal text-pencil">· {assignment.answered} of {assignment.question_count} answered</span></dd></div>
        <div><dt className="text-pencil">Authenticity</dt><dd><Authenticity a={assignment} /></dd></div>
        <div><dt className="text-pencil">Repository</dt><dd>{repoName(repo?.url)} <span className="font-mono text-sm text-pencil">at {shortSha(repo?.commit_sha)}</span></dd></div>
      </dl>
      {assignment.evaluation_status === "running" && <Loading>Evaluating the answers against the repository…</Loading>}

      <nav aria-label="Questions" className="mt-4 flex flex-wrap gap-2">
        {items.map((entry, index) => (
          <button
            key={entry.question.id}
            type="button"
            aria-current={index === current}
            onClick={() => select(index)}
            className={`rounded-full border px-3 py-1 ${index === current ? "border-graphite bg-graphite text-sheet" : "border-rule hover:bg-paper"}`}
          >
            Q{entry.question.position}
            <span className="ml-2 text-sm">
              {entry.evaluation?.status === "done" ? `${Math.round(entry.evaluation.score ?? 0)}%` : entry.answer ? "…" : "no answer"}
            </span>
          </button>
        ))}
      </nav>

      <div className="mt-6 grid gap-8 lg:grid-cols-2">
        <div className="min-w-0">
          <h2 className="text-lg font-bold">Question {question.position}</h2>
          <p className="mt-1 text-lg">{question.text}</p>
          <Section title="Candidate's answer">
            {answer ? (
              <>
                <p className="whitespace-pre-wrap rounded-xl border border-rule px-4 py-3">{answer.text}</p>
                <p className="mt-1 text-sm text-pencil">Saved {when(answer.submitted_at)}</p>
              </>
            ) : <p className="text-pencil">Not answered. This question scores 0.</p>}
          </Section>
          {answer && !evaluation && <Loading>Waiting for evaluation…</Loading>}
          {evaluation && (
            <Section title={`Evaluation${evaluation.score !== null ? ` · ${Math.round(evaluation.score)}%` : ""}`}>
              <EvaluationView evaluation={evaluation} rubric={question.rubric} prefix={question.id} active={active} onTrace={(next) => { setAnchor(null); setActive(next); }} register={register} />
            </Section>
          )}
          <Section title="Provenance">
            <p className="text-sm">
              Repository {repoName(repo?.url)}, commit <span className="font-mono">{repo?.commit_sha}</span>.
              {evaluation?.provenance && ` Judged by ${evaluation.provenance.provider} / ${evaluation.provenance.model}${evaluation.provenance.fallback_used ? " (fallback)" : ""}.`}
              {question.generation && ` Question written by ${question.generation.provider} / ${question.generation.model}.`}
            </p>
          </Section>
        </div>

        <div className="min-w-0">
          <h2 className="text-lg font-bold">Repository evidence</h2>
          <p className="text-sm text-pencil">The code this question and evaluation were grounded in. Select a statement on the left to see its lines.</p>
          <div className="mt-3 grid gap-4">
            {chunkIds.map((chunkId) => evidence[chunkId] && (
              <CodeBlock
                key={chunkId}
                evidence={evidence[chunkId]}
                highlight={active?.citation}
                anchorRef={onAnchor}
                label={questionIds.has(chunkId) ? "Question evidence" : "Found from the answer"}
              />
            ))}
          </div>
        </div>
      </div>
      {active && anchor && fromRef.current && (
        <TraceLine key={active.key} containerRef={container} fromRef={fromRef} toRef={toRef} color={active.red ? "var(--redpen)" : "var(--graphite)"} />
      )}
    </div>
  );
}
