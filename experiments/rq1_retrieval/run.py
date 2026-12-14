"""RQ1 retrieval benchmark: BM25, CodeBERT and MiniLM, each alone and fused with BM25 by RRF.

Every method sees the same repository, the same chunks (from the app's own chunker and file filter)
and the same questions, and goes through the app's own fusion and duplicate suppression. Scores are
hit rates on this benchmark; they are not confidence values.

Run:  make benchmark                                   fixture repository (results.csv)
      run.py --repo DIR --questions FILE --name NAME   another repository (results_NAME.csv)
      run.py ... --ablate                              also compare candidate-list settings for method E
Both models are downloaded on first use.
"""
import argparse
import csv
import json
import subprocess
import sys
import uuid
import warnings
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))
warnings.filterwarnings("ignore")

from app.services.chunker import chunk_file  # noqa: E402
from app.services.embeddings import TransformerEmbedder  # noqa: E402
from app.services.ingestion import LANGUAGES, embedding_text, skip_reason  # noqa: E402
from app.services.retrieval import BM25_MIN_RATIO, CANDIDATES, _bm25_search, select_evidence  # noqa: E402

MODELS = {"codebert": ("microsoft/codebert-base", 512), "minilm": ("sentence-transformers/all-MiniLM-L6-v2", 256)}
KS = (1, 3, 5, 10)


@dataclass
class Item:
    id: str
    file_path: str
    start_line: int
    end_line: int
    symbol_name: str | None
    content: str


def load_chunks(repo: Path) -> list[Item]:
    """Chunk a repository exactly as ingestion would: tracked files, minus secrets/generated/binary."""
    if (repo / ".git").exists():
        listed = subprocess.run(["git", "ls-files", "-z"], cwd=repo, capture_output=True, text=True, check=True)
        paths = [p for p in listed.stdout.split("\0") if p]
    else:
        paths = sorted(str(PurePosixPath(p.relative_to(repo))) for p in repo.rglob("*") if p.is_file())
    items = []
    for rel in paths:
        path = repo / rel
        if skip_reason(PurePosixPath(rel), path, 1024 * 1024):
            continue
        language = LANGUAGES.get(path.suffix.lower(), path.suffix.lower().lstrip(".") or "text")
        for c in chunk_file(rel, path.read_text("utf-8"), language):
            items.append(Item(f"{rel}:{c.start_line}-{c.end_line}", rel, c.start_line, c.end_line,
                              c.symbol_name, c.content))
    return items


def vector_rankings(model: str, max_tokens: int, items: list[Item], queries: list[str]) -> list[list[str]]:
    """Exact cosine ranking (vectors are L2-normalised), every chunk ranked."""
    embedder = TransformerEmbedder(model, max_tokens=max_tokens)
    docs = embedder.embed([embedding_text(i.file_path, i.content) for i in items])
    out = []
    for vector in embedder.embed(queries):
        sims = [sum(a * b for a, b in zip(vector, d)) for d in docs]
        out.append([items[n].id for n in sorted(range(len(items)), key=lambda n: (-sims[n], items[n].id))])
    return out


def is_relevant(item: Item, relevant: list[list[str | None]]) -> bool:
    for file_path, symbol in relevant:
        if item.file_path != file_path:
            continue
        if symbol is None or item.symbol_name == symbol or symbol == f"@{item.start_line}":
            return True
    return False


def first_hit(results: list[Item], relevant: list[list[str | None]]) -> int | None:
    return next((rank for rank, item in enumerate(results, 1) if is_relevant(item, relevant)), None)


def score(ranks: dict[int, int | None], group: list[int]) -> dict[str, float]:
    row: dict[str, float] = {f"hit@{k}": sum(1 for n in group if ranks[n] and ranks[n] <= k) for k in KS}
    row["mrr"] = round(sum(1 / ranks[n] for n in group if ranks[n]) / len(group), 3)
    return row


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, default=HERE / "fixture_repo")
    parser.add_argument("--questions", type=Path, default=HERE / "questions.json")
    parser.add_argument("--name", default="")
    parser.add_argument("--ablate", action="store_true")
    args = parser.parse_args()
    suffix = f"_{args.name}" if args.name else ""

    items = load_chunks(args.repo)
    by_id = {i.id: i for i in items}
    questions = json.loads(args.questions.read_text())["questions"]
    queries = [q["q"] for q in questions]
    index_id = uuid.uuid4()

    def bm25(n: int, limit: int = CANDIDATES, min_ratio: float = BM25_MIN_RATIO) -> list[str]:
        return _bm25_search(items, index_id, queries[n], limit, min_ratio)  # type: ignore[arg-type]

    vectors = {name: vector_rankings(model, tokens, items, queries) for name, (model, tokens) in MODELS.items()}
    methods = {
        "A. BM25 only": lambda n: {"bm25": bm25(n)},
        "B. CodeBERT only": lambda n: {"vector": vectors["codebert"][n][:CANDIDATES]},
        "C. CodeBERT + BM25 (RRF)": lambda n: {"bm25": bm25(n), "vector": vectors["codebert"][n][:CANDIDATES]},
        "D. MiniLM only": lambda n: {"vector": vectors["minilm"][n][:CANDIDATES]},
        "E. MiniLM + BM25 (RRF)": lambda n: {"bm25": bm25(n), "vector": vectors["minilm"][n][:CANDIDATES]},
    }
    answerable = [n for n, q in enumerate(questions) if q["relevant"]]
    types = list(dict.fromkeys(questions[n]["type"] for n in answerable))
    rows, detail = [], []
    for method, rankings in methods.items():
        ranks = {}
        for n in answerable:
            results = [item for item, _ in select_evidence(rankings(n), by_id, max(KS))]
            ranks[n] = first_hit(results, questions[n]["relevant"])
            detail.append({"method": method, "type": questions[n]["type"], "question": queries[n],
                           "rank_of_first_relevant": ranks[n] or "", "top1": results[0].id if results else ""})
        for scope in ["all", *types]:
            group = [n for n in answerable if scope == "all" or questions[n]["type"] == scope]
            rows.append({"method": method, "questions": scope, "n": len(group), **score(ranks, group)})

    for name, data in ((f"results{suffix}.csv", rows), (f"results{suffix}_per_question.csv", detail)):
        with (HERE / name).open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(data[0]))
            writer.writeheader()
            writer.writerows(data)

    print(f"{args.repo.name}: {len(items)} chunks, {len(answerable)} answerable questions, "
          f"{len(questions) - len(answerable)} unanswerable\n")
    print(f"{'method':27}" + "".join(f"{f'hit@{k}':>8}" for k in KS) + f"{'MRR':>8}")
    for row in rows:
        if row["questions"] == "all":
            print(f"{row['method']:27}" + "".join(f"{row[f'hit@{k}']:>5}/{row['n']:<2}" for k in KS) + f"{row['mrr']:>8}")
    print("\nhit@5 by question type")
    print(f"{'method':27}" + "".join(f"{t[:11]:>13}" for t in types))
    for method in methods:
        cells = [next(r for r in rows if r["method"] == method and r["questions"] == t) for t in types]
        print(f"{method:27}" + "".join(f"{c['hit@5']:>10}/{c['n']:<2}" for c in cells))
    print("\nQuestions the repository cannot answer (no relevant chunk exists):")
    for n, q in enumerate(questions):
        if not q["relevant"]:
            print(f"  {q['q']!r}: {len(bm25(n))} keyword hits; vector search always returns its nearest chunks")
    missed = [d for d in detail if d["method"].startswith("E.") and (not d["rank_of_first_relevant"] or d["rank_of_first_relevant"] > 5)]
    print(f"\nMiniLM + BM25 misses at 5: {len(missed)}")
    for d in missed:
        print(f"  [{d['type']}] {d['question']!r} -> rank {d['rank_of_first_relevant'] or 'not in top 10'}, top1 {d['top1']}")

    if args.ablate:
        print("\nAblation for MiniLM + BM25 (RRF k=60): candidates per retriever x BM25 score floor")
        print(f"{'candidates':>10} {'bm25 floor':>10}" + "".join(f"{f'hit@{k}':>8}" for k in KS) + f"{'MRR':>8}")
        for candidates in (20, 10, 5):
            for floor in (0.0, 0.25, 0.5, 0.75):
                ranks = {}
                for n in answerable:
                    rankings = {"bm25": bm25(n, candidates, floor), "vector": vectors["minilm"][n][:candidates]}
                    results = [item for item, _ in select_evidence(rankings, by_id, max(KS))]
                    ranks[n] = first_hit(results, questions[n]["relevant"])
                s = score(ranks, answerable)
                print(f"{candidates:>10} {floor:>10}" + "".join(f"{int(s[f'hit@{k}']):>5}/{len(answerable):<2}" for k in KS) + f"{s['mrr']:>8}")


if __name__ == "__main__":
    main()
