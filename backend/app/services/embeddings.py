"""Embedding interface, separate from the LLM interface. The model runs locally, inside the backend.

There is no network call per request, so there is nothing to time out or retry: the only failure is the
model not loading, which is reported as EmbeddingError.
"""
from functools import lru_cache
from typing import Any, Protocol

from app.core.config import get_settings
from app.core.errors import AppError


class EmbeddingError(AppError):
    status = 503
    code = "embedding_unavailable"


class Embedder(Protocol):
    name: str
    version: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...


def index_tag(embedder: Embedder) -> str:
    """Identifies what produced an index. Stored with it, so vectors from two recipes are never mixed."""
    return f"{embedder.name}@{embedder.version}"


class TransformerEmbedder:
    """A Hugging Face encoder: mean pooling over the last hidden state, L2-normalised."""

    def __init__(self, name: str, version: str = "mean-l2-v1", batch_size: int = 16, max_tokens: int = 256) -> None:
        self.name, self.version = name, version
        self._batch_size, self._max_tokens = batch_size, max_tokens
        self._model: Any = None
        self._tokenizer: Any = None

    @property
    def ready(self) -> bool:
        return self._model is not None

    @property
    def dimension(self) -> int:
        """Vector size, read from the loaded model rather than configured."""
        self._load()
        return int(self._model.config.hidden_size)

    def _load(self) -> None:
        if self._model is not None:
            return
        try:
            from transformers import AutoModel, AutoTokenizer  # heavy import, only when first needed

            self._tokenizer = AutoTokenizer.from_pretrained(self.name)
            self._model = AutoModel.from_pretrained(self.name).eval()
        except Exception as error:  # noqa: BLE001 - any load failure gets the same actionable message
            raise EmbeddingError(
                f"Couldn't load the embedding model {self.name}. Connect to the internet once so it can "
                "download, then try again.",
                diagnostics={"error": repr(error)},
            ) from error

    def embed(self, texts: list[str]) -> list[list[float]]:
        import torch

        self._load()
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            batch = self._tokenizer(texts[start:start + self._batch_size], padding=True, truncation=True,
                                    max_length=self._max_tokens, return_tensors="pt")
            with torch.no_grad():
                hidden = self._model(**batch).last_hidden_state
            mask = batch["attention_mask"].unsqueeze(-1)
            pooled = (hidden * mask).sum(1) / mask.sum(1).clamp(min=1)
            vectors += torch.nn.functional.normalize(pooled, dim=1).tolist()
        return vectors


@lru_cache
def get_embedder() -> Embedder:
    """The configured embedding model, loaded once per process."""
    s = get_settings()
    return TransformerEmbedder(s.embedding_model, s.embedding_version, s.embedding_batch_size, s.embedding_max_tokens)
