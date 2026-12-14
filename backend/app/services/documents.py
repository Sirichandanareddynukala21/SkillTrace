"""Uploaded documents (resumes, job descriptions): check the file, then read its text. No LLM involved."""
import hashlib
import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import PurePath
from xml.etree import ElementTree

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.core.config import get_settings
from app.core.errors import AppError

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TYPES = {".pdf": PDF, ".docx": DOCX}
_UNSPECIFIED = {"", "application/octet-stream"}  # what a browser sends when it does not know the type
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MAX_DOCX_XML_BYTES = 20 * 1024 * 1024  # unpacked size of one part; guards against zip bombs


class DocumentError(AppError):
    status = 422
    code = "invalid_document"


@dataclass
class Document:
    filename: str  # display name only, stripped of any path
    extension: str
    content_type: str
    size_bytes: int
    sha256: str
    text: str
    data: bytes  # the original, unchanged
    links: list[str]  # hyperlink targets found in the document


def safe_filename(name: str) -> str:
    """The last path component, without control characters. Used for display and downloads, never for storage."""
    name = PurePath(name.replace("\\", "/")).name
    return re.sub(r"[\x00-\x1f\x7f\"]", "", name).strip()[:255]


def _pdf(data: bytes) -> tuple[str, list[str]]:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise DocumentError("This PDF is password-protected. Upload a copy without a password.")
        links = [str(note.get_object().get("/A", {}).get("/URI", ""))
                 for page in reader.pages for note in page.get("/Annots") or []]
        return "\n\n".join((page.extract_text() or "").strip() for page in reader.pages), [u for u in links if u]
    except DocumentError:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, IndexError, RecursionError, OSError) as failure:
        raise DocumentError("This PDF could not be read. It may be damaged; export it again and upload the new copy.",
                            diagnostics={"error": type(failure).__name__}) from None


def _docx(data: bytes) -> tuple[str, list[str]]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = set(archive.namelist())
            if "word/document.xml" not in names:
                raise DocumentError("This file is not a Word document (.docx). Save it as .docx or PDF and upload again.")
            # Headers first: resumes often keep the name and contact details there.
            parts = sorted(n for n in names if re.fullmatch(r"word/header\d*\.xml", n)) + ["word/document.xml"]
            paragraphs: list[str] = []
            for part in parts:
                if archive.getinfo(part).file_size > MAX_DOCX_XML_BYTES:
                    raise DocumentError("This Word document is too large to read.")
                xml = archive.read(part)
                if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:  # never present in a real .docx
                    raise DocumentError("This Word document could not be read.")
                for paragraph in ElementTree.fromstring(xml).iter(f"{_W}p"):
                    pieces = [("\t" if node.tag == f"{_W}tab" else "\n" if node.tag == f"{_W}br" else node.text or "")
                              for node in paragraph.iter() if node.tag in (f"{_W}t", f"{_W}tab", f"{_W}br")]
                    paragraphs.append("".join(pieces))
            links: list[str] = []
            if "word/_rels/document.xml.rels" in names:
                relations = ElementTree.fromstring(archive.read("word/_rels/document.xml.rels"))
                links = [r.get("Target", "") for r in relations if r.get("TargetMode") == "External"]
            return "\n".join(paragraphs), links
    except DocumentError:
        raise
    except (zipfile.BadZipFile, ElementTree.ParseError, KeyError, OSError, RuntimeError) as failure:
        raise DocumentError("This Word document could not be read. It may be damaged; save it again and upload the new copy.",
                            diagnostics={"error": type(failure).__name__}) from None


def read_document(data: bytes, filename: str, content_type: str | None) -> Document:
    """Validate an upload and extract its text. Raises DocumentError; never returns an empty document."""
    limit = get_settings().max_upload_mb
    name = safe_filename(filename)
    extension = PurePath(name).suffix.lower()
    if extension not in TYPES:
        raise DocumentError("Only PDF and Word (.docx) files can be uploaded.")
    declared = (content_type or "").split(";")[0].strip().lower()
    if declared not in _UNSPECIFIED and declared != TYPES[extension]:
        raise DocumentError(f"This file's type does not match its name ({extension}). Upload a real PDF or .docx file.")
    if not data:
        raise DocumentError("This file is empty.")
    if len(data) > limit * 1024 * 1024:
        raise DocumentError(f"This file is larger than {limit} MB. Upload a smaller one.")
    looks_right = data.startswith(b"%PDF-") if extension == ".pdf" else data.startswith(b"PK\x03\x04")
    if not looks_right:
        raise DocumentError(f"This file is not a real {'PDF' if extension == '.pdf' else 'Word (.docx)'} document.")
    text, links = _pdf(data) if extension == ".pdf" else _docx(data)
    text = text.replace("\x00", "")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        raise DocumentError("No text could be read from this file. If it is a scan or an image, upload a version "
                            "with selectable text.")
    return Document(name, extension, TYPES[extension], len(data), hashlib.sha256(data).hexdigest(), text, data, links)
