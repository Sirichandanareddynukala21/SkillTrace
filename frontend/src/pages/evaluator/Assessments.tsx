import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { api } from "../../api/client";
import type { Assessment, AssessmentDetail as Detail, AssessmentRow, Assignment, Evidence, Question } from "../../api/types";
import { CodeBlock } from "../../components/CodeBlock";
import {
  Button, Chip, Empty, ErrorNote, input, LinkButton, Loading, PageTitle, ProgressLine, repoName, shortSha, td, th,
  type Tone, when,
} from "../../components/ui";
import { AssignmentTable } from "./Assignments";
import { repoState, useRepos } from "./Repositories";

const STATUS_TONE: Record<Assessment["status"], Tone> = { draft: "review", published: "verified", archived: "neutral" };
const TYPE_LABEL: Record<string, string> = {
  implementation: "Implementation",
  responsibility: "File responsibility",
  flow: "Execution flow",
  design: "Design reasoning",
  cross_file: "Cross-file",
};
const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

export function Assessments() {
  const list = useQuery({ queryKey: ["assessments"], queryFn: async () => (await api.get<AssessmentRow[]>("/assessments")).data });
  return (
    <>
      <PageTitle title="Assessments" hint="Step 2. An assessment is a set of questions about one repository. Publish it, then invite candidates from its page.">
        <LinkButton to="/assessments/new">New assessment</LinkButton>
      </PageTitle>
      {list.isPending && <Loading>Loading assessments…</Loading>}
      <ErrorNote error={list.error} />
      {list.data?.length === 0 && <Empty>No assessments yet. Add a repository to create your first one.</Empty>}
      {!!list.data?.length && (
        <div className="mt-6 overflow-x-auto">
          <table className="w-full min-w-[640px] text-left">
            <thead>
              <tr className="border-b border-rule">
                <th className={th}>Assessment</th>
                <th className={th}>Repository</th>
                <th className={th}>Status</th>
                <th className={th}>Questions</th>
                <th className={th}>Invited</th>
                <th className={th}>Created</th>
              </tr>
            </thead>
            <tbody>
              {list.data.map((a) => (
                <tr key={a.id} className="border-b border-rule">
                  <td className={td}>
                    <Link to={`/assessments/${a.id}`} className="font-bold underline-offset-4 hover:underline">{a.title}</Link>
                    <div className="text-sm text-pencil">{a.duration_minutes} minutes</div>
                  </td>
                  <td className={td}>{repoName(a.repo?.url)}<div className="font-mono text-sm text-pencil">{shortSha(a.repo?.commit_sha)}</div></td>
                  <td className={td}><Chip tone={STATUS_TONE[a.status]}>{capital(a.status)}</Chip></td>
                  <td className={td}>{a.questions} of {a.question_count}</td>
                  <td className={td}>{a.assignments}</td>
                  <td className={td}>{when(a.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

export function AssessmentNew() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const repos = useRepos();
  const ready = repos.data?.filter((r) => repoState(r).label === "Ready") ?? [];
  const create = useMutation({
    mutationFn: async (body: Record<string, unknown>) => (await api.post<Assessment>("/assessments", body)).data,
    onSuccess: (assessment) => {
      toast.success("Assessment created");
      navigate(`/assessments/${assessment.id}`);
    },
  });

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    create.mutate({
      title: form.get("title"),
      description: form.get("description"),
      repo_id: form.get("repo_id"),
      duration_minutes: Number(form.get("duration_minutes")),
      question_count: Number(form.get("question_count")),
    });
  }

  return (
    <>
      <PageTitle title="New assessment" />
      {repos.isPending && <Loading>Loading repositories…</Loading>}
      <ErrorNote error={repos.error} />
      {repos.data && ready.length === 0 && (
        <Empty>No repository is ready yet. <Link className="underline" to="/repositories">Add a repository</Link> and wait for ingestion to finish.</Empty>
      )}
      {ready.length > 0 && (
        <form onSubmit={onSubmit} className="mt-6 grid max-w-2xl gap-4">
          <label>Title<input name="title" required minLength={3} maxLength={160} className={input} /></label>
          <label>Description (shown to the candidate)<textarea name="description" rows={3} maxLength={2000} className={input} /></label>
          <label>
            Repository
            <select name="repo_id" required defaultValue={params.get("repo") ?? ready[0].id} className={input}>
              {ready.map((r) => <option key={r.id} value={r.id}>{repoName(r.url)} · {shortSha(r.commit_sha)}</option>)}
            </select>
          </label>
          <div className="grid gap-4 sm:grid-cols-2">
            <label>Duration in minutes<input name="duration_minutes" type="number" min={5} max={180} defaultValue={30} required className={input} /></label>
            <label>Number of questions<input name="question_count" type="number" min={1} max={12} defaultValue={8} required className={input} /></label>
          </div>
          <ErrorNote error={create.error} />
          <div><Button type="submit" disabled={create.isPending}>{create.isPending ? "Creating assessment…" : "Create assessment"}</Button></div>
        </form>
      )}
    </>
  );
}

function QuestionReview({ question, evidence, editable, onChanged }: {
  question: Question; evidence: Record<string, Evidence>; editable: boolean; onChanged: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [open, setOpen] = useState(false);
  const save = useMutation({
    mutationFn: async (body: { text: string; rubric: string[] }) => (await api.patch(`/questions/${question.id}`, body)).data,
    onSuccess: () => { toast.success("Question saved"); setEditing(false); onChanged(); },
  });
  const regenerate = useMutation({
    mutationFn: async () => (await api.post(`/questions/${question.id}/regenerate`)).data,
    onSuccess: () => { toast.success("Question regenerated"); onChanged(); },
  });
  const remove = useMutation({
    mutationFn: async () => (await api.delete(`/questions/${question.id}`)).data,
    onSuccess: () => { toast.success("Question removed"); onChanged(); },
  });
  const chunks = question.evidence_chunk_ids.map((id) => evidence[id]).filter(Boolean);
  const seed = chunks[0];

  return (
    <li className="border-t border-rule py-5">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-bold">Question {question.position}</span>
        <Chip>{TYPE_LABEL[question.type] ?? question.type}</Chip>
        <Chip>{capital(question.difficulty)}</Chip>
        {seed && <span className="font-mono text-sm text-pencil">{seed.file_path} · lines {seed.start_line}–{seed.end_line}</span>}
      </div>
      {editing ? (
        <form
          className="mt-3 grid gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            save.mutate({ text: String(form.get("text")), rubric: String(form.get("rubric")).split("\n") });
          }}
        >
          <label>Question<textarea name="text" rows={3} defaultValue={question.text} required minLength={10} className={input} /></label>
          <label>Rubric, one point per line<textarea name="rubric" rows={4} defaultValue={question.rubric.join("\n")} required className={input} /></label>
          <ErrorNote error={save.error} />
          <div className="flex gap-2">
            <Button type="submit" disabled={save.isPending}>Save question</Button>
            <Button quiet onClick={() => setEditing(false)}>Cancel</Button>
          </div>
        </form>
      ) : (
        <>
          <p className="mt-3 text-lg">{question.text}</p>
          <p className="mt-3 text-pencil">Rubric: a correct answer must</p>
          <ol className="ml-5 list-decimal">{question.rubric.map((point) => <li key={point}>{point}</li>)}</ol>
        </>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        <Button quiet aria-expanded={open} onClick={() => setOpen((o) => !o)}>{open ? "Hide evidence" : `Show evidence (${chunks.length})`}</Button>
        {editable && !editing && (
          <>
            <Button quiet onClick={() => setEditing(true)}>Edit</Button>
            <Button quiet disabled={regenerate.isPending} onClick={() => regenerate.mutate()}>{regenerate.isPending ? "Regenerating…" : "Regenerate"}</Button>
            <Button quiet disabled={remove.isPending} onClick={() => remove.mutate()}>Remove</Button>
          </>
        )}
      </div>
      <ErrorNote error={regenerate.error ?? remove.error} />
      {open && (
        <div className="mt-4 grid gap-4">
          <p className="text-pencil">Reference answer: {question.reference_answer}</p>
          {chunks.map((chunk, index) => (
            <CodeBlock key={chunk.chunk_id} evidence={chunk} label={index === 0 ? "Asked about" : "Related code"} />
          ))}
          {chunks.length === 0 && <p className="text-redpen">This question has no repository evidence. Regenerate or remove it.</p>}
        </div>
      )}
    </li>
  );
}

export function AssessmentDetail() {
  const { id } = useParams();
  const client = useQueryClient();
  const detail = useQuery({
    queryKey: ["assessment", id],
    queryFn: async () => (await api.get<Detail>(`/assessments/${id}`)).data,
    refetchInterval: (q) => (q.state.data?.generation_status === "running" ? 2000 : false),
  });
  const assignments = useQuery({
    queryKey: ["assignments"],
    queryFn: async () => (await api.get<Assignment[]>("/assignments")).data,
    enabled: detail.data?.status !== "draft",
  });
  const refresh = () => {
    void client.invalidateQueries({ queryKey: ["assessment", id] });
    void client.invalidateQueries({ queryKey: ["assignments"] });
  };
  const generate = useMutation({
    mutationFn: async (replace: boolean) => (await api.post(`/assessments/${id}/generate-questions`, null, { params: { replace } })).data,
    onSuccess: () => { toast.success("Question generation started"); refresh(); },
  });
  const publish = useMutation({
    mutationFn: async () => (await api.post(`/assessments/${id}/publish`)).data,
    onSuccess: () => { toast.success("Assessment published"); refresh(); },
  });
  const assign = useMutation({
    mutationFn: async (email: string) => (await api.post<Assignment>(`/assessments/${id}/assign`, { candidate_email: email })).data,
    onSuccess: (assigned) => {
      if (assigned.invite_error) toast.warning(assigned.invite_error, { duration: 10_000 });
      else toast.success("Candidate assigned and invitation email sent");
      refresh();
    },
  });

  if (detail.isPending) return <Loading>Loading assessment…</Loading>;
  if (detail.error) return <ErrorNote error={detail.error} />;
  const a = detail.data;
  const draft = a.status === "draft";
  const generating = a.generation_status === "running";
  const missing = a.question_count - a.questions.length;
  const mine = assignments.data?.filter((x) => x.assessment_id === a.id) ?? [];

  return (
    <>
      <PageTitle title={a.title}>
        <Chip tone={STATUS_TONE[a.status]}>{capital(a.status)}</Chip>
        {draft && (
          <Button disabled={publish.isPending || generating || a.questions.length === 0} onClick={() => publish.mutate()}>
            {publish.isPending ? "Publishing…" : "Publish assessment"}
          </Button>
        )}
      </PageTitle>
      {a.description && <p className="mt-2 max-w-3xl text-pencil">{a.description}</p>}
      <p className="mt-2">
        <Link className="underline underline-offset-4" to={`/repositories/${a.repo_id}`}>{repoName(a.repo?.url)}</Link>
        <span className="font-mono text-sm text-pencil"> at {shortSha(a.repo?.commit_sha)}</span>
        {" · "}{a.duration_minutes} minutes · {a.questions.length} of {a.question_count} questions
      </p>
      <ErrorNote error={publish.error} />

      {!draft && (
        <section className="mt-8 border-t border-rule pt-6">
          <h2 className="text-lg font-bold">Candidates</h2>
          {a.status === "published" && (
            <form
              className="mt-3 flex flex-wrap items-end gap-3"
              onSubmit={(event) => {
                event.preventDefault();
                const form = event.currentTarget;
                assign.mutate(String(new FormData(form).get("email")), { onSuccess: () => form.reset() });
              }}
            >
              <label className="min-w-64 flex-1">Candidate's email<input name="email" type="email" required placeholder="candidate@example.com" className={input} /></label>
              <Button type="submit" disabled={assign.isPending}>{assign.isPending ? "Assigning…" : "Assign candidate"}</Button>
            </form>
          )}
          <ErrorNote error={assign.error ?? assignments.error} />
          {mine.length === 0 ? <Empty>Nobody invited yet. Invite a candidate by email; it shows up in their account straight away.</Empty> : <AssignmentTable rows={mine} />}
        </section>
      )}

      <section className="mt-8 border-t border-rule pt-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-lg font-bold">Questions</h2>
          {draft && (
            <div className="flex flex-wrap gap-2">
              {missing > 0 && (
                <Button disabled={generating || generate.isPending} onClick={() => generate.mutate(false)}>
                  {a.questions.length === 0 ? `Generate ${a.question_count} questions` : `Generate ${missing} more`}
                </Button>
              )}
              {a.questions.length > 0 && (
                <Button quiet disabled={generating || generate.isPending} onClick={() => generate.mutate(true)}>Regenerate all</Button>
              )}
            </div>
          )}
        </div>
        {generating && (
          <div className="mt-4" role="status">
            <ProgressLine value={a.questions.length / a.question_count} />
            <p className="mt-2 text-pencil">Generating questions… {a.questions.length} of {a.question_count} written from the repository's code.</p>
          </div>
        )}
        <ErrorNote error={generate.error ?? a.generation_error} />
        {a.questions.length === 0 && !generating && (
          <Empty>No questions yet. Generate them from the repository, then review each one before publishing.</Empty>
        )}
        <ol className="mt-4">
          {a.questions.map((q) => <QuestionReview key={q.id} question={q} evidence={a.evidence} editable={draft && !generating} onChanged={refresh} />)}
        </ol>
      </section>
    </>
  );
}
