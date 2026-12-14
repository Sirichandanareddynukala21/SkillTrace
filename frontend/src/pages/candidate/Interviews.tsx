import { Chip, Empty, ErrorNote, LinkButton, Loading, PageTitle, td, th, when } from "../../components/ui";
import { finished, useAssignments } from "../evaluator/Assignments";

/** The candidate's own interviews: the ones still to take, or the finished ones. */
export function Interviews({ completed = false }: { completed?: boolean }) {
  const list = useAssignments();
  const rows = list.data?.filter((a) => finished(a) === completed) ?? [];
  return (
    <>
      <PageTitle title={completed ? "Completed interviews" : "Assigned interviews"} />
      {list.isPending && <Loading>Loading your interviews…</Loading>}
      <ErrorNote error={list.error} />
      {list.data && rows.length === 0 && (
        <Empty>
          {completed ? "No completed interviews yet." : "No interviews assigned yet. Your evaluator will assign one to you."}
        </Empty>
      )}
      {rows.length > 0 && (
        <div className="mt-6 overflow-x-auto">
          <table className="w-full min-w-[520px] text-left">
            <thead>
              <tr className="border-b border-rule">
                <th className={th}>Interview</th>
                <th className={th}>Length</th>
                <th className={th}>{completed ? "Finished" : "Assigned"}</th>
                <th className={th}>Status</th>
                <th className={th} />
              </tr>
            </thead>
            <tbody>
              {rows.map((a) => (
                <tr key={a.id} className="border-b border-rule">
                  <td className={td}><span className="font-bold">{a.assessment_title}</span>{a.assigned_by && <div className="text-sm text-pencil">Sent by {a.assigned_by}</div>}</td>
                  <td className={td}>{a.question_count} questions · {a.duration_minutes} minutes</td>
                  <td className={td}>{when(completed ? a.completed_at : a.assigned_at)}</td>
                  <td className={td}>
                    {a.status === "completed" && <Chip tone="verified">Submitted</Chip>}
                    {a.status === "expired" && <Chip tone="redpen">Time ran out</Chip>}
                    {a.status === "in_progress" && <Chip tone="review">In progress</Chip>}
                    {a.status === "assigned" && (a.assessment_status === "published" ? <Chip tone="info">New · not started</Chip> : <Chip>Closed</Chip>)}
                  </td>
                  <td className={`${td} text-right`}>
                    {a.status === "in_progress" && <LinkButton to={`/interviews/${a.id}`}>Continue interview</LinkButton>}
                    {a.status === "assigned" && a.assessment_status === "published" && <LinkButton to={`/interviews/${a.id}`}>Open interview</LinkButton>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {completed && rows.length > 0 && <p className="mt-4 text-pencil">Your evaluator sees the results. Scores are not shown here.</p>}
    </>
  );
}
