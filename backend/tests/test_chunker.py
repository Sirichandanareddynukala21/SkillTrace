"""Chunk boundaries, names and fallbacks."""
import uuid

from app.services.chunker import chunk_file
from app.services.ingestion import chunk_id
from tests.conftest import SAMPLE


def _by_name(chunks):  # type: ignore[no-untyped-def]
    return {c.symbol_name: c for c in chunks if c.symbol_name}


def test_python_functions_methods_and_lines() -> None:
    chunks = chunk_file("auth.py", str(SAMPLE["auth.py"]), "python")
    named = _by_name(chunks)
    assert set(named) == {"hash_password", "verify_password", "TokenService.issue", "TokenService.decode"}
    verify = named["verify_password"]
    assert (verify.start_line, verify.end_line, verify.chunk_type) == (11, 13, "function")
    assert verify.content.startswith("def verify_password") and verify.content.endswith("checkpw(candidate, hashed)")
    # A decorated method's chunk starts at the decorator.
    assert named["TokenService.decode"].content.startswith("    @staticmethod")
    # Imports are kept as a module chunk; nothing overlaps.
    assert any(c.chunk_type == "module" and "import bcrypt" in c.content for c in chunks)
    spans = sorted((c.start_line, c.end_line) for c in chunks)
    assert all(a[1] < b[0] for a, b in zip(spans, spans[1:]))


def test_javascript_arrow_functions_and_classes() -> None:
    named = _by_name(chunk_file("web/cart.js", str(SAMPLE["web/cart.js"]), "javascript"))
    assert {"addToCart", "cartTotal", "Cart.constructor", "Cart.clear"} <= set(named)
    assert (named["addToCart"].start_line, named["addToCart"].end_line) == (1, 4)


def test_java_and_typescript() -> None:
    java = "package shop;\n\npublic class Order {\n    private int total;\n\n    public int getTotal() {\n" \
           "        int t = total;\n        return t;\n    }\n}\n"
    assert _by_name(chunk_file("Order.java", java, "java"))["Order.getTotal"].start_line == 6
    ts = "export interface Item { price: number }\n\nexport function price(item: Item): number {\n" \
         "  const p = item.price;\n  return p;\n}\n"
    assert _by_name(chunk_file("item.ts", ts, "typescript"))["price"].end_line == 6


def test_class_without_methods_is_one_chunk() -> None:
    code = "class Point:\n    x: int = 0\n    y: int = 0\n    z: int = 0\n"
    chunks = chunk_file("p.py", code, "python")
    assert [(c.symbol_name, c.chunk_type) for c in chunks] == [("Point", "class")]


def test_unsupported_language_falls_back_to_overlapping_windows() -> None:
    text = "\n".join(f"line {n}" for n in range(1, 131))
    chunks = chunk_file("big.xyz", text, "xyz")
    assert [(c.start_line, c.end_line) for c in chunks] == [(1, 60), (51, 110), (101, 130)]
    assert all(c.chunk_type == "fallback" and c.symbol_name is None for c in chunks)
    assert chunks[1].content.splitlines()[0] == "line 51"


def test_broken_code_and_tiny_files_do_not_fail() -> None:
    broken = "def oops(:\n    return ((\nclass ???\nx = = 1\n"
    assert chunk_file("bad.py", broken, "python")  # still indexed, as module text
    assert chunk_file("tiny.py", "x = 1\n", "python") == []  # under 3 lines: nothing worth citing


def test_markdown_and_config() -> None:
    docs = chunk_file("README.md", str(SAMPLE["README.md"]), "markdown")
    assert [(c.symbol_name, c.chunk_type, c.start_line) for c in docs] == [
        ("Shop", "documentation", 1), ("Setup", "documentation", 6)]
    config = chunk_file("app.yaml", "a: 1\nb: 2\nc: 3\n", "config")
    assert config[0].chunk_type == "configuration"


def test_chunk_ids_are_stable_and_scoped() -> None:
    chunk = chunk_file("auth.py", str(SAMPLE["auth.py"]), "python")[0]
    repo = uuid.uuid4()
    assert chunk_id(repo, "abc", chunk) == chunk_id(repo, "abc", chunk)
    assert chunk_id(repo, "abc", chunk) != chunk_id(repo, "def", chunk)  # another commit
    assert chunk_id(repo, "abc", chunk) != chunk_id(uuid.uuid4(), "abc", chunk)  # another repository
