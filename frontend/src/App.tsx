import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { type Role, signInPath } from "./api/client";
import { AppShell } from "./components/AppShell";
import { HOME, useAuth } from "./lib/auth";
import { Interview } from "./pages/candidate/Interview";
import { Interviews } from "./pages/candidate/Interviews";
import { MyResume } from "./pages/candidate/MyResume";
import { Dashboard } from "./pages/Dashboard";
import { AssessmentDetail, AssessmentNew, Assessments } from "./pages/evaluator/Assessments";
import { Assignments } from "./pages/evaluator/Assignments";
import { EvidenceDesk } from "./pages/evaluator/EvidenceDesk";
import { ResumeCompare, Resumes } from "./pages/evaluator/Resumes";
import { Repositories, RepositoryDetail } from "./pages/evaluator/Repositories";
import { SystemHealth } from "./pages/Home";
import { SignIn } from "./pages/SignIn";

/** Sends signed-out users to sign in, and signed-in users to their own home if the role doesn't fit.

The backend enforces the same rules; this only keeps people off screens that would show them errors. */
function Only({ roles, children }: { roles: Role[]; children: React.ReactNode }) {
  const { user } = useAuth();
  const { pathname } = useLocation();
  if (!user) return <Navigate to={signInPath(pathname)} replace />;
  if (!roles.includes(user.role)) return <Navigate to={HOME[user.role]} replace />;
  return children;
}

const evaluator = (page: React.ReactNode) => <Only roles={["evaluator"]}>{page}</Only>;
const candidate = (page: React.ReactNode) => <Only roles={["candidate"]}>{page}</Only>;

export function App() {
  const { user } = useAuth();
  return (
    <Routes>
      <Route path="/signin" element={<SignIn />} />
      <Route element={<AppShell />}>
        <Route path="/dashboard" element={<Only roles={["evaluator", "candidate"]}><Dashboard /></Only>} />
        <Route path="/repositories" element={evaluator(<Repositories />)} />
        <Route path="/repositories/:id" element={evaluator(<RepositoryDetail />)} />
        <Route path="/resumes" element={evaluator(<Resumes />)} />
        <Route path="/resumes/:id" element={evaluator(<ResumeCompare />)} />
        <Route path="/my-resume" element={candidate(<MyResume />)} />
        <Route path="/assessments" element={evaluator(<Assessments />)} />
        <Route path="/assessments/new" element={evaluator(<AssessmentNew />)} />
        <Route path="/assessments/:id" element={evaluator(<AssessmentDetail />)} />
        <Route path="/assignments" element={evaluator(<Assignments />)} />
        <Route path="/evaluations" element={evaluator(<Assignments finishedOnly />)} />
        <Route path="/assignments/:id/evidence" element={evaluator(<EvidenceDesk />)} />
        <Route path="/interviews" element={candidate(<Interviews />)} />
        <Route path="/completed" element={candidate(<Interviews completed />)} />
        <Route path="/interviews/:id" element={candidate(<Interview />)} />
        <Route path="/health" element={<Only roles={["admin"]}><SystemHealth /></Only>} />
      </Route>
      <Route path="*" element={<Navigate to={user ? HOME[user.role] : "/signin"} replace />} />
    </Routes>
  );
}
