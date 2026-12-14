import { motion } from "motion/react";
import { type FormEvent, useRef, useState } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { errorMessage } from "../api/client";
import { MarkerHighlight } from "../components/MarkerHighlight";
import { TraceLine } from "../components/TraceLine";
import { HOME, useAuth } from "../lib/auth";
import { dur, ease } from "../motion/tokens";

const CODE = [
  "def login(email, password):",
  "    user = find_user(email)",
  "    if not user or not bcrypt.checkpw(",
  "            password.encode(), user.hash):",
  "        raise HTTPException(401)",
  "    return create_token(user.id)",
];
const EVIDENCE = [2, 3]; // zero-based: lines 3–4

/** Moment 1: the marker sweeps the evidence, then a trace draws to the finding. Plays once. */
function TraceHero() {
  const box = useRef<HTMLDivElement>(null);
  const from = useRef<HTMLSpanElement>(null);
  const to = useRef<HTMLParagraphElement>(null);
  return (
    <div ref={box} className="relative max-w-[520px]">
      <figure className="overflow-hidden rounded-xl border border-rule bg-sheet">
        <figcaption className="border-b border-rule px-4 py-2 font-mono text-sm text-pencil">auth.py</figcaption>
        <pre className="overflow-x-auto py-3 font-mono text-sm">
          {CODE.map((line, i) => (
            <div key={i} className="relative flex px-4">
              {EVIDENCE.includes(i) && <MarkerHighlight delay={0.4} />}
              <span aria-hidden className="relative w-7 shrink-0 select-none text-pencil">{i + 1}</span>
              <code className="relative">{line}</code>
              {i === EVIDENCE[1] && <span ref={from} className="absolute bottom-0 right-6 top-0 w-px" />}
            </div>
          ))}
        </pre>
      </figure>
      <motion.p
        ref={to}
        className="ml-auto mt-12 w-fit rounded-full border border-rule bg-sheet px-4 py-1.5"
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        transition={{ duration: dur.base, ease: ease.standard, delay: 1.3 }}
      >
        Answer matches auth.py, lines 3–4.
      </motion.p>
      <TraceLine containerRef={box} fromRef={from} toRef={to} delay={0.8} />
    </div>
  );
}

const input =
  "mt-1 w-full rounded-full border border-rule bg-sheet px-4 py-2.5 text-graphite placeholder:text-pencil";

export function SignIn() {
  const { user, signIn } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Only a path inside this app, so a crafted link can't send a signed-in user to another site.
  const wanted = params.get("next");
  const next = wanted?.startsWith("/") && !wanted.startsWith("//") ? wanted : null;
  if (user) return <Navigate to={next ?? HOME[user.role]} replace />;

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError(null);
    try {
      const signedIn = await signIn(String(form.get("email")), String(form.get("password")));
      toast.success("Signed in");
      navigate(next ?? HOME[signedIn.role], { replace: true });
    } catch (e) {
      setError(errorMessage(e));
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto grid min-h-screen max-w-[1200px] items-center gap-12 px-4 py-12 sm:px-6 lg:grid-cols-[1fr_400px]">
      <section className="min-w-0">
        <p className="font-bold">SkillTrace AI</p>
        <h1 className="mt-6 text-3xl font-bold tracking-tight sm:text-5xl">Prove you built it.</h1>
        <p className="mb-10 mt-4 max-w-[520px] text-lg">
          SkillTrace AI asks questions only a project's author can answer, then checks every answer against
          the code.
        </p>
        <TraceHero />
      </section>

      <form onSubmit={onSubmit} className="rounded-xl border border-rule bg-sheet p-8">
        <h2 className="text-xl font-bold">Sign in</h2>
        <label className="mt-6 block">
          Email
          <input name="email" type="email" required autoComplete="username" autoFocus className={input} />
        </label>
        <label className="mt-4 block">
          Password
          <input name="password" type="password" required autoComplete="current-password" className={input} />
        </label>
        {error && (
          <p role="alert" className="mt-4 text-redpen">
            {error}
          </p>
        )}
        <button
          type="submit"
          disabled={busy}
          className="mt-6 w-full rounded-full bg-graphite px-4 py-2.5 font-bold text-sheet disabled:opacity-60"
        >
          {busy ? "Signing in…" : "Sign in"}
        </button>
      </form>
    </div>
  );
}
