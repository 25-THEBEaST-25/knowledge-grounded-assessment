"""Isolated local file-storage adapter. Only metadata/paths go in PostgreSQL."""
import os
import uuid
from pathlib import Path

from backend.app.services import photo_metadata


def root() -> Path:
    p = Path(os.getenv("STORAGE_DIR", "./storage")).resolve()
    p.mkdir(mode=0o700, parents=True, exist_ok=True)  # answer sheets: for this account of the computer only
    return p


def path_for(namespace: str, sha256: str, filename: str) -> str:
    """Where save() puts this file. Writes nothing."""
    safe = "".join(ch for ch in os.path.basename(filename) if ch.isalnum() or ch in "._-") or "file"
    safe = safe.encode()[-150:].decode(errors="ignore")  # file systems limit names to 255 bytes; keep the extension
    return str(Path(namespace) / f"{sha256[:16]}_{safe}")


def save(namespace: str, sha256: str, filename: str, content: bytes) -> str:
    """Call this last, once the database has accepted the rows: a refused upload then leaves no file behind. `sha256` is that
    of the file as uploaded; the stored one has no camera metadata."""
    rel = path_for(namespace, sha256, filename)
    restore(rel, content)
    return rel


def _resolve(rel_path: str) -> Path:
    full = (root() / rel_path).resolve()
    if root() not in full.parents:  # no path traversal out of the storage root
        raise ValueError("invalid storage path")
    return full


def read(rel_path: str) -> bytes:
    return _resolve(rel_path).read_bytes()


def exists(rel_path: str) -> bool:
    return _resolve(rel_path).is_file()


def restore(rel_path: str, content: bytes) -> None:
    """Write a file, or rewrite a lost one, at its recorded path. Written to a temp file and renamed into place
    (atomic), so a failure never leaves a partial file behind. Where and when a photo was taken is not stored."""
    content = photo_metadata.clean(content)
    full = _resolve(rel_path)
    full.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = full.with_name(f"{full.name}.{uuid.uuid4().hex}.tmp")  # its own: two uploads may write the same file
    try:
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(content)
        os.replace(tmp, full)
    finally:
        tmp.unlink(missing_ok=True)
