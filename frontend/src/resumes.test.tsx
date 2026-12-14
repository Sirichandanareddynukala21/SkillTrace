// @vitest-environment jsdom
// Resume upload (candidate) and comparison (evaluator), through the real screens against an in-memory API.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MotionGlobalConfig } from "motion/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

const server = vi.hoisted(() => {
  type Row = Record<string, unknown>;
  const calls: { method: string; url: string; body?: unknown }[] = [];
  const refuse = (status: number, detail: string) => Object.assign(new Error(detail), { isAxiosError: true, response: { status, data: { detail } } });
  let mine: Row[] = [];
  let comparison: Row | null = null;
  const resume = (filename: string, version = 1) => ({ id: `r${version}`, version, filename, content_type: "application/pdf", size_bytes: 20480,
    github_links: ["https://github.com/asha/shop"], uploaded_at: "2026-10-02T10:00:00Z" });
  const row = () => ({ ...resume("asha-resume.pdf"), candidate_name: "Asha", candidate_email: "asha@demo.local",
    comparisons: comparison ? 1 : 0, latest: comparison, text: "Asha Rao. Python, FastAPI.", history: comparison ? [comparison] : [] });
  const cite = { file_path: "shop/auth.py", start_line: 6, end_line: 7 };
  const result = (withGithub: boolean) => ({
    jd: {
      summary: "Strong on Python, no Kubernetes.",
      tech_stack: [{ name: "Python", in_jd: true, in_resume: true, resume_quote: "Python, FastAPI" }, { name: "FastAPI", in_jd: true, in_resume: true, resume_quote: "" },
        { name: "Kubernetes", in_jd: true, in_resume: false, resume_quote: "" }],
      requirements: [{ requirement: "Python experience", status: "matched", resume_quote: "Python, FastAPI", explanation: "Listed as a skill." },
        { requirement: "Kubernetes in production", status: "missing", resume_quote: "", explanation: "Not mentioned." }],
      claims: [{ claim: "Built password hashing with bcrypt", resume_quote: "bcrypt" }],
    },
    claims: withGithub ? [{ claim: "Built password hashing with bcrypt", status: "supported", note: "Shown in auth.py.", citations: [cite], repository: "asha/shop" }] : [],
    repositories: withGithub ? [{ url: "https://github.com/asha/shop", name: "asha/shop", commit_sha: "abc1234567890", summary: "A small shop backend.", languages: { python: 1200 },
      tech: [{ name: "Python", citations: [cite] }], claims: [{ claim: "Built password hashing with bcrypt", status: "supported", note: "Shown in auth.py.", citations: [cite] }],
      implementation: [{ topic: "Key logic", detail: "hash_password salts and hashes with bcrypt.", citations: [cite] }],
      evidence: [{ chunk_id: "c1", repo_id: "x", commit_sha: "abc1234567890", file_path: "shop/auth.py", start_line: 5, end_line: 7, symbol_name: "hash_password",
        chunk_type: "function", language: "python", content: "def hash_password(plain):\n    salt = bcrypt.gensalt()\n    return bcrypt.hashpw(plain, salt)", rank: 0, found_by: [] }] },
      { url: "https://github.com/asha/gone", name: "asha/gone", error: "Couldn't reach this repository." }] : [],
  });

  function handle(method: string, url: string, body?: unknown): unknown {
    calls.push({ method, url, body });
    const route = `${method} ${url}`;
    if (route === "GET /resumes/mine") return mine;
    if (route === "GET /assignments") return [];
    if (route === "GET /repos" || route === "GET /assessments") return [];
    if (route === "GET /resumes") return [row()];
    if (route === "GET /resumes/r1") return row();
    if (route === "POST /resumes/r1/comparisons") {
      const input = body as { jd_title: string; with_github: boolean; repo_urls: string[] };
      if (input.with_github && input.repo_urls.length === 0) throw refuse(422, "Add at least one GitHub project link to compare with, or compare with the job description only.");
      comparison = { id: "c1", resume_id: "r1", jd_title: input.jd_title, with_github: input.with_github, repo_urls: input.repo_urls, status: "done", stage: null, error: null,
        jd_score: 50, github_score: input.with_github ? 100 : null, created_at: "2026-10-02T11:00:00Z", result: result(input.with_github), provenance: { provider: "gemini", model: "test" } };
      return comparison;
    }
    if (route === "GET /comparisons/c1") return comparison;
    throw new Error(`The fake backend has no route for ${route}`);
  }
  async function upload(url: string, file: File): Promise<unknown> {
    calls.push({ method: "UPLOAD", url, body: file.name });
    if (!/\.(pdf|docx)$/.test(file.name)) throw refuse(422, "Only PDF and Word (.docx) files can be uploaded.");
    if (url === "/documents/text") return { filename: file.name, text: "AI Engineer. Must know Python, FastAPI and Kubernetes in production." };
    mine = [resume(file.name, mine.length + 1), ...mine];
    return mine[0];
  }
  const reply = (method: string) => async (url: string, body?: unknown) => ({ data: handle(method, url, method === "GET" ? undefined : body) });
  return { calls, upload, reset: () => { calls.length = 0; mine = []; comparison = null; },
    api: { get: reply("GET"), post: reply("POST"), put: reply("PUT"), patch: reply("PATCH"), delete: reply("DELETE") } };
});

vi.mock("./api/client", async (original) => ({ ...(await original<typeof import("./api/client")>()), api: server.api, uploadFile: server.upload, downloadFile: vi.fn() }));

import { App } from "./App";
import { AuthProvider } from "./lib/auth";

function open(path: string, role: "evaluator" | "candidate") {
  localStorage.setItem("skilltrace.session", JSON.stringify({ access_token: "t", user: { id: "u1", name: role === "candidate" ? "Asha" : "Meera", email: "x@demo.local", role, github_username: null } }));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider><App /></AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return userEvent.setup({ applyAccept: false });  // so a test can pick a file the dialog would hide
}

beforeEach(() => {
  MotionGlobalConfig.skipAnimations = true;
  server.reset();
  localStorage.clear();
  vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }));
});
afterEach(cleanup);

const writes = () => server.calls.filter((c) => c.method !== "GET").map((c) => `${c.method} ${c.url}`);

test("candidate: uploads a resume from My resume; a wrong file type is refused", async () => {
  const user = open("/dashboard", "candidate");
  expect(await screen.findByLabelText(/^Upload resume/)).toBeTruthy(); // right on the dashboard
  await user.click(screen.getByRole("link", { name: "My resume" }));
  expect(await screen.findByText("No resume uploaded yet.")).toBeTruthy();

  const picker = screen.getByLabelText(/^Upload resume/);
  await user.upload(picker, new File(["x"], "resume.png", { type: "image/png" }));
  expect((await screen.findByRole("alert")).textContent).toBe("Only PDF and Word (.docx) files can be uploaded.");

  await user.upload(picker, new File(["%PDF-1.4"], "asha-resume.pdf", { type: "application/pdf" }));
  expect(await screen.findByText("asha-resume.pdf")).toBeTruthy();
  expect(screen.getByText("Uploaded")).toBeTruthy();
  expect(screen.getByText("asha/shop")).toBeTruthy(); // the GitHub link found in it
  await user.upload(screen.getByLabelText(/Upload a newer resume/), new File(["%PDF-1.4"], "asha-resume-v2.pdf", { type: "application/pdf" }));
  expect(await screen.findByText(/Earlier uploads: version 1 \(asha-resume\.pdf/)).toBeTruthy();
  expect(writes()).toEqual(["UPLOAD /resumes", "UPLOAD /resumes", "UPLOAD /resumes"]);
  expect(screen.queryByRole("link", { name: "Resumes" })).toBeNull(); // the evaluators' table is not for candidates
});

test("evaluator: uploaded resume on the dashboard -> compare with JD -> matches in detail", async () => {
  const user = open("/dashboard", "evaluator");
  expect(await screen.findByRole("heading", { name: "Resumes uploaded" })).toBeTruthy();
  const row = (await screen.findByRole("link", { name: "asha-resume.pdf" })).closest("tr")!;
  expect(within(row).getByText("asha@demo.local")).toBeTruthy();
  expect(within(row).getByText("Not compared yet")).toBeTruthy();
  await user.click(within(row).getByRole("link", { name: "With JD" }));

  // The job description comes from a file here; it could equally be pasted.
  await user.upload(await screen.findByLabelText(/Or upload the job description/), new File(["x"], "jd.docx"));
  expect(await screen.findByDisplayValue(/Must know Python, FastAPI and Kubernetes/)).toBeTruthy();
  await user.type(screen.getByLabelText("Job title (optional)"), "AI Engineer");
  await user.click(screen.getByRole("button", { name: "Compare with JD" }));

  expect(await screen.findByText("Job description match")).toBeTruthy();
  expect(screen.getByText("50%")).toBeTruthy();
  expect(screen.getByText("1 matched · 0 partly · 1 missing, of 2 requirements")).toBeTruthy();
  const stack = screen.getByRole("heading", { name: "Tech stack" }).closest("section")!;
  const kubernetes = within(stack).getByText("Kubernetes").closest("tr")!;
  expect(within(kubernetes).getByText("Required, not on the resume")).toBeTruthy();
  expect(within(within(stack).getByText("Python").closest("tr")!).getByText("Required and on the resume")).toBeTruthy();
  expect(within(stack).queryByText("GitHub code")).toBeNull(); // not asked for
  const requirement = screen.getByText("Python experience").closest("li")!;
  expect(within(requirement).getByText("Matched")).toBeTruthy();
  expect(within(requirement).getByText("Resume says: “Python, FastAPI”")).toBeTruthy();
  expect(within(screen.getByText("Kubernetes in production").closest("li")!).getByText("Missing")).toBeTruthy();
  expect(screen.queryByText("Resume backed by GitHub code")).toBeNull();
  expect(server.calls.find((c) => c.url === "/resumes/r1/comparisons")?.body).toEqual({
    jd_title: "AI Engineer", jd_text: "AI Engineer. Must know Python, FastAPI and Kubernetes in production.", with_github: false, repo_urls: [] });
});

test("evaluator: compare with JD + GitHub -> tech stack in code, claims with code lines, how it is built", async () => {
  const user = open("/resumes", "evaluator");
  await user.click(await screen.findByRole("link", { name: "With JD + GitHub" }));
  expect((await screen.findByLabelText(/Also compare with the candidate's GitHub projects/) as HTMLInputElement).checked).toBe(true);
  expect(screen.getByText("asha/shop")).toBeTruthy(); // read from the resume

  await user.type(screen.getByLabelText("Job description"), "AI Engineer. Must know Python, FastAPI and Kubernetes in production.");
  await user.click(screen.getByRole("button", { name: "Remove asha/shop" }));
  await user.click(screen.getByRole("button", { name: "Compare with JD and GitHub projects" }));
  expect((await screen.findByRole("alert")).textContent).toMatch(/Add at least one GitHub project link/);
  await user.type(screen.getByLabelText("GitHub project link"), "https://github.com/asha/shop{Enter}");
  await user.type(screen.getByLabelText("GitHub project link"), "https://github.com/asha/gone");
  await user.click(screen.getByRole("button", { name: "Add project" }));
  await user.click(screen.getByRole("button", { name: "Compare with JD and GitHub projects" }));

  expect(await screen.findByText("Resume backed by GitHub code")).toBeTruthy();
  expect(screen.getByText("1 of 1 resume claims shown in the code")).toBeTruthy();
  const stack = screen.getByRole("heading", { name: "Tech stack" }).closest("section")!;
  expect(within(within(stack).getByText("Python").closest("tr")!).getByText("On the resume and in the code")).toBeTruthy();
  expect(within(within(stack).getByText("FastAPI").closest("tr")!).getByText("On the resume, not found in the code")).toBeTruthy();

  const claims = screen.getByRole("heading", { name: "Resume claims checked against the code" }).closest("section")!;
  expect(within(claims).getByText("Shown in the code")).toBeTruthy();
  await user.click(within(claims).getByRole("button", { name: "shop/auth.py:6–7" }));
  expect(within(claims).getByText("salt = bcrypt.gensalt()")).toBeTruthy(); // the cited code, on demand

  const repo = screen.getByRole("heading", { name: "asha/shop" }).closest("section")!;
  expect(within(repo).getByText("hash_password salts and hashes with bcrypt.")).toBeTruthy();
  expect(within(repo).getByText(/python 1,200/)).toBeTruthy();
  expect(within(screen.getByRole("heading", { name: "asha/gone" }).closest("section")!).getByText(/could not be read: Couldn't reach this repository/)).toBeTruthy();
  expect(server.calls.filter((c) => c.url === "/resumes/r1/comparisons").at(-1)?.body).toMatchObject({
    with_github: true, repo_urls: ["https://github.com/asha/shop", "https://github.com/asha/gone"] });
});
