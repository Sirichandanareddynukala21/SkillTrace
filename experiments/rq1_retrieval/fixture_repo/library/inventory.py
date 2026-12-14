"""How many copies of each title are on the shelf."""


class OutOfStock(Exception):
    """Raised when every copy of a title is already lent out."""


class CopyTracker:
    """Counts shelf copies per title."""

    def __init__(self) -> None:
        self._on_shelf: dict[str, int] = {}

    def add_title(self, isbn: str, copies: int) -> None:
        current = self._on_shelf.get(isbn, 0)
        self._on_shelf[isbn] = current + copies

    def available_copies(self, isbn: str) -> int:
        on_shelf = self._on_shelf.get(isbn, 0)
        return on_shelf

    def reserve_copy(self, isbn: str) -> None:
        """Take one copy off the shelf, or fail if none are left."""
        if self._on_shelf.get(isbn, 0) < 1:
            raise OutOfStock(isbn)
        self._on_shelf[isbn] -= 1

    def release_copy(self, isbn: str) -> None:
        """Put one copy back on the shelf."""
        current = self._on_shelf.get(isbn, 0)
        self._on_shelf[isbn] = current + 1
