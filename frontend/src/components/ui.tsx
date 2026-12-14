import { motion } from "motion/react";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { Link } from "react-router-dom";
import { errorMessage } from "../api/client";
import { dur, ease } from "../motion/tokens";

export const input =
  "mt-1 w-full rounded-xl border border-rule bg-sheet px-4 py-2.5 text-graphite placeholder:text-pencil disabled:opacity-60";
const base = "inline-flex items-center justify-center gap-2 rounded-full px-4 py-2 font-bold disabled:opacity-50";
const primary = `${base} bg-graphite text-sheet`;
const quiet = `${base} border border-rule hover:bg-paper`;

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & { quiet?: boolean };

export function Button({ quiet: isQuiet, className = "", type = "button", ...props }: ButtonProps) {
  return <button type={type} className={`${isQuiet ? quiet : primary} ${className}`} {...props} />;
}

export function LinkButton({ to, children, quiet: isQuiet }: { to: string; children: ReactNode; quiet?: boolean }) {
  return (
    <Link to={to} className={isQuiet ? quiet : primary}>
      {children}
    </Link>
  );
}

/** `hint` says in one sentence what the page is for. */
export function PageTitle({ title, hint, children }: { title: string; hint?: string; children?: ReactNode }) {
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-2xl font-bold">{title}</h1>
        <div className="flex flex-wrap gap-2">{children}</div>
      </div>
      {hint && <p className="mt-1 max-w-3xl text-pencil">{hint}</p>}
    </>
  );
}

export type Tone = "verified" | "redpen" | "review" | "info" | "neutral";
const TONES: Record<Tone, string> = {
  verified: "border-verified/40 bg-verified/15 text-verified",
  redpen: "border-redpen/40 bg-redpen/15 text-redpen",
  review: "border-review/40 bg-review/15 text-review",
  info: "border-info/40 bg-info/15 text-info",
  neutral: "border-rule bg-paper text-pencil",
};

/** A small status label. Colour carries meaning only: green = good, red = problem, amber = in progress
or needs a look, blue = waiting on someone. The text always says the same thing as the colour. */
export function Chip({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return (
    <span className={`inline-block whitespace-nowrap rounded-full border px-2.5 py-0.5 text-sm font-bold ${TONES[tone]}`}>
      {children}
    </span>
  );
}

export function Legend() {
  return (
    <p className="mt-6 flex flex-wrap items-center gap-2 text-sm text-pencil">
      What the colours mean:
      <Chip tone="info">Waiting on someone</Chip>
      <Chip tone="review">In progress or check it</Chip>
      <Chip tone="verified">Good</Chip>
      <Chip tone="redpen">Problem</Chip>
    </p>
  );
}

export function Loading({ children }: { children: ReactNode }) {
  return (
    <p role="status" className="mt-6 text-pencil">
      {children}
    </p>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="mt-6 border-t border-rule pt-6 text-pencil">{children}</p>;
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <p role="alert" className="mt-4 text-redpen">
      {typeof error === "string" ? error : errorMessage(error)}
    </p>
  );
}

/** A horizontal progress line. Only transform is animated. */
export function ProgressLine({ value, tone = "graphite" }: { value: number; tone?: "graphite" | "redpen" }) {
  return (
    <div className="h-1 w-full overflow-hidden rounded-full bg-rule" aria-hidden>
      <motion.div
        className={`h-full origin-left ${tone === "redpen" ? "bg-redpen" : "bg-graphite"}`}
        initial={false}
        animate={{ scaleX: Math.max(0, Math.min(1, value)) }}
        transition={{ duration: dur.base, ease: ease.standard }}
      />
    </div>
  );
}

export const th = "py-2 pr-4 font-normal text-pencil";
export const td = "py-3 pr-4 align-top";

export function shortSha(sha: string | null | undefined): string {
  return sha ? sha.slice(0, 10) : "–";
}

export function repoName(url: string | null | undefined): string {
  return url ? url.replace(/^https?:\/\/[^/]+\//, "") : "Repository";
}

export function when(iso: string | null | undefined): string {
  return iso ? new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "–";
}
