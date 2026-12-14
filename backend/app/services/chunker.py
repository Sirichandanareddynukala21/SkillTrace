"""Split a source file into chunks along functions and classes, with line windows as the fallback."""
import re
from dataclasses import dataclass

from tree_sitter import Node
from tree_sitter_language_pack import get_parser

# Recorded with every chunk. Bump when chunk boundaries change, so old indexes are not reused.
CHUNKER_VERSION = "ts-1"

WINDOW, OVERLAP, MIN_LINES, MAX_SYMBOL_LINES = 60, 10, 3, 120
PARSED = {"python", "javascript", "typescript", "tsx", "java"}
_FUNC = {"function_definition", "function_declaration", "generator_function_declaration", "method_definition",
         "method_declaration", "constructor_declaration"}
_CLASS = {"class_definition", "class_declaration", "abstract_class_declaration", "interface_declaration",
          "enum_declaration", "record_declaration"}
_WRAPPER = {"decorated_definition", "export_statement"}
_VARIABLE = {"lexical_declaration", "variable_declaration"}  # const f = () => {}
_FUNC_VALUE = {"arrow_function", "function_expression", "function"}
_HEADING = re.compile(r"^#{1,6}\s+(.*)")


@dataclass(frozen=True)
class Chunk:
    file_path: str
    start_line: int  # 1-based, inclusive
    end_line: int
    symbol_name: str | None
    chunk_type: str  # function | class | module | documentation | configuration | fallback
    language: str
    content: str


def chunk_file(path: str, text: str, language: str) -> list[Chunk]:
    """Chunk one file. Never raises for odd input: unparseable code falls back to line windows."""
    lines = text.splitlines()
    spans: list[tuple[int, int, str | None, str]]
    if language == "markdown":
        spans = _markdown(lines)
    elif language in PARSED:
        spans = _code(text, lines, language)
    else:
        kind = "configuration" if language == "config" else "fallback"
        spans = [(start, end, None, kind) for start, end in _windows(1, len(lines), OVERLAP)]
    chunks = [
        Chunk(path, start, end, name, kind, language, "\n".join(lines[start - 1:end]))
        for start, end, name, kind in sorted(spans)
    ]
    return [c for c in chunks if sum(1 for line in c.content.splitlines() if line.strip()) >= MIN_LINES]


def _windows(start: int, end: int, overlap: int) -> list[tuple[int, int]]:
    """Line windows covering start..end."""
    out = []
    while start <= end:
        out.append((start, min(start + WINDOW - 1, end)))
        if start + WINDOW > end:
            break
        start += WINDOW - overlap
    return out


def _markdown(lines: list[str]) -> list[tuple[int, int, str | None, str]]:
    """One chunk per heading section."""
    starts: list[tuple[int, str | None]] = [(1, None)]
    in_fence = False
    for number, line in enumerate(lines, 1):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        match = None if in_fence else _HEADING.match(line)
        if match and number > 1:
            starts.append((number, match.group(1).strip()))
        elif match:
            starts[0] = (1, match.group(1).strip())
    ends = [s - 1 for s, _ in starts[1:]] + [len(lines)]
    return [(s, e, name, "documentation") for (s, name), end in zip(starts, ends) for s, e in _windows(s, end, 0)]


def _code(text: str, lines: list[str], language: str) -> list[tuple[int, int, str | None, str]]:
    """Functions and classes from the syntax tree; whatever is left over becomes module chunks."""
    defs: list[tuple[int, int, str | None, str]] = []
    try:
        _definitions(get_parser(language).parse(text.encode()).root_node, "", defs)  # type: ignore[arg-type]
    except Exception:  # noqa: BLE001 - a parser failure must not fail the file; windows still index it
        defs = []
    spans: list[tuple[int, int, str | None, str]] = []
    covered = [False] * (len(lines) + 2)
    for start, end, name, kind in defs:
        if end - start + 1 < MIN_LINES:
            continue  # too small to stand alone; stays in the surrounding module chunk
        pieces = [(start, end)] if end - start < MAX_SYMBOL_LINES else _windows(start, end, 0)
        spans += [(s, e, name, kind) for s, e in pieces]
        covered[start:end + 1] = [True] * (end - start + 1)
    # Lines outside every definition: imports, constants, top-level script code.
    run_start = None
    for number in range(1, len(lines) + 2):
        free = number <= len(lines) and not covered[number]
        if free and run_start is None:
            run_start = number
        elif not free and run_start is not None:
            spans += [(s, e, None, "module") for s, e in _windows(run_start, number - 1, 0)]
            run_start = None
    return spans


def _definitions(node: Node, prefix: str, out: list[tuple[int, int, str | None, str]]) -> None:
    """Collect top-level functions, and methods inside classes. A class with no methods is one chunk."""
    for outer in node.named_children:
        inner = outer
        if outer.type in _WRAPPER:
            inner = next((c for c in outer.named_children if c.type in _FUNC | _CLASS | _VARIABLE), None)
            if inner is None:
                continue
        name_node = inner.child_by_field_name("name")
        kind = "function"
        if inner.type in _VARIABLE:
            declarator = next((c for c in inner.named_children if c.type == "variable_declarator"), None)
            value = declarator.child_by_field_name("value") if declarator else None
            if declarator is None or value is None or value.type not in _FUNC_VALUE:
                continue
            name_node = declarator.child_by_field_name("name")
        elif inner.type in _CLASS:
            kind = "class"
        elif inner.type not in _FUNC:
            continue
        if name_node is None or name_node.text is None:
            continue
        name = prefix + name_node.text.decode()
        if kind == "class":
            body, before = inner.child_by_field_name("body"), len(out)
            if body is not None:
                _definitions(body, f"{name}.", out)
            if len(out) > before:
                continue  # its methods are the chunks; emitting the class too would duplicate them
        out.append((outer.start_point[0] + 1, outer.end_point[0] + 1, name, kind))
