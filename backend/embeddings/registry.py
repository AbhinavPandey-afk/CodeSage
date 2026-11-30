"""Per-repository vector store registry.

Stores live in memory, but the embedding items are also persisted to disk so
a server restart (e.g. uvicorn --reload) does not leave a "ready" repository
without an index. On a cache miss, get_store rebuilds the TF-IDF index from
the persisted items — cheap compared to re-cloning and re-parsing.
"""
import json
import threading
from dataclasses import asdict
from pathlib import Path

from app.core.config import settings
from app.core.logging import get_logger
from embeddings.vector_store.base import EmbeddingItem, VectorStore
from embeddings.vector_store.tfidf_store import TfidfFaissStore

logger = get_logger(__name__)

_lock = threading.Lock()
_stores: dict[str, VectorStore] = {}


def _items_path(repo_id: str) -> Path:
    safe_id = "".join(c for c in repo_id if c.isalnum() or c in "-_")
    return settings.workspace_dir / "_vector_index" / f"{safe_id}.json"


def _persist_items(repo_id: str, items: list[EmbeddingItem]) -> None:
    try:
        path = _items_path(repo_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps([asdict(it) for it in items]), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        logger.warning("vector_index.persist_failed", repo_id=repo_id, error=str(exc))


def _load_items(repo_id: str) -> list[EmbeddingItem] | None:
    path = _items_path(repo_id)
    if not path.is_file():
        return None
    try:
        return [EmbeddingItem(**d) for d in json.loads(path.read_text(encoding="utf-8"))]
    except (OSError, ValueError, TypeError) as exc:
        logger.warning("vector_index.load_failed", repo_id=repo_id, error=str(exc))
        return None


def set_store(repo_id: str, store: VectorStore, items: list[EmbeddingItem] | None = None) -> None:
    with _lock:
        _stores[repo_id] = store
    if items is not None:
        _persist_items(repo_id, items)


def get_store(repo_id: str) -> VectorStore | None:
    with _lock:
        store = _stores.get(repo_id)
        if store is not None:
            return store
        items = _load_items(repo_id)
        if items is None:
            return None
        store = TfidfFaissStore()
        store.build(items)
        _stores[repo_id] = store
        logger.info("vector_index.restored", repo_id=repo_id, items=len(items))
        return store


def new_store() -> VectorStore:
    return TfidfFaissStore()
