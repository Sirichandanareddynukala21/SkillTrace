"""Where uploaded originals live. Callers only see opaque keys, so this can move to object storage later."""
import uuid
from pathlib import Path

from app.core.config import get_settings


def _path(key: str) -> Path:
    root = get_settings().upload_root.resolve()
    path = (root / key).resolve()
    if not path.is_relative_to(root):
        raise ValueError("storage key escapes the upload root")
    return path


def save(kind: str, extension: str, data: bytes) -> str:
    """Store `data` under a generated name and return its key. The uploader's filename is never used."""
    key = f"{kind}/{uuid.uuid4().hex}{extension}"
    path = _path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return key


def read(key: str) -> bytes:
    return _path(key).read_bytes()


def delete(key: str) -> None:
    _path(key).unlink(missing_ok=True)
