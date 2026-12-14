import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { AssessmentRow, Resume } from "../api/types";
import { Flow } from "../components/Flow";
import { ErrorNote, Legend, LinkButton, Loading, PageTitle } from "../components/ui";
import { useAuth } from "../lib/auth";
import { ResumeUpload } from "./candidate/MyResume";
import { finished, useAssignments } from "./evaluator/Assignments";
import { repoState, useRepos } from "./evaluator/Repositories";
import { ResumesUploaded } from "./evaluator/Resumes";

function EvaluatorDashboard() {
  const repos = useRepos();
  const assignments = useAssignments();
  const assessments = useQuery({ queryKey: ["assessments"], queryFn: async () => (await api.get<AssessmentRow[]>("/assessments")).data });
  if (repos.isPending || assignments.isPending || assessments.isPending) return <Loading>Loading your workspace…</Loading>;
  const error = repos.error ?? assignments.error ?? assessments.error;
  if (error || !repos.data || !assignments.data || !assessments.data) return <ErrorNote error={error} />;
  const ready = repos.data.filter((r) => repoState(r).label === "Ready").length;
  const published = assessments.data.filter((a) => a.status === "published").length;
  const invited = assignments.data.filter((a) => a.status === "assigned").length;
  const answering = assignments.data.filter((a) => a.status === "in_progress").length;
  const done = assignments.data.filter(finished).length;
  return (
    <>
      <Flow
        label="How an assessment runs"
        steps={[
          { title: "Add repository", text: "Paste the GitHub link of the candidate's project.", to: "/repositories", count: ready, done: ready > 0 },
          { title: "Write assessment", text: "AI drafts questions from that code. You review and publish.", to: assessments.data.length ? "/assessments" : "/assessments/new", count: assessments.data.length, done: published > 0 },
          { title: "Invite candidate", text: "Send a published assessment to the candidate's email.", to: published ? "/assessments" : "/assignments", count: invited, done: assignments.data.length > 0 },
          { title: "Candidate answers", text: "They take the timed interview in their own account.", to: "/assignments", count: answering, done: done > 0 },
          { title: "Review results", text: "Rubric score, authenticity, and the code behind every answer.", to: "/evaluations", count: done, done: false },
        ]}
      />
      <Legend />
      <ResumesUploaded />
    </>
  );
}

function CandidateDashboard() {
  const assignments = useAssignments();
  const resumes = useQuery({ queryKey: ["my-resumes"], queryFn: async () => (await api.get<Resume[]>("/resumes/mine")).data });
  if (assignments.isPending) return <Loading>Loading your interviews…</Loading>;
  if (assignments.error || !assignments.data) return <ErrorNote error={assignments.error} />;
  const open = assignments.data.filter((a) => !finished(a));
  const running = open.find((a) => a.status === "in_progress");
  const sender = open[0]?.assigned_by;
  return (
    <>
      <div className="mt-6 flex flex-wrap items-center justify-between gap-4 rounded-xl bg-paper px-4 py-4">
        <span>
          {running ? `“${running.assessment_title}” is in progress and the clock is running.`
            : open.length ? `You have ${open.length} interview${open.length > 1 ? "s" : ""} to take${sender ? `, sent by ${sender}` : ""}.`
            : "No interviews are waiting for you. New invitations appear here on their own."}
        </span>
        {running ? <LinkButton to={`/interviews/${running.id}`}>Continue interview</LinkButton>
          : open.length > 0 && <LinkButton to="/interviews">Open assigned interviews</LinkButton>}
      </div>
      <Flow
        label="How your interview runs"
        steps={[
          { title: "Upload your resume", text: "PDF or Word. Your evaluators see it and compare it with the job.", to: "/my-resume", done: !!resumes.data?.length },
          { title: "Get invited", text: "Your evaluator sends you an interview about your project.", to: "/interviews", count: open.length, done: assignments.data.length > 0 },
          { title: "Answer", text: "Timed questions about your own code, in plain words.", to: running ? `/interviews/${running.id}` : "/interviews", done: assignments.data.length > 0 && open.length === 0 },
          { title: "Submitted", text: "Your evaluator reviews the answers. Scores are not shown here.", to: "/completed", count: assignments.data.length - open.length, done: false },
        ]}
      />
      <ResumeUpload />
    </>
  );
}

export function Dashboard() {
  const { user } = useAuth();
  return (
    <>
      <PageTitle title={`Welcome, ${user?.name ?? ""}`} />
      {user?.role === "candidate" ? <CandidateDashboard /> : <EvaluatorDashboard />}
    </>
  );
}
