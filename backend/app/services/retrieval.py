"""Hybrid evidence retrieval: BM25 keywords + vector similarity, merged with Reciprocal Rank Fusion."""
import re
import time
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from rank_bm25 import BM25Okapi
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import diag, log_event
from app.db.models import CodeChunk, Repository
from app.services import embeddings, vector_store

RRF_K = 60
CANDIDATES = 20  # taken from each retriever before fusion
BM25_MIN_RATIO = 0.0  # keyword hits scoring below this share of the best hit are dropped before fusion
_WORD = re.compile(r"[A-Za-z]+|\d+")
_CAMEL = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
_STOPWORDS = frozenset("a an and are as at be by do does for from how in is it of on or that the this to "
                       "what when where which who why with".split())


@dataclass
class Evidence:
    """A retrieved chunk with its full provenance: repository, commit, file and lines."""

    chunk_id: str
    repo_id: uuid.UUID
    commit_sha: str
    file_path: str
    start_line: int
    end_line: int
    symbol_name: str | None
    chunk_type: str
    language: str | None
    content: str
    rank: int = 0  # position in the fused list, 1 = best. An ordering, not a confidence.
    found_by: list[str] = field(default_factory=list)  # "bm25", "vector"
    ranks: dict[str, int] = field(default_factory=dict)  # rank within each retriever that found it


def as_evidence(chunk: CodeChunk) -> Evidence:
    """A stored chunk as evidence, without a retrieval rank."""
    return Evidence(chunk.id, chunk.repo_id, chunk.commit_sha, chunk.file_path, chunk.start_line, chunk.end_line,
                    chunk.symbol_name, chunk.chunk_type, chunk.language, chunk.content)


def chunks_by_id(db: Session, repo_id: uuid.UUID, ids: Iterable[str]) -> dict[str, Evidence]:
    """Load stored chunks of one repository in a single query."""
    wanted = set(ids)
    if not wanted:
        return {}
    rows = db.scalars(select(CodeChunk).where(CodeChunk.repo_id == repo_id, CodeChunk.id.in_(wanted)))
    return {row.id: as_evidence(row) for row in rows}


def tokenize(text: str) -> list[str]:
    """Lower-case words, with camelCase and snake_case identifiers split apart."""
    return [part.lower() for word in _WORD.findall(text) for part in (_CAMEL.findall(word) or [word])]


def rrf(rankings: list[list[str]], k: int = RRF_K) -> list[str]:
    """Reciprocal Rank Fusion: score(id) = sum over rankings of 1 / (k + rank)."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, 1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores, key=lambda item: (-scores[item], item))


# ponytail: keyword index rebuilt from PostgreSQL per process and kept in memory;
# persist it (or move to Postgres full-text search) if repositories grow past a few thousand chunks.
_bm25_cache: dict[uuid.UUID, tuple[list[str], list[set[str]], BM25Okapi]] = {}


def forget(repo_id: uuid.UUID) -> None:
    """Drop the cached keyword index after a repository is (re)ingested or fails."""
    _bm25_cache.pop(repo_id, None)


def _bm25_search(chunks: list[CodeChunk], repo_id: uuid.UUID, query: str, limit: int = CANDIDATES,
                 min_ratio: float = BM25_MIN_RATIO) -> list[str]:
    if repo_id not in _bm25_cache:
        docs = [tokenize(f"{c.file_path} {c.symbol_name or ''} {c.content}") for c in chunks]
        _bm25_cache[repo_id] = ([c.id for c in chunks], [set(d) for d in docs], BM25Okapi(docs))
    ids, vocab, index = _bm25_cache[repo_id]
    terms = [t for t in tokenize(query) if t not in _STOPWORDS]
    if not terms:
        return []
    scores = index.get_scores(terms)
    # Only chunks that share a term with the query count as keyword hits.
    hits = sorted((i for i in range(len(ids)) if vocab[i].intersection(terms)), key=lambda i: (-scores[i], ids[i]))
    floor = scores[hits[0]] * min_ratio if hits else 0.0
    return [ids[i] for i in hits[:limit] if scores[i] >= floor]


def select_evidence(rankings: dict[str, list[str]], by_id: dict[str, Any], k: int) -> list[tuple[Any, dict[str, int]]]:
    """Fuse the rankings and keep the top k chunks, with each chunk's rank in every retriever that found it.

    Windows overlap by design, so only the best-ranked chunk is kept for any stretch of a file.
    """
    kept: list[tuple[Any, dict[str, int]]] = []
    for cid in rrf(list(rankings.values())):
        c = by_id[cid]
        if any(o.file_path == c.file_path and o.start_line <= c.end_line and c.start_line <= o.end_line
               for o, _ in kept):
            continue
        kept.append((c, {name: ranking.index(cid) + 1 for name, ranking in rankings.items() if cid in ranking}))
        if len(kept) == k:
            break
    return kept


def retrieve(db: Session, repo: Repository, query: str, k: int = 5, commit_sha: str | None = None) -> list[Evidence]:
    """Top-k evidence for a query, from this repository at this commit only."""
    started = time.monotonic()
    sha = repo.commit_sha or ""
    if commit_sha and commit_sha != sha:
        return []  # never answer from a different version than the one asked about
    chunks = list(db.scalars(
        select(CodeChunk).where(CodeChunk.repo_id == repo.id, CodeChunk.commit_sha == sha).order_by(CodeChunk.id)
    ))
    if not chunks or not query.strip():
        return []
    by_id = {c.id: c for c in chunks}
    embedder = embeddings.get_embedder()
    rankings = {
        "bm25": _bm25_search(chunks, repo.id, query),
        "vector": [i for i in vector_store.get_store().query(
            repo.id, embeddings.index_tag(embedder), embedder.embed([query])[0], CANDIDATES, sha) if i in by_id],
    }
    results = [
        Evidence(c.id, c.repo_id, c.commit_sha, c.file_path, c.start_line, c.end_line, c.symbol_name,
                 c.chunk_type, c.language, c.content, rank, list(found), found)
        for rank, (c, found) in enumerate(select_evidence(rankings, by_id, k), 1)
    ]
    log_event("retrieval", repo_id=repo.id, commit_sha=sha, results=len(results),
              bm25_hits=len(rankings["bm25"]), vector_hits=len(rankings["vector"]),
              ms=int((time.monotonic() - started) * 1000), **diag(query=query))
    return results


def format_evidence(evidence: list[Evidence]) -> str:
    """Evidence as it is shown to the LLM: a provenance header, then numbered code lines."""
    blocks = []
    for e in evidence:
        code = "\n".join(f"{e.start_line + i}: {line}" for i, line in enumerate(e.content.splitlines()))
        blocks.append(f"[chunk {e.chunk_id}] {e.file_path} lines {e.start_line}-{e.end_line}\n{code}")
    return "\n\n".join(blocks)


def cites_evidence(file_path: str, start_line: int, end_line: int, evidence: list[Evidence]) -> bool:
    """True when a cited range lies inside one of the supplied chunks."""
    return any(e.file_path == file_path and e.start_line <= start_line <= end_line <= e.end_line for e in evidence)
