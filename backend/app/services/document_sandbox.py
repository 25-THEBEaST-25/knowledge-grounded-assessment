"""Parse untrusted PDF and DOCX files in a child process with time and memory limits.

Limits on file size cannot bound the work: a PDF or DOCX of a few hundred kilobytes can keep a parser busy for minutes
or make it use gigabytes. In a child process such a file fails alone instead of stopping the API for everyone."""
import logging
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import List

logger = logging.getLogger(__name__)

TEXT_TIMEOUT_SECONDS = 30
RENDER_TIMEOUT_SECONDS = 120
PAGE_VIEW_TIMEOUT_SECONDS = 30  # someone is waiting for the page
MAX_MEMORY_MB = 2048
_WORKER = str(Path(__file__).with_name("document_worker.py"))
_REFUSED = 3  # document_worker's exit code when stderr holds a message for the user
_slots = threading.BoundedSemaphore(2)  # documents parsed at the same time


class DocumentTooComplexError(ValueError):
    pass


def run(operation: str, content: bytes, *args, timeout: int) -> bytes:
    """The worker's output. Raises DocumentTooComplexError at a limit and ValueError if the file cannot be read."""
    # The parser gets no keys or database URL. -I: it cannot import files from the working directory.
    env = {name: os.environ[name] for name in ("PATH", "SYSTEMROOT") if name in os.environ}
    command = [sys.executable, "-I", _WORKER, str(MAX_MEMORY_MB), str(timeout + 5), operation, *map(str, args)]
    with _slots:
        try:
            done = subprocess.run(command, input=content, capture_output=True, timeout=timeout, env=env)
        except subprocess.TimeoutExpired:
            logger.warning("%s stopped after %s seconds", operation, timeout)
            raise DocumentTooComplexError("This document is too complex to process.") from None
    if done.returncode == 0:
        return done.stdout
    message = done.stderr.decode(errors="replace")
    if done.returncode == _REFUSED:
        raise ValueError(message)
    logger.warning("%s failed with exit code %s: %s", operation, done.returncode, message[-500:])
    if done.returncode == 1:  # an ordinary Python exception: the file is damaged
        raise ValueError("Could not read this document.")
    raise DocumentTooComplexError("This document is too complex to process.")  # memory limit or parser crash


def frames(output: bytes) -> List[bytes]:
    """The worker's output for `pdf-pages` and `docx-parts`, taken apart."""
    found, at = [], 0
    while at < len(output):
        end = at + 8 + int.from_bytes(output[at:at + 8], "big")
        found.append(output[at + 8:end])
        at = end
    return found
