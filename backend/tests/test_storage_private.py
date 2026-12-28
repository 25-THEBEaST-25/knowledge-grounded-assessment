"""Stored answer sheets are private to the server's account of the computer."""
import os
import stat

import pytest

from backend.app.services import storage


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_a_stored_sheet_can_be_read_by_its_owner_only(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    old = os.umask(0)  # the most permissive setting a computer can have
    try:
        rel = storage.save("submissions/x", "a" * 64, "sheet.png", b"marks")
        storage.restore(rel, b"again")  # rewriting a lost file must not open it up either
    finally:
        os.umask(old)
    full = storage.root() / rel
    assert full.read_bytes() == b"again"
    assert stat.S_IMODE(full.stat().st_mode) == 0o600
    for folder in (storage.root(), full.parent):
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700, folder
