import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { toast } from "sonner";
import { api } from "../../api/client";
import type { Evidence, Repo } from "../../api/types";
import { CodeBlock } from "../../components/CodeBlock";
import {
  Button, Chip, Empty, ErrorNote, input, LinkButton, Loading, PageTitle, ProgressLine, repoName, shortSha, td, th,
  type Tone, when,
} from "../../components/ui";

const busy = (repo: Repo) => repo.status === "pending" || repo.status === "processing";

/** Pending, Ingesting, Ready, Failed or Stale - the five states an evaluator needs to tell apart. */
export function repoState(repo: Pick<Repo, "status" | "index_status">): { label: string; tone: Tone } {
  if (repo.status === "pending") return { label: "Pending", tone: "neutral" };
  if (repo.status === "processing") return { label: "Ingesting", tone: "review" };
  if (repo.status === "failed") return { label: "Failed", tone: "redpen" };
  if (repo.index_status === "stale") return { label: "Stale", tone: "review" };
  return { label: "Ready", tone: "verified" };
}

export function useRepos() {
  return useQuery({
    queryKey: ["repos"],
    queryFn: async () => (await api.get<Repo[]>("/repos")).data,
    refetchInterval: (query) => (query.state.data?.some(busy) ? 2000 : false),
  });
}

function useReindex() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (id: string) => (await api.post<Repo>(`/repos/${id}/reindex`)).data,
    onSuccess: () => {
      toast.success("Index rebuild started");
      void client.invalidateQueries({ queryKey: ["repos"] });
      void client.invalidateQueries({ queryKey: ["repo"] });
    },
  });
}

export function Repositories() {
  const client = useQueryClient();
  const repos = useRepos();
  const reindex = useReindex();
  const add = useMutation({
    mutationFn: async (url: string) => (await api.post<Repo>("/repos", { url })).data,
    onSuccess: () => {
      toast.success("Repository added");
      void client.invalidateQueries({ queryKey: ["repos"] });
    },
  });

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    add.mutate(String(new FormData(form).get("url")).trim(), { onSuccess: () => form.reset() });
  }

  return (
    <>
      <PageTitle title="Repositories" hint="Step 1. Add the candidate's code here. SkillTrace reads it so questions and scoring are based on the real project." />
      <form onSubmit={onSubmit} className="mt-6 flex flex-wrap items-end gap-3">
        <label className="min-w-64 flex-1">
          Public GitHub link
          <input name="url" required placeholder="https://github.com/owner/project" className={input} />
        </label>
        <Button type="submit" disabled={add.isPending}>
          {add.isPending ? "Adding repository…" : "Add repository"}
        </Button>
      </form>
      <ErrorNote error={add.error ?? reindex.error} />

      {repos.isPending && <Loading>Loading repositories…</Loading>}
      <ErrorNote error={repos.error} />
      {repos.data?.length === 0 && <Empty>No repositories yet. Add a public GitHub link to ingest one.</Empty>}
      {!!repos.data?.length && (
        <div className="mt-6 overflow-x-auto">
          <table className="w-full min-w-[640px] text-left">
            <thead>
              <tr className="border-b border-rule">
                <th className={th}>Repository</th>
                <th className={th}>Commit</th>
                <th className={th}>State</th>
                <th className={th}>Indexed</th>
                <th className={th} />
              </tr>
            </thead>
            <tbody>
              {repos.data.map((repo) => {
                const state = repoState(repo);
                return (
                  <tr key={repo.id} className="border-b border-rule">
                    <td className={td}>
                      <Link to={`/repositories/${repo.id}`} className="font-bold underline-offset-4 hover:underline">
                        {repoName(repo.url)}
                      </Link>
                      <div className="text-sm text-pencil">Added {when(repo.created_at)}</div>
                    </td>
                    <td className={`${td} font-mono text-sm`}>{shortSha(repo.commit_sha)}</td>
                    <td className={td}>
                      <Chip tone={state.tone}>{state.label}</Chip>
                      {busy(repo) && (
                        <div className="mt-2 w-40">
                          <ProgressLine value={repo.progress / 100} />
                          <span className="text-sm text-pencil">{repo.stage ?? "Queued"} · {repo.progress}%</span>
                        </div>
                      )}
                      {repo.status === "failed" && <div className="mt-1 max-w-xs text-sm text-redpen">{repo.error_message}</div>}
                    </td>
                    <td className={td}>
                      {repo.stats ? `${repo.stats.files_indexed} files · ${repo.stats.chunks} chunks` : "–"}
                    </td>
                    <td className={`${td} text-right`}>
                      {state.label === "Stale" && (
                        <Button quiet disabled={reindex.isPending} onClick={() => reindex.mutate(repo.id)}>
                          Rebuild index
                        </Button>
                      )}
                      {state.label === "Ready" && <LinkButton quiet to={`/assessments/new?repo=${repo.id}`}>Create assessment</LinkButton>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

export function RepositoryDetail() {
  const { id } = useParams();
  const reindex = useReindex();
  const [query, setQuery] = useState("");
  const repo = useQuery({
    queryKey: ["repo", id],
    queryFn: async () => (await api.get<Repo>(`/repos/${id}`)).data,
    refetchInterval: (q) => (q.state.data && busy(q.state.data) ? 2000 : false),
  });
  const search = useQuery({
    queryKey: ["repo-search", id, query],
    queryFn: async () => (await api.get<Evidence[]>(`/repos/${id}/search`, { params: { q: query, k: 5 } })).data,
    enabled: query.length >= 2,
  });

  if (repo.isPending) return <Loading>Loading repository…</Loading>;
  if (repo.error) return <ErrorNote error={repo.error} />;
  const state = repoState(repo.data);
  const stats = repo.data.stats;
  const skipped = stats ? Object.entries(stats.skipped).map(([reason, n]) => `${n} ${reason.replace("_", " ")}`) : [];

  return (
    <>
      <PageTitle title={repoName(repo.data.url)}>
        {state.label === "Stale" && (
          <Button quiet disabled={reindex.isPending} onClick={() => reindex.mutate(repo.data.id)}>
            Rebuild index
          </Button>
        )}
        {state.label === "Ready" && <LinkButton to={`/assessments/new?repo=${repo.data.id}`}>Create assessment</LinkButton>}
      </PageTitle>
      <ErrorNote error={reindex.error} />
      <dl className="mt-6 grid gap-x-8 gap-y-3 border-t border-rule pt-6 sm:grid-cols-2">
        <div><dt className="text-pencil">State</dt><dd><Chip tone={state.tone}>{state.label}</Chip></dd></div>
        <div><dt className="text-pencil">Commit</dt><dd className="font-mono text-sm">{repo.data.commit_sha ?? "–"} {repo.data.branch && `(${repo.data.branch})`}</dd></div>
        <div><dt className="text-pencil">Indexed</dt><dd>{stats ? `${stats.files_indexed} files, ${stats.chunks} chunks, ${repo.data.loc.toLocaleString()} lines` : "–"}</dd></div>
        <div><dt className="text-pencil">Left out</dt><dd>{skipped.length ? skipped.join(", ") : "Nothing"}{stats && stats.failed_file_count > 0 && `; ${stats.failed_file_count} files could not be read`}</dd></div>
        <div><dt className="text-pencil">Search model</dt><dd>{repo.data.embedding_model ?? "–"}</dd></div>
        <div><dt className="text-pencil">Ingested</dt><dd>{when(repo.data.ingested_at)}</dd></div>
      </dl>
      {busy(repo.data) && (
        <div className="mt-6">
          <ProgressLine value={repo.data.progress / 100} />
          <p className="mt-2 text-pencil">{repo.data.stage ?? "Queued"} · {repo.data.progress}%</p>
        </div>
      )}
      {repo.data.status === "failed" && <ErrorNote error={repo.data.error_message} />}
      {state.label === "Stale" && (
        <p className="mt-4 text-review">This repository's search index was built with an older model. Rebuild it to search or assess it.</p>
      )}

      {state.label === "Ready" && (
        <section className="mt-8 border-t border-rule pt-6">
          <h2 className="text-lg font-bold">Repository evidence</h2>
          <form
            className="mt-3 flex flex-wrap gap-3"
            onSubmit={(event) => {
              event.preventDefault();
              setQuery(String(new FormData(event.currentTarget).get("q")).trim());
            }}
          >
            <input name="q" aria-label="Search the code" placeholder="Search the code, e.g. where is the password hashed" className={`${input} mt-0 min-w-64 flex-1`} />
            <Button type="submit" quiet>Search code</Button>
          </form>
          {search.isFetching && <Loading>Searching the code…</Loading>}
          <ErrorNote error={search.error} />
          {search.data?.length === 0 && <Empty>No code matched that search. Try a function or file name.</Empty>}
          <div className="mt-4 grid gap-4">
            {search.data?.map((hit) => (
              <CodeBlock key={hit.chunk_id} evidence={hit} label={`${hit.symbol_name ?? hit.chunk_type} · found by ${hit.found_by.join(" + ")}`} />
            ))}
          </div>
        </section>
      )}
    </>
  );
}
