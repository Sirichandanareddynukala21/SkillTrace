// @vitest-environment jsdom
// The two critical flows, driven through the real screens and router, with the HTTP layer replaced by a
// small in-memory backend. The real backend is covered by its own tests and by `make phase2-demo`.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MotionGlobalConfig } from "motion/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

const server = vi.hoisted(() => {
  type Call = { method: string; url: string; body?: unknown };
  const calls: Call[] = [];
  const repo = { id: "r1", url: "https://github.com/asha/shop", commit_sha: "abc1234567890", status: "completed", index_status: "current",
    progress: 100, stage: "Ready", stats: { files_indexed: 4, chunks: 12, skipped: {}, failed_file_count: 0 }, created_at: "2026-10-02T09:00:00Z" };
  const chunk = { chunk_id: "c1", repo_id: "r1", commit_sha: "abc1234567890", file_path: "shop/auth.py", start_line: 5, end_line: 7,
    symbol_name: "hash_password", chunk_type: "function", language: "python", content: "def hash_password(plain):\n    salt = bcrypt.gensalt()\n    return bcrypt.hashpw(plain, salt)", rank: 0, found_by: [] };
  const question = (n: number) => ({ id: `q${n}`, position: n, text: `Explain how hash_password works (${n}).`, type: "implementation",
    difficulty: "easy", rubric: [`Mentions the salt (${n})`], key_identifiers: ["hash_password"], reference_answer: "It salts and hashes.",
    evidence_chunk_ids: ["c1"], generation: { provider: "gemini", model: "test" } });
  let state = initial();
  function initial() {
    return {
      assessment: null as null | Record<string, unknown>,
      questions: [] as ReturnType<typeof question>[],
      assignments: [] as Record<string, unknown>[],
      session: { status: "assigned", answers: {} as Record<string, string> },
    };
  }
  const assignment = (status: string) => ({ id: "s1", assessment_id: "a1", assessment_title: "Shop backend", assessment_status: "published",
    duration_minutes: 30, question_count: 2, status, assigned_at: "2026-10-02T09:00:00Z", started_at: null, expires_at: null, completed_at: null,
    seconds_remaining: status === "in_progress" ? 1800 : 0, candidate_name: null, candidate_email: null, evaluation_status: null, score: null, answered: null });
  const session = () => ({ assignment_id: "s1", assessment_title: "Shop backend", assessment_description: "About your shop", status: state.session.status,
    duration_minutes: 30, question_count: 2, seconds_remaining: state.session.status === "in_progress" ? 1800 : 0,
    questions: state.session.status === "in_progress" ? [1, 2].map((n) => ({ id: `q${n}`, position: n, text: `Explain part ${n} of your code.`, type: "flow", files: ["shop/auth.py"] })) : [],
    answers: state.session.answers });
  const detail = () => ({ ...state.assessment, repo, questions: state.questions, evidence: { c1: chunk } });

  function handle(method: string, url: string, body?: unknown): unknown {
    calls.push({ method, url, body });
    const route = `${method} ${url}`;
    if (route === "GET /repos") return [repo];
    if (route === "POST /assessments") {
      state.assessment = { id: "a1", repo_id: "r1", status: "draft", generation_status: "idle", generation_error: null, description: "",
        created_at: "2026-10-02T09:00:00Z", published_at: null, ...(body as object) };
      return state.assessment;
    }
    if (route === "GET /assessments/a1") return detail();
    if (route === "POST /assessments/a1/generate-questions") {
      state.questions = [1, 2, 3].map(question);
      state.assessment = { ...state.assessment, generation_status: "done" };
      return state.assessment;
    }
    if (route === "POST /assessments/a1/publish") return (state.assessment = { ...state.assessment, status: "published" });
    if (route === "POST /assessments/a1/assign") {
      state.assignments.push({ ...assignment("assigned"), candidate_name: "Asha", candidate_email: (body as { candidate_email: string }).candidate_email, answered: 0 });
      return state.assignments[0];
    }
    if (route === "POST /auth/login") return { access_token: "t", user: { id: "u1", name: "Asha", email: "a@demo.local", role: "candidate", github_username: null } };
    if (route === "GET /assignments") return state.assignments;
    if (route === "GET /assignments/s1/session") return session();
    if (route === "POST /assignments/s1/start") { state.session.status = "in_progress"; return session(); }
    if (url.startsWith("/assignments/s1/answers/")) {
      state.session.answers = { ...state.session.answers, [url.split("/").pop()!]: (body as { text: string }).text.trim() };
      return session();
    }
    if (route === "POST /assignments/s1/finish") { state.session.status = "completed"; return session(); }
    throw new Error(`The fake backend has no route for ${route}`);
  }
  const reply = (method: string) => async (url: string, body?: unknown) => ({ data: handle(method, url, method === "GET" ? undefined : body) });
  return { calls, assignment, reset: () => { calls.length = 0; state = initial(); }, seed: (rows: Record<string, unknown>[]) => { state.assignments = rows; },
    api: { get: reply("GET"), post: reply("POST"), put: reply("PUT"), patch: reply("PATCH"), delete: reply("DELETE") } };
});

vi.mock("./api/client", async (original) => ({ ...(await original<typeof import("./api/client")>()), api: server.api }));

import { App } from "./App";
import { AuthProvider } from "./lib/auth";
import { clock } from "./pages/candidate/Interview";
import { repoState } from "./pages/evaluator/Repositories";

function open(role: "evaluator" | "candidate", path: string) {
  localStorage.setItem("skilltrace.session", JSON.stringify({ access_token: "t", user: { id: "u1", name: "Asha", email: "a@demo.local", role, github_username: null } }));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider><App /></AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

beforeEach(() => {
  MotionGlobalConfig.skipAnimations = true;
  server.reset();
  localStorage.clear();
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }));
});
afterEach(cleanup);

const routes = () => server.calls.filter((c) => c.method !== "GET").map((c) => `${c.method} ${c.url}`);

test("evaluator: repository -> create assessment -> generate and review questions -> publish -> assign", async () => {
  const user = open("evaluator", "/assessments/new?repo=r1");
  await user.type(await screen.findByLabelText("Title"), "Shop backend");
  expect(screen.getByLabelText("Repository")).toHaveProperty("value", "r1");
  await user.click(screen.getByRole("button", { name: "Create assessment" }));

  // Draft: nothing to publish until questions exist.
  expect(await screen.findByText(/No questions yet/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Publish assessment" })).toHaveProperty("disabled", true);
  await user.click(screen.getByRole("button", { name: "Generate 8 questions" }));

  // Review: question, rubric, and the code it is grounded in.
  const first = (await screen.findByText("Question 1")).closest("li")!;
  expect(within(first).getByText("Explain how hash_password works (1).")).toBeTruthy();
  expect(within(first).getByText("Mentions the salt (1)")).toBeTruthy();
  expect(within(first).getByText(/shop\/auth\.py · lines 5–7/)).toBeTruthy();
  await user.click(within(first).getByRole("button", { name: "Show evidence (1)" }));
  expect(within(first).getByText("def hash_password(plain):")).toBeTruthy();
  expect(within(first).getByText("Asked about")).toBeTruthy();

  await user.click(screen.getByRole("button", { name: "Publish assessment" }));
  await user.type(await screen.findByLabelText("Candidate's email"), "asha@demo.local");
  expect(screen.queryByRole("button", { name: "Edit" })).toBeNull(); // published questions are locked
  await user.click(screen.getByRole("button", { name: "Assign candidate" }));
  expect(await screen.findByText("asha@demo.local")).toBeTruthy();

  expect(routes()).toEqual(["POST /assessments", "POST /assessments/a1/generate-questions", "POST /assessments/a1/publish", "POST /assessments/a1/assign"]);
  expect(server.calls.find((c) => c.url === "/assessments" && c.method === "POST")?.body).toMatchObject({ title: "Shop backend", repo_id: "r1", duration_minutes: 30, question_count: 8 });
});

test("candidate: assigned interview -> start -> answer -> next -> finish", async () => {
  server.seed([server.assignment("assigned")]);
  const user = open("candidate", "/interviews");
  await user.click(await screen.findByRole("link", { name: "Open interview" }));

  // Lobby: no questions before the clock starts.
  expect(await screen.findByRole("button", { name: "Start interview" })).toBeTruthy();
  expect(screen.queryByText(/Explain part/)).toBeNull();
  await user.click(screen.getByRole("button", { name: "Start interview" }));

  expect(await screen.findByText("Question 1 of 2")).toBeTruthy();
  expect(screen.getByRole("timer").textContent).toMatch(/Time remaining (30:00|29:5\d)/);
  await user.type(screen.getByLabelText("Your answer"), "It salts the password first.");
  await user.click(screen.getByRole("button", { name: "Next" }));

  expect(await screen.findByText("Question 2 of 2")).toBeTruthy();
  expect(screen.getByLabelText("Your answer")).toHaveProperty("value", ""); // each question has its own answer
  await user.type(screen.getByLabelText("Your answer"), "Then it hashes with bcrypt.");
  await user.click(screen.getByRole("button", { name: "Previous" }));
  expect(await screen.findByDisplayValue("It salts the password first.")).toBeTruthy(); // going back keeps the answer
  await user.click(screen.getByRole("button", { name: "Question 2, answered" }));
  await screen.findByText("Question 2 of 2");

  await user.click(screen.getByRole("button", { name: "Finish interview" }));
  expect(within(screen.getByRole("alertdialog")).getByText(/You answered 2 of 2 questions/)).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "Submit interview" }));
  expect(await screen.findByRole("heading", { name: "Interview submitted." })).toBeTruthy();
  expect(screen.queryByLabelText("Your answer")).toBeNull();

  const saves = server.calls.filter((c) => c.method === "PUT");
  expect(saves.map((c) => [c.url, c.body])).toEqual(expect.arrayContaining([
    ["/assignments/s1/answers/q1", { text: "It salts the password first." }],
    ["/assignments/s1/answers/q2", { text: "Then it hashes with bcrypt." }],
  ]));
  expect(routes().at(-1)).toBe("POST /assignments/s1/finish");
  expect(routes().indexOf("POST /assignments/s1/start")).toBe(0);
});

test("emailed link: signed out -> sign in -> lands on that interview, clock not started", async () => {
  server.seed([server.assignment("assigned")]);
  const user = userEvent.setup();
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={["/interviews/s1"]}>
        <AuthProvider><App /></AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await user.type(await screen.findByLabelText(/email/i), "a@demo.local");
  await user.type(screen.getByLabelText(/password/i), "Demo@123");
  await user.click(screen.getByRole("button", { name: /sign in/i }));
  expect(await screen.findByRole("button", { name: "Start interview" })).toBeTruthy(); // not the dashboard
  expect(screen.getByText(/2 questions about your own project, 30 minutes/)).toBeTruthy();
  expect(routes()).toEqual(["POST /auth/login"]); // opening the link did not start anything
});

test("role routing: a candidate cannot open evaluator screens", async () => {
  open("candidate", "/assessments/new");
  expect(await screen.findByText(/Welcome, Asha/)).toBeTruthy(); // sent to their own dashboard
  expect(screen.queryByLabelText("Title")).toBeNull();
  expect(screen.queryByRole("link", { name: "Repositories" })).toBeNull();
});

test("timer text and repository states", () => {
  expect([clock(1471), clock(59.9), clock(0), clock(-5)]).toEqual(["24:31", "0:59", "0:00", "0:00"]);
  const label = (status: string, index_status = "current") => repoState({ status, index_status } as Parameters<typeof repoState>[0]).label;
  expect([label("pending"), label("processing"), label("completed"), label("partially_completed"), label("failed"), label("completed", "stale")])
    .toEqual(["Pending", "Ingesting", "Ready", "Ready", "Failed", "Stale"]);
});
