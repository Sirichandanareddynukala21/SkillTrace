import { Check } from "lucide-react";
import { motion } from "motion/react";
import { Link } from "react-router-dom";
import { dur, ease, stagger } from "../motion/tokens";

export type Step = { title: string; text: string; to: string; count?: number; done: boolean };

const CARD = { done: "border-verified/40 bg-verified/10", now: "border-info bg-info/10", todo: "border-rule" };
const DOT = { done: "bg-verified text-sheet", now: "bg-info text-sheet", todo: "border border-rule text-pencil" };

/** The work as numbered steps, built from live data: finished steps are green, the one to do now is blue
and pulses. Each step links to the screen where it happens. */
export function Flow({ label, steps }: { label: string; steps: Step[] }) {
  const first = steps.findIndex((step) => !step.done);
  const now = first === -1 ? steps.length - 1 : first;
  return (
    <ol aria-label={label} className="mt-6 grid gap-3 lg:auto-cols-fr lg:grid-flow-col">
      {steps.map((step, index) => {
        const state = index < now ? "done" : index === now ? "now" : "todo";
        return (
          <motion.li
            key={step.title}
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: dur.base, ease: ease.standard, delay: index * stagger }}
          >
            <Link to={step.to} aria-current={state === "now" ? "step" : undefined} className={`block h-full rounded-xl border p-4 hover:shadow-float ${CARD[state]}`}>
              <span className="flex items-center gap-2">
                <span className="relative flex size-7 items-center justify-center">
                  {state === "now" && (
                    <motion.span
                      aria-hidden
                      className="absolute inset-0 rounded-full bg-info"
                      animate={{ scale: [1, 1.8], opacity: [0.5, 0] }}
                      transition={{ duration: 1.4, ease: ease.standard, repeat: Infinity }}
                    />
                  )}
                  <span className={`relative flex size-7 items-center justify-center rounded-full text-sm font-bold ${DOT[state]}`}>
                    {state === "done" ? <Check aria-label="Done" size={16} /> : index + 1}
                  </span>
                </span>
                {state === "now" && <span className="text-sm font-bold text-info">Do this now</span>}
                {step.count !== undefined && <span className="ml-auto text-xl font-bold tabular-nums">{step.count}</span>}
              </span>
              <span className="mt-3 block font-bold">{step.title}</span>
              <span className="block text-sm text-pencil">{step.text}</span>
            </Link>
          </motion.li>
        );
      })}
    </ol>
  );
}
