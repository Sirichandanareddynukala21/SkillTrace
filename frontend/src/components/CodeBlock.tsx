import type { Citation, Evidence } from "../api/types";
import { MarkerHighlight } from "./MarkerHighlight";

type Props = {
  evidence: Evidence;
  /** Lines to mark as the evidence for the selected item. */
  highlight?: Citation | null;
  /** Receives the first highlighted line, so a trace can be drawn to it. */
  anchorRef?: (element: HTMLElement | null) => void;
  label?: string;
};

/** Source code with real line numbers and a marker-pen highlight over cited lines. */
export function CodeBlock({ evidence, highlight, anchorRef, label }: Props) {
  const active = highlight?.file_path === evidence.file_path ? highlight : null;
  return (
    <figure className="overflow-hidden rounded-xl border border-rule bg-sheet">
      <figcaption className="flex flex-wrap items-center justify-between gap-2 border-b border-rule px-4 py-2 text-sm">
        <span className="font-mono">
          {evidence.file_path}
          <span className="text-pencil"> · lines {evidence.start_line}–{evidence.end_line}</span>
        </span>
        <span className="text-pencil">{label ?? evidence.symbol_name ?? evidence.chunk_type}</span>
      </figcaption>
      <pre className="overflow-x-auto py-2 font-mono text-sm leading-6">
        {evidence.content.split("\n").map((line, index) => {
          const number = evidence.start_line + index;
          const marked = active !== null && number >= active.start_line && number <= active.end_line;
          return (
            <div
              key={number}
              ref={marked && number === active.start_line ? anchorRef : undefined}
              className="relative flex px-4"
            >
              {marked && <MarkerHighlight key={`${active.start_line}-${active.end_line}`} />}
              <span aria-hidden className="relative w-10 shrink-0 select-none text-pencil">{number}</span>
              <code className="relative whitespace-pre">{line || " "}</code>
            </div>
          );
        })}
      </pre>
    </figure>
  );
}
