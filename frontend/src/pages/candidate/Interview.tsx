import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { toast } from "sonner";
import { api, errorMessage } from "../../api/client";
import type { Session } from "../../api/types";
import { Button, ErrorNote, input, LinkButton, Loading, ProgressLine } from "../../components/ui";
import { dur, ease } from "../../motion/tokens";

const LAST_STRETCH_SECONDS = 60;

export function clock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** Counts down for display only. The server decides when time is up; this just asks it again at zero. */
function useCountdown(session: Session | undefined, onZero: () => void): number {
  const [ticked, setLeft] = useState<number | null>(null);
  const zero = useRef(onZero);
  zero.current = onZero;
  useEffect(() => {
    if (session?.status !== "in_progress") return;
    const deadline = performance.now() + session.seconds_remaining * 1000;
    const tick = () => {
      const seconds = Math.max(0, (deadline - performance.now()) / 1000);
      setLeft(seconds);
      if (seconds === 0) {
        clearInterval(timer);
        zero.current();
      }
    };
    const timer = setInterval(tick, 500);
    tick();
    return () => clearInterval(timer);
  }, [session?.status, session?.seconds_remaining]);
  // Before the first tick, use what the server just reported, so the timer line never starts empty.
  return ticked ?? session?.seconds_remaining ?? 0;
}

function Sheet({ children }: { children: React.ReactNode }) {
  return <div className="mx-auto max-w-[680px] py-4 text-center">{children}</div>;
}

export function Interview() {
  const { id } = useParams();
  const client = useQueryClient();
  const key = ["session", id];
  const [index, setIndex] = useState(0);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [confirming, setConfirming] = useState(false);

  const session = useQuery({ queryKey: key, queryFn: async () => (await api.get<Session>(`/assignments/${id}/session`)).data });
  const accept = (data: Session) => client.setQueryData(key, data);
  const refetch = () => void client.invalidateQueries({ queryKey: key });

  const start = useMutation({
    mutationFn: async () => (await api.post<Session>(`/assignments/${id}/start`)).data,
    onSuccess: (data) => { accept(data); toast.success("Interview started"); },
  });
  const save = useMutation({
    mutationFn: async ({ questionId, text }: { questionId: string; text: string }) =>
      (await api.put<Session>(`/assignments/${id}/answers/${questionId}`, { text })).data,
    onSuccess: accept,
    onError: (error) => { toast.error(errorMessage(error)); refetch(); },  // e.g. time ran out: show the real state
  });
  const finish = useMutation({
    mutationFn: async () => (await api.post<Session>(`/assignments/${id}/finish`)).data,
    onSuccess: (data) => { accept(data); toast.success("Interview submitted"); },
  });

  const data = session.data;
  const left = useCountdown(data, refetch);
  const question = data?.questions[Math.min(index, Math.max(0, (data?.questions.length ?? 1) - 1))];
  const saved = question ? data?.answers[question.id] ?? "" : "";
  const text = question ? drafts[question.id] ?? saved : "";
  const dirty = question !== undefined && text.trim() !== saved;

  // Autosave a draft shortly after typing stops, so a refresh or a crash loses nothing.
  useEffect(() => {
    if (!question || !dirty || data?.status !== "in_progress") return;
    const timer = setTimeout(() => save.mutate({ questionId: question.id, text }), 1500);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text, question?.id, dirty, data?.status]);

  if (session.isPending) return <Loading>Loading interview…</Loading>;
  if (session.error || !data) return <ErrorNote error={session.error} />;

  if (data.status === "assigned") {
    return (
      <Sheet>
        <h1 className="text-2xl font-bold">{data.assessment_title}</h1>
        {data.assessment_description && <p className="mt-3 text-pencil">{data.assessment_description}</p>}
        <ul className="mx-auto mt-6 max-w-md list-disc space-y-2 pl-5 text-left">
          <li>{data.question_count} questions about your own project, {data.duration_minutes} minutes in total.</li>
          <li>The timer starts when you press Start and keeps running if you close or refresh the page.</li>
          <li>You can move between questions and change answers until you submit or time runs out.</li>
          <li>Your answers are saved as you type. Only your answers and their save times are recorded.</li>
        </ul>
        <ErrorNote error={start.error} />
        <Button className="mt-8" disabled={start.isPending} onClick={() => start.mutate()}>
          {start.isPending ? "Starting interview…" : "Start interview"}
        </Button>
      </Sheet>
    );
  }

  if (data.status !== "in_progress" || !question) {
    return (
      <Sheet>
        <motion.h1 className="text-2xl font-bold" initial={{ opacity: 0, scale: 1.04 }} animate={{ opacity: 1, scale: 1 }} transition={{ duration: dur.emphasis, ease: ease.standard }}>
          {data.status === "expired" ? "Time ran out." : "Interview submitted."}
        </motion.h1>
        <p className="mt-3 text-pencil">
          {data.status === "expired" ? "The answers you had saved were submitted. " : ""}Your evaluator will see the results.
        </p>
        <div className="mt-8"><LinkButton quiet to="/interviews">Back to my interviews</LinkButton></div>
      </Sheet>
    );
  }

  const total = data.duration_minutes * 60;
  const lastStretch = left <= LAST_STRETCH_SECONDS;
  const answered = data.questions.filter((q) => (drafts[q.id] ?? data.answers[q.id] ?? "").trim()).length;
  const go = (next: number) => {
    if (dirty) save.mutate({ questionId: question.id, text });
    setConfirming(false);
    setIndex(next);
  };
  const submit = async () => {
    if (dirty) await save.mutateAsync({ questionId: question.id, text }).catch(() => undefined);
    finish.mutate();
  };

  return (
    <div className="mx-auto max-w-[680px]">
      <ProgressLine value={left / total} tone={lastStretch ? "redpen" : "graphite"} />
      <div className="mt-3 flex items-baseline justify-between gap-4">
        <span className="font-bold">{data.assessment_title}</span>
        <span className={`tabular-nums ${lastStretch ? "text-redpen" : ""}`} role="timer" aria-label="Time remaining">
          Time remaining {clock(left)}
        </span>
      </div>

      <AnimatePresence mode="wait" initial={false}>
        <motion.div
          key={question.id}
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, transition: { duration: dur.micro, ease: ease.exit } }}
          transition={{ duration: dur.base, ease: ease.standard }}
          className="mt-8 text-center"
        >
          <p className="text-pencil">Question {index + 1} of {data.questions.length}</p>
          <h1 className="mt-2 text-xl">{question.text}</h1>
          <p className="mt-3 flex flex-wrap justify-center gap-2">
            {question.files.map((file) => <span key={file} className="rounded-full border border-rule px-3 py-0.5 font-mono text-sm">{file}</span>)}
          </p>
          <label className="mt-6 block text-left">
            Your answer
            <textarea
              rows={9}
              maxLength={5000}
              value={text}
              onChange={(event) => setDrafts((d) => ({ ...d, [question.id]: event.target.value }))}
              placeholder="Explain it in your own words. Name the functions and files you mean."
              className={input}
            />
          </label>
          <p className="mt-1 text-left text-sm text-pencil" aria-live="polite">
            {save.isPending ? "Saving…" : dirty ? "Not saved yet" : saved ? "Answer saved" : "Nothing written yet"}
          </p>
        </motion.div>
      </AnimatePresence>

      <div className="mt-6 flex flex-wrap items-center justify-between gap-3">
        <Button quiet disabled={index === 0} onClick={() => go(index - 1)}>Previous</Button>
        <nav aria-label="Questions" className="flex flex-wrap justify-center gap-1.5">
          {data.questions.map((q, i) => {
            const done = (drafts[q.id] ?? data.answers[q.id] ?? "").trim() !== "";
            return (
              <button
                key={q.id}
                type="button"
                aria-label={`Question ${i + 1}${done ? ", answered" : ""}`}
                aria-current={i === index}
                onClick={() => go(i)}
                className={`h-8 w-8 rounded-full border text-sm ${i === index ? "border-graphite bg-graphite text-sheet" : done ? "border-verified text-verified" : "border-rule"}`}
              >
                {i + 1}
              </button>
            );
          })}
        </nav>
        {index < data.questions.length - 1
          ? <Button onClick={() => go(index + 1)}>Next</Button>
          : <Button onClick={() => { if (dirty) save.mutate({ questionId: question.id, text }); setConfirming(true); }}>Finish interview</Button>}
      </div>

      {index < data.questions.length - 1 && !confirming && (
        <p className="mt-4 text-right"><button type="button" className="text-pencil underline underline-offset-4" onClick={() => setConfirming(true)}>Finish early</button></p>
      )}
      {confirming && (
        <motion.div role="alertdialog" aria-label="Submit interview" className="mt-6 rounded-xl border border-rule p-4" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: dur.base }}>
          <p>You answered {answered} of {data.questions.length} questions. After submitting you cannot change your answers.</p>
          <ErrorNote error={finish.error} />
          <div className="mt-3 flex flex-wrap gap-2">
            <Button disabled={finish.isPending} onClick={() => void submit()}>{finish.isPending ? "Submitting…" : "Submit interview"}</Button>
            <Button quiet onClick={() => setConfirming(false)}>Keep working</Button>
          </div>
        </motion.div>
      )}
    </div>
  );
}
