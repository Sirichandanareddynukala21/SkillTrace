import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { api } from "../../api/client";
import type { Assignment } from "../../api/types";
import { Button, Chip, Empty, ErrorNote, Legend, Loading, PageTitle, td, th, type Tone, when } from "../../components/ui";

const STATUS: Record<Assignment["status"], { label: string; tone: Tone }> = {
  assigned: { label: "Invited · not started", tone: "info" },
  in_progress: { label: "Answering now", tone: "review" },
  completed: { label: "Submitted", tone: "verified" },
  expired: { label: "Time ran out", tone: "redpen" },
};
export const finished = (a: Assignment) => a.status === "completed" || a.status === "expired";
const active = (a: Assignment) => a.status === "in_progress" || a.evaluation_status === "running";

export function useAssignments() {
  return useQuery({
    queryKey: ["assignments"],
    queryFn: async () => (await api.get<Assignment[]>("/assignments")).data,
    // ponytail: polling, so a new invitation or a submitted interview shows up without a refresh.
    // Server-sent events if 15 seconds ever feels slow.
    refetchInterval: (query) => (query.state.data?.some(active) ? 3000 : 15000),
  });
}

export function scoreText(a: Assignment): string {
  if (!finished(a)) return "–";
  if (a.evaluation_status === "running") return "Evaluating…";
  if (a.evaluation_status === "failed") return "Evaluation failed";
  return a.score === null ? "–" : `${Math.round(a.score)}%`;
}

/** How much of what the candidate said the code confirms, with the counts behind the number. */
export function Authenticity({ a }: { a: Assignment }) {
  const found = a.authenticity;
  if (!found) return <>–</>;
  // ponytail: fixed bands. Tune once there are real interviews to compare against.
  const band: { label: string; tone: Tone } =
    found.score >= 75 ? { label: "Matches the code", tone: "verified" }
    : found.score >= 50 ? { label: "Needs a closer look", tone: "review" }
    : { label: "Doubtful", tone: "redpen" };
  return (
    <>
      <Chip tone={band.tone}>{Math.round(found.score)}% · {band.label}</Chip>
      <div className="mt-1 text-sm text-pencil">
        {found.supported} backed by code · {found.unverified} can't be checked · {found.contradicted} contradicted
      </div>
    </>
  );
}

/** Whether the invitation email went out, with a way to try again if it did not. */
function Invite({ a }: { a: Assignment }) {
  const client = useQueryClient();
  const again = useMutation({
    mutationFn: async () => (await api.post<Assignment>(`/assignments/${a.id}/send-invitation`)).data,
    onSuccess: (sent) => {
      if (sent.invite_error) toast.warning(sent.invite_error, { duration: 10_000 });
      else toast.success("Invitation email sent");
      void client.invalidateQueries({ queryKey: ["assignments"] });
    },
  });
  return (
    <>
      {when(a.assigned_at)}
      <div className="mt-1 flex flex-wrap items-center gap-2">
        {a.invite_status === "sent" && <Chip tone="verified">Email sent</Chip>}
        {a.invite_status === "failed" && <Chip tone="redpen">Email not sent</Chip>}
        {a.invite_status === "failed" && a.status === "assigned" && (
          <Button quiet className="px-3 py-0.5 text-sm" disabled={again.isPending} onClick={() => again.mutate()}>
            {again.isPending ? "Sending…" : "Send email again"}
          </Button>
        )}
      </div>
      {a.invite_status === "failed" && <div className="mt-1 max-w-xs text-sm text-pencil">The candidate still sees this interview when they sign in.</div>}
      <ErrorNote error={again.error} />
    </>
  );
}

type View = "invitations" | "results" | "all";

export function AssignmentTable({ rows, view = "all", showAssessment = false }: { rows: Assignment[]; view?: View; showAssessment?: boolean }) {
  const results = view !== "invitations";
  return (
    <div className="mt-4 overflow-x-auto">
      <table className="w-full min-w-[640px] text-left">
        <thead>
          <tr className="border-b border-rule">
            <th className={th}>Candidate</th>
            {showAssessment && <th className={th}>Assessment</th>}
            <th className={th}>Status</th>
            {view !== "results" && <th className={th}>Invited</th>}
            <th className={th}>Answered</th>
            {results && <th className={th}>Rubric score</th>}
            {results && <th className={th}>Authenticity</th>}
            {results && <th className={th}>Finished</th>}
            {results && <th className={th} />}
          </tr>
        </thead>
        <tbody>
          {rows.map((a) => (
            <tr key={a.id} className="border-b border-rule">
              <td className={td}>{a.candidate_name}<div className="text-sm text-pencil">{a.candidate_email}</div></td>
              {showAssessment && (
                <td className={td}><Link className="underline-offset-4 hover:underline" to={`/assessments/${a.assessment_id}`}>{a.assessment_title}</Link></td>
              )}
              <td className={td}><Chip tone={STATUS[a.status].tone}>{STATUS[a.status].label}</Chip></td>
              {view !== "results" && <td className={td}><Invite a={a} /></td>}
              <td className={td}>{a.status === "assigned" ? "–" : `${a.answered ?? 0} of ${a.question_count}`}</td>
              {results && <td className={`${td} font-bold`}>{scoreText(a)}</td>}
              {results && <td className={td}><Authenticity a={a} /></td>}
              {results && <td className={td}>{when(a.completed_at)}</td>}
              {results && (
                <td className={`${td} text-right`}>
                  {finished(a) && <Link className="font-bold underline underline-offset-4" to={`/assignments/${a.id}/evidence`}>Open Evidence Desk</Link>}
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** "Invitations": interviews still out with candidates. "Results": finished ones, with their scores. */
export function Assignments({ finishedOnly = false }: { finishedOnly?: boolean }) {
  const list = useAssignments();
  const rows = list.data?.filter((a) => finished(a) === finishedOnly) ?? [];
  return (
    <>
      {finishedOnly
        ? <PageTitle title="Results" hint="Step 5. Finished interviews. Rubric score = how complete the answers are. Authenticity = how much of what the candidate said the code confirms. Open the Evidence Desk to see why." />
        : <PageTitle title="Invitations" hint="Steps 3 and 4. Interviews you have sent that are not finished yet. To invite someone, open a published assessment." />}
      {list.isPending && <Loading>Loading {finishedOnly ? "results" : "invitations"}…</Loading>}
      <ErrorNote error={list.error} />
      {list.data && rows.length === 0 && (
        <Empty>
          {finishedOnly
            ? "No finished interviews yet. Results appear here on their own when a candidate submits."
            : "Nothing waiting on a candidate. Publish an assessment, then invite a candidate from its page."}
        </Empty>
      )}
      {rows.length > 0 && <AssignmentTable rows={rows} view={finishedOnly ? "results" : "invitations"} showAssessment />}
      {rows.length > 0 && <Legend />}
    </>
  );
}
