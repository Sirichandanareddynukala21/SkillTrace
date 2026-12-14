import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, type ReactNode, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { api, downloadFile, errorMessage, uploadFile } from "../../api/client";
import type { CheckedClaim, Citation, ClaimStatus, Comparison, ComparisonSummary, Evidence, RepositoryCheck, ResumeDetail, ResumeRow } from "../../api/types";
import { CodeBlock } from "../../components/CodeBlock";
import { Button, Chip, Empty, ErrorNote, input, LinkButton, Loading, PageTitle, td, th, type Tone, when } from "../../components/ui";
import { FILE_TYPES, fileSize } from "../candidate/MyResume";

const short = (url: string) => url.replace("https://github.com/", "");
const percent = (score: number | null) => (score === null ? "–" : `${Math.round(score)}%`);
const running = (c: ComparisonSummary | null | undefined) => c?.status === "running";

function useResumes() {
  return useQuery({
    queryKey: ["resumes"],
    queryFn: async () => (await api.get<ResumeRow[]>("/resumes")).data,
    // New uploads appear on their own; a running comparison is followed more closely.
    refetchInterval: (query) => (query.state.data?.some((r) => running(r.latest)) ? 3000 : 15000),
  });
}

function LastComparison({ latest }: { latest: ComparisonSummary | null }) {
  if (!latest) return <span className="text-pencil">Not compared yet</span>;
  if (latest.status === "running") return <Chip tone="review">Comparing…</Chip>;
  if (latest.status === "failed") return <Chip tone="redpen">Comparison failed</Chip>;
  return (
    <>
      <span className="font-bold">JD match {percent(latest.jd_score)}</span>
      {latest.with_github && <span> · GitHub {percent(latest.github_score)}</span>}
      <div className="text-sm text-pencil">{latest.jd_title || "Job description"} · {when(latest.created_at)}</div>
    </>
  );
}

function ResumeTable({ rows }: { rows: ResumeRow[] }) {
  return (
    <div className="mt-4 overflow-x-auto">
      <table className="w-full min-w-[820px] text-left">
        <thead>
          <tr className="border-b border-rule">
            <th className={th}>Candidate</th>
            <th className={th}>Resume</th>
            <th className={th}>GitHub projects in it</th>
            <th className={th}>Last comparison</th>
            <th className={th}>Compare</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id} className="border-b border-rule">
              <td className={td}>
                {r.candidate_name}<div className="text-sm text-pencil">{r.candidate_email}</div>
                {r.filename.startsWith("sample-") && <Chip tone="info">Sample data</Chip>}
              </td>
              <td className={td}>
                <Link to={`/resumes/${r.id}`} className="font-bold underline-offset-4 hover:underline">{r.filename}</Link>
                <div className="text-sm text-pencil">Uploaded {when(r.uploaded_at)}</div>
              </td>
              <td className={td}>{r.github_links.length ? <span className="font-mono text-sm">{r.github_links.map(short).join(", ")}</span> : <span className="text-pencil">None found</span>}</td>
              <td className={td}><LastComparison latest={r.latest} /></td>
              <td className={td}>
                <div className="flex flex-wrap gap-2">
                  <LinkButton quiet to={`/resumes/${r.id}`}>With JD</LinkButton>
                  <LinkButton quiet to={`/resumes/${r.id}?github=1`}>With JD + GitHub</LinkButton>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The "Resumes uploaded" block: on the evaluator dashboard and, as a page, under Resumes. */
export function ResumesUploaded() {
  const list = useResumes();
  return (
    <section className="mt-8 border-t border-rule pt-6">
      <h2 className="text-lg font-bold">Resumes uploaded</h2>
      <p className="text-sm text-pencil">Candidates upload their own resume. Compare each one with a job description, or with the job description and the candidate's GitHub projects.</p>
      {list.isPending && <Loading>Loading resumes…</Loading>}
      <ErrorNote error={list.error} />
      {list.data?.length === 0 && <Empty>No resumes yet. They appear here on their own when a candidate uploads one.</Empty>}
      {!!list.data?.length && <ResumeTable rows={list.data} />}
    </section>
  );
}

export function Resumes() {
  return (
    <>
      <PageTitle title="Resumes" />
      <ResumesUploaded />
    </>
  );
}

// --- one resume: compare it, read the result ---

const REQUIREMENT: Record<string, { label: string; tone: Tone }> = {
  matched: { label: "Matched", tone: "verified" },
  partial: { label: "Partly", tone: "review" },
  missing: { label: "Missing", tone: "redpen" },
};
const CLAIM: Record<ClaimStatus, { label: string; tone: Tone }> = {
  supported: { label: "Shown in the code", tone: "verified" },
  contradicted: { label: "Code shows otherwise", tone: "redpen" },
  unverified: { label: "Not found in the code", tone: "review" },
};

const yesNo = (value: boolean) => (value ? <span className="font-bold text-verified">Yes</span> : <span className="text-pencil">–</span>);

/** File-and-line references. Selecting one shows that code underneath, with the lines marked. */
function Citations({ citations, evidence }: { citations: Citation[]; evidence: Evidence[] }) {
  const [open, setOpen] = useState<Citation | null>(null);
  const chunk = open && evidence.find((e) => e.file_path === open.file_path && e.start_line <= open.start_line && open.end_line <= e.end_line);
  if (citations.length === 0) return null;
  return (
    <div className="mt-1">
      <div className="flex flex-wrap gap-x-3 gap-y-1">
        {citations.map((c) => (
          <button
            key={`${c.file_path}:${c.start_line}-${c.end_line}`} type="button" aria-pressed={open === c}
            onClick={() => setOpen(open === c ? null : c)} className="font-mono text-sm text-pencil underline underline-offset-4 hover:text-graphite"
          >
            {c.file_path}:{c.start_line}–{c.end_line}
          </button>
        ))}
      </div>
      {chunk && <div className="mt-2"><CodeBlock evidence={chunk} highlight={open} /></div>}
    </div>
  );
}

function Block({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return (
    <section className="mt-8">
      <h3 className="text-lg font-bold">{title}</h3>
      {hint && <p className="text-sm text-pencil">{hint}</p>}
      <div className="mt-2">{children}</div>
    </section>
  );
}

function techStatus(inJd: boolean, inResume: boolean, inCode: boolean, withGithub: boolean): { label: string; tone: Tone } {
  if (inJd && !inResume) return { label: "Required, not on the resume", tone: "redpen" };
  if (inResume && inCode) return { label: "On the resume and in the code", tone: "verified" };
  if (inResume && withGithub) return { label: "On the resume, not found in the code", tone: "review" };
  return inJd ? { label: "Required and on the resume", tone: "verified" } : { label: "Extra skill", tone: "neutral" };
}

function RepositorySection({ repo }: { repo: RepositoryCheck }) {
  const languages = Object.entries(repo.languages ?? {}).sort((a, b) => b[1] - a[1]);
  return (
    <Block title={repo.name} hint={repo.commit_sha ? `Read at commit ${repo.commit_sha.slice(0, 10)}` : undefined}>
      {repo.error ? <p className="text-redpen">This repository could not be read: {repo.error}</p> : (
        <>
          <p>{repo.summary}</p>
          {languages.length > 0 && <p className="mt-2 text-sm text-pencil">Languages by lines of code: {languages.map(([name, loc]) => `${name} ${loc.toLocaleString()}`).join(" · ")}</p>}
          <h4 className="mt-4 font-bold">How it is built</h4>
          {repo.implementation?.length ? (
            <ul>
              {repo.implementation.map((item) => (
                <li key={item.detail} className="border-t border-rule py-2">
                  <span className="flex flex-wrap items-baseline gap-2"><Chip>{item.topic}</Chip><span>{item.detail}</span></span>
                  <Citations citations={item.citations} evidence={repo.evidence ?? []} />
                </li>
              ))}
            </ul>
          ) : <p className="text-pencil">Nothing could be stated with a code reference.</p>}
          <h4 className="mt-4 font-bold">Resume claims against this repository</h4>
          {repo.claims?.length ? <ClaimList claims={repo.claims} evidence={repo.evidence ?? []} /> : <p className="text-pencil">No checkable claims.</p>}
        </>
      )}
    </Block>
  );
}

function ClaimList({ claims, evidence }: { claims: CheckedClaim[]; evidence: Evidence[] }) {
  return (
    <ul>
      {claims.map((c) => (
        <li key={c.claim} className="border-t border-rule py-2">
          <span className="flex flex-wrap items-baseline gap-2"><Chip tone={CLAIM[c.status].tone}>{CLAIM[c.status].label}</Chip><span>{c.claim}</span></span>
          {c.note && <span className="block text-sm text-pencil">{c.note}</span>}
          <Citations citations={c.citations} evidence={evidence} />
        </li>
      ))}
    </ul>
  );
}

function Score({ label, value, hint }: { label: string; value: number | null; hint: string }) {
  return (
    <div className="rounded-xl bg-paper px-4 py-3">
      <div className="text-pencil">{label}</div>
      <div className="text-3xl font-bold tabular-nums">{percent(value)}</div>
      <div className="text-sm text-pencil">{hint}</div>
    </div>
  );
}

function ComparisonView({ comparison }: { comparison: Comparison }) {
  if (comparison.status === "running") return <Loading>{comparison.stage ?? "Comparing"}… This can take a few minutes when GitHub projects have to be read.</Loading>;
  if (comparison.status === "failed" || !comparison.result) return <ErrorNote error={`The comparison failed: ${comparison.error ?? "no result"}`} />;
  const { jd, repositories, claims } = comparison.result;
  const count = (status: string) => jd.requirements.filter((r) => r.status === status).length;
  const inCode = (name: string) => repositories.flatMap((r) => (r.tech ?? []).filter((t) => t.name === name).map((t) => ({ repo: r, citations: t.citations })));
  const evidence = repositories.flatMap((r) => r.evidence ?? []);
  return (
    <>
      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <Score label="Job description match" value={comparison.jd_score} hint={`${count("matched")} matched · ${count("partial")} partly · ${count("missing")} missing, of ${jd.requirements.length} requirements`} />
        {comparison.with_github && (
          <Score label="Resume backed by GitHub code" value={comparison.github_score} hint={`${claims.filter((c) => c.status === "supported").length} of ${claims.length} resume claims shown in the code`} />
        )}
      </div>
      <p className="mt-4">{jd.summary}</p>

      <Block title="Tech stack" hint="Every technology named in the job description or the resume, and whether the candidate's code shows it.">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-left">
            <thead>
              <tr className="border-b border-rule">
                <th className={th}>Technology</th>
                <th className={th}>Job description</th>
                <th className={th}>Resume</th>
                {comparison.with_github && <th className={th}>GitHub code</th>}
                <th className={th}>Result</th>
              </tr>
            </thead>
            <tbody>
              {jd.tech_stack.map((tech) => {
                const found = inCode(tech.name);
                const status = techStatus(tech.in_jd, tech.in_resume, found.length > 0, comparison.with_github);
                return (
                  <tr key={tech.name} className="border-b border-rule">
                    <td className={`${td} font-bold`}>{tech.name}</td>
                    <td className={td}>{yesNo(tech.in_jd)}</td>
                    <td className={td}>{yesNo(tech.in_resume)}{tech.resume_quote && <div className="text-sm text-pencil">“{tech.resume_quote}”</div>}</td>
                    {comparison.with_github && (
                      <td className={td}>
                        {yesNo(found.length > 0)}
                        {found.map(({ repo, citations }) => <Citations key={repo.name} citations={citations} evidence={repo.evidence ?? []} />)}
                      </td>
                    )}
                    <td className={td}><Chip tone={status.tone}>{status.label}</Chip></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Block>

      <Block title="Job description requirements" hint="Each requirement, with the words of the resume it was matched on.">
        <ul>
          {jd.requirements.map((r) => (
            <li key={r.requirement} className="border-t border-rule py-2">
              <span className="flex flex-wrap items-baseline gap-2"><Chip tone={REQUIREMENT[r.status].tone}>{REQUIREMENT[r.status].label}</Chip><span>{r.requirement}</span></span>
              {r.resume_quote && <span className="block text-pencil">Resume says: “{r.resume_quote}”</span>}
              {r.explanation && <span className="block text-sm text-pencil">{r.explanation}</span>}
            </li>
          ))}
        </ul>
      </Block>

      {comparison.with_github && (
        <>
          <Block title="Resume claims checked against the code" hint="What the resume says the candidate built, and whether their GitHub code shows it. Select a file reference to see the lines.">
            {claims.length ? <ClaimList claims={claims} evidence={evidence} /> : <p className="text-pencil">The resume makes no claims that code could show, or no repository could be read.</p>}
          </Block>
          {repositories.map((repo) => <RepositorySection key={repo.url} repo={repo} />)}
        </>
      )}
      {comparison.provenance && <p className="mt-8 text-sm text-pencil">Compared by {comparison.provenance.provider} / {comparison.provenance.model}. Scores are calculated from the verdicts above, not given by the model.</p>}
    </>
  );
}

export function ResumeCompare() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const client = useQueryClient();
  const [jdText, setJdText] = useState("");
  const [withGithub, setWithGithub] = useState(params.get("github") === "1");
  const [links, setLinks] = useState<string[] | null>(null);  // null = as found in the resume
  const [link, setLink] = useState("");
  const [selected, setSelected] = useState<string | null>(null);

  const resume = useQuery({ queryKey: ["resume", id], queryFn: async () => (await api.get<ResumeDetail>(`/resumes/${id}`)).data });
  const shownId = selected ?? resume.data?.history[0]?.id ?? null;
  const comparison = useQuery({
    queryKey: ["comparison", shownId],
    queryFn: async () => (await api.get<Comparison>(`/comparisons/${shownId}`)).data,
    enabled: shownId !== null,
    refetchInterval: (query) => (running(query.state.data) ? 2500 : false),
  });
  const readFile = useMutation({
    mutationFn: async (file: File) => uploadFile<{ text: string }>("/documents/text", file),
    onSuccess: ({ text }) => { setJdText(text); toast.success("Job description read from the file"); },
  });
  const compare = useMutation({
    mutationFn: async (body: Record<string, unknown>) => (await api.post<Comparison>(`/resumes/${id}/comparisons`, body)).data,
    onSuccess: (started) => {
      client.setQueryData(["comparison", started.id], started);
      setSelected(started.id);
      void client.invalidateQueries({ queryKey: ["resume", id] });
      void client.invalidateQueries({ queryKey: ["resumes"] });
      toast.success("Comparison started");
    },
  });

  if (resume.isPending) return <Loading>Loading resume…</Loading>;
  if (resume.error) return <ErrorNote error={resume.error} />;
  const data = resume.data;
  const urls = links ?? data.github_links.slice(0, 3);

  function addLink() {
    const url = link.trim();
    if (url && !urls.includes(url)) setLinks([...urls, url]);
    setLink("");
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    compare.mutate({ jd_title: new FormData(event.currentTarget).get("jd_title"), jd_text: jdText, with_github: withGithub, repo_urls: withGithub ? urls : [] });
  }

  return (
    <>
      <PageTitle title={data.candidate_name} hint={data.candidate_email}>
        <Button quiet onClick={() => void downloadFile(`/resumes/${id}/file`, data.filename).catch((e) => toast.error(errorMessage(e)))}>Download {data.filename}</Button>
      </PageTitle>
      <p className="mt-2 text-sm text-pencil">{fileSize(data.size_bytes)} · uploaded {when(data.uploaded_at)} · version {data.version}</p>

      <form onSubmit={onSubmit} className="mt-6 grid gap-4 rounded-xl border border-rule p-4">
        <h2 className="text-lg font-bold">Compare this resume</h2>
        <label>Job title (optional)<input name="jd_title" maxLength={160} placeholder="AI Engineer" className={input} /></label>
        <label>
          Job description
          <textarea value={jdText} onChange={(event) => setJdText(event.target.value)} rows={7} required minLength={30} placeholder="Paste the job description here" className={input} />
        </label>
        <label className="max-w-md">
          Or upload the job description (PDF or Word .docx)
          <input
            type="file" accept={FILE_TYPES} disabled={readFile.isPending} className={input}
            onChange={(event) => { const file = event.target.files?.[0]; if (file) readFile.mutate(file); event.target.value = ""; }}
          />
        </label>
        <ErrorNote error={readFile.error} />
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={withGithub} onChange={(event) => setWithGithub(event.target.checked)} />
          Also compare with the candidate's GitHub projects
        </label>
        {withGithub && (
          <div>
            <p className="text-sm text-pencil">{data.github_links.length ? "These links were found in the resume. Remove or add any (up to 3)." : "No GitHub links were found in the resume. Add the candidate's project links (up to 3)."}</p>
            <ul className="mt-1 grid gap-1">
              {urls.map((url) => (
                <li key={url} className="flex items-center justify-between gap-3 font-mono text-sm">
                  {short(url)}
                  <Button quiet className="px-3 py-0.5 text-sm" aria-label={`Remove ${short(url)}`} onClick={() => setLinks(urls.filter((u) => u !== url))}>Remove</Button>
                </li>
              ))}
            </ul>
            <div className="mt-2 flex flex-wrap gap-3">
              <input
                aria-label="GitHub project link" value={link} onChange={(event) => setLink(event.target.value)} placeholder="https://github.com/owner/project" className={`${input} mt-0 min-w-64 flex-1`}
                onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); addLink(); } }}
              />
              <Button quiet onClick={addLink}>Add project</Button>
            </div>
          </div>
        )}
        <ErrorNote error={compare.error} />
        <div>
          <Button type="submit" disabled={compare.isPending || running(comparison.data)}>
            {withGithub ? "Compare with JD and GitHub projects" : "Compare with JD"}
          </Button>
        </div>
      </form>

      {data.history.length > 0 && (
        <nav aria-label="Comparisons" className="mt-8 flex flex-wrap items-center gap-2">
          <span className="text-pencil">Comparisons:</span>
          {data.history.map((h) => (
            <button
              key={h.id} type="button" aria-current={h.id === shownId} onClick={() => setSelected(h.id)}
              className={`rounded-full border px-3 py-1 text-sm ${h.id === shownId ? "border-graphite bg-graphite text-sheet" : "border-rule hover:bg-paper"}`}
            >
              {h.jd_title || "Job description"}{h.with_github ? " + GitHub" : ""} · {when(h.created_at)}
            </button>
          ))}
        </nav>
      )}
      {shownId && comparison.isPending && <Loading>Loading the comparison…</Loading>}
      <ErrorNote error={comparison.error} />
      {comparison.data && <ComparisonView comparison={comparison.data} />}
    </>
  );
}
