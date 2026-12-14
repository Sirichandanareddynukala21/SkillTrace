"""Finding titles in the catalogue."""
import unicodedata


def normalize_query(text: str) -> str:
    """Lower-case, strip accents and collapse spaces so 'Émile  ZOLA' matches 'emile zola'."""
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(plain.lower().split())


def search_catalog(catalog: list[dict], text: str, limit: int = 20) -> list[dict]:
    """Titles containing every word; titles that start with the text come first."""
    wanted = normalize_query(text)
    words = wanted.split()
    matches = [book for book in catalog if all(w in normalize_query(book["title"]) for w in words)]
    matches.sort(key=lambda book: (not normalize_query(book["title"]).startswith(wanted), book["title"]))
    return matches[:limit]
