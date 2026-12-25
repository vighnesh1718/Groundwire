from pathlib import Path

from groundwire.indexing.store import TantivyIndexStore


class LocalSearchProvider:
    """Groundwire's own search implementation backed by its local Tantivy index."""

    name = "local"

    def __init__(self, index_path: str | Path = "data/index"):
        self.index_path = Path(index_path)
        self._index: TantivyIndexStore | None = None

    @property
    def index(self) -> TantivyIndexStore:
        if self._index is None:
            self._index = TantivyIndexStore(self.index_path)
        return self._index

    async def search(self, query: str, limit: int):
        return self.index.search(query, limit)

    @property
    def document_count(self) -> int:
        return self.index.document_count

    def stats(self) -> dict:
        return self.index.stats()
