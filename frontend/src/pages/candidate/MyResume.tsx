import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, uploadFile } from "../../api/client";
import type { Resume } from "../../api/types";
import { Chip, ErrorNote, input, Loading, PageTitle, when } from "../../components/ui";

export const FILE_TYPES = ".pdf,.docx";
export const fileSize = (bytes: number) => (bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`);

/** What is on file and the upload control. The control stays available even if the list fails to load. */
export function ResumeUpload() {
  const client = useQueryClient();
  const mine = useQuery({ queryKey: ["my-resumes"], queryFn: async () => (await api.get<Resume[]>("/resumes/mine")).data });
  const upload = useMutation({
    mutationFn: async (file: File) => uploadFile<Resume>("/resumes", file),
    onSuccess: () => { toast.success("Resume uploaded. Your evaluators can see it now."); void client.invalidateQueries({ queryKey: ["my-resumes"] }); },
  });
  const [current, ...earlier] = mine.data ?? [];
  return (
    <div className="mt-6 rounded-xl border border-rule p-4">
      <h2 className="text-lg font-bold">Your resume</h2>
      {mine.isPending && <Loading>Loading your resume…</Loading>}
      <ErrorNote error={mine.error} />
      {current ? (
        <div className="mt-2">
          <div className="flex flex-wrap items-center gap-2"><Chip tone="verified">Uploaded</Chip><span className="font-bold">{current.filename}</span></div>
          <p className="mt-1 text-sm text-pencil">{fileSize(current.size_bytes)} · uploaded {when(current.uploaded_at)} · version {current.version}</p>
          <p className="mt-2">
            {current.github_links.length
              ? <>GitHub projects found in it: <span className="font-mono text-sm">{current.github_links.map((url) => url.replace("https://github.com/", "")).join(", ")}</span></>
              : "No GitHub project links were found in it. Add links like github.com/you/project to your resume if you want your code checked."}
          </p>
        </div>
      ) : mine.data && <p className="mt-2 text-pencil">No resume uploaded yet.</p>}
      <label className="mt-4 block max-w-md font-bold">
        {current ? "Upload a newer resume" : "Upload resume"}
        <span className="font-normal text-pencil"> (PDF or Word .docx, up to 5 MB)</span>
        <input
          type="file" accept={FILE_TYPES} disabled={upload.isPending} className={`${input} font-normal`}
          onChange={(event) => { const file = event.target.files?.[0]; if (file) upload.mutate(file); event.target.value = ""; }}
        />
      </label>
      {upload.isPending && <Loading>Reading your resume…</Loading>}
      <ErrorNote error={upload.error} />
      {earlier.length > 0 && (
        <p className="mt-4 text-sm text-pencil">Earlier uploads: {earlier.map((r) => `version ${r.version} (${r.filename}, ${when(r.uploaded_at)})`).join("; ")}.</p>
      )}
    </div>
  );
}

export function MyResume() {
  return (
    <>
      <PageTitle title="My resume" hint="Upload your resume. Your evaluators see it on their dashboard and compare it with the job description and your GitHub projects." />
      <ResumeUpload />
    </>
  );
}
