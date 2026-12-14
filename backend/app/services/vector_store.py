"""Vector storage behind a small interface. ChromaDB today; replaceable without touching retrieval."""
import uuid
from functools import lru_cache
from typing import Any, Protocol
from urllib.parse import urlsplit

from app.core.config import ROOT, get_settings
from app.core.errors import AppError


class IndexMismatch(AppError):
    status = 409
    code = "index_mismatch"


class VectorStore(Protocol):
    def upsert(self, repo_id: uuid.UUID, tag: str, ids: list[str], vectors: list[list[float]],
               metadatas: list[dict[str, Any]]) -> None: ...

    def query(self, repo_id: uuid.UUID, tag: str, vector: list[float], k: int, commit_sha: str) -> list[str]: ...

    def tag(self, repo_id: uuid.UUID) -> str | None: ...

    def count(self, repo_id: uuid.UUID) -> int: ...

    def delete(self, repo_id: uuid.UUID) -> None: ...

    def heartbeat(self) -> None: ...


class ChromaStore:
    """One collection per repository, tagged with the embedding recipe (model@version) behind its vectors."""

    def __init__(self, client: Any) -> None:
        self._client = client

    @staticmethod
    def _name(repo_id: uuid.UUID) -> str:
        return f"repo_{repo_id.hex}"

    def upsert(self, repo_id: uuid.UUID, tag: str, ids: list[str], vectors: list[list[float]],
               metadatas: list[dict[str, Any]]) -> None:
        collection = self._client.get_or_create_collection(
            self._name(repo_id), metadata={"hnsw:space": "cosine", "embedding": tag}
        )
        self._check(collection, tag)
        for start in range(0, len(ids), 1000):  # stay well under Chroma's per-call batch limit
            end = start + 1000
            collection.upsert(ids=ids[start:end], embeddings=vectors[start:end], metadatas=metadatas[start:end])

    def query(self, repo_id: uuid.UUID, tag: str, vector: list[float], k: int, commit_sha: str) -> list[str]:
        """Chunk ids, nearest first, restricted to one repository and one commit."""
        collection = self._get(repo_id)
        if collection is None:
            raise IndexMismatch("The search index for this repository is missing from the vector store. "
                                "Rebuild it with: POST /api/repos/{id}/reindex (or make reindex).")
        self._check(collection, tag)
        found = collection.query(query_embeddings=[vector], n_results=k, where={"commit_sha": commit_sha},
                                 include=[])
        return list(found["ids"][0])

    def _get(self, repo_id: uuid.UUID) -> Any:
        try:
            return self._client.get_collection(self._name(repo_id))
        except Exception:  # noqa: BLE001 - chromadb raises different types for "no such collection" by version
            return None

    def count(self, repo_id: uuid.UUID) -> int:
        """How many vectors are stored for a repository. 0 when it has no index here."""
        collection = self._get(repo_id)
        return collection.count() if collection is not None else 0

    def tag(self, repo_id: uuid.UUID) -> str | None:
        """The embedding recipe a repository's vectors were built with, or None when it has no index here."""
        collection = self._get(repo_id)
        if collection is None:
            return None
        metadata = collection.metadata or {}
        # Collections from before versioning only recorded the model name.
        return metadata.get("embedding") or f"{metadata.get('embedding_model')}@unversioned"

    @staticmethod
    def _check(collection: Any, tag: str) -> None:
        metadata = collection.metadata or {}
        indexed = metadata.get("embedding") or f"{metadata.get('embedding_model')}@unversioned"
        if indexed != tag:
            raise IndexMismatch(
                f"This repository's search index was built with {indexed}, but the server now uses {tag}. "
                "Rebuild it with: POST /api/repos/{id}/reindex (or make reindex)."
            )

    def delete(self, repo_id: uuid.UUID) -> None:
        try:
            self._client.delete_collection(self._name(repo_id))
        except Exception:  # noqa: BLE001 - deleting a collection that was never created is fine
            pass

    def heartbeat(self) -> None:
        self._client.heartbeat()


@lru_cache
def get_store() -> VectorStore:
    """Chroma server when CHROMA_URL is set (Docker), otherwise an embedded store under data/chroma."""
    import chromadb

    url = get_settings().chroma_url
    if url:
        parts = urlsplit(url)
        return ChromaStore(chromadb.HttpClient(host=parts.hostname or "localhost", port=parts.port or 8000))
    return ChromaStore(chromadb.PersistentClient(path=str(ROOT / "data" / "chroma")))
