"""The demo seed only ever writes to a database named as a demo one, and gives its assessment a real owner."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from backend.app.db import models as m
from backend.app.db.session import new_session, set_engine
from backend.scripts import demo_seed
from backend.tests.auth_helpers import sign_in, user_id


@pytest.mark.parametrize("url,ok", [
    ("sqlite:///./snaptix_dev.db", False), ("sqlite:///./demo.db", True), ("sqlite:////tmp/x/Demo_For_Class.db", True),
    ("sqlite:///./demo/real.db", False),  # the folder's name does not count
    ("postgresql+psycopg://u:p@localhost:5432/snaptix", False), ("postgresql+psycopg://u:p@localhost:5432/snaptix_demo", True),
])
def test_only_demo_databases_are_accepted(url, ok):
    assert demo_seed.is_demo_database(make_url(url)) is ok


def test_it_refuses_a_real_database_and_writes_nothing(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'snaptix_dev.db'}")
    set_engine(engine)
    assert demo_seed.main(["--out", str(tmp_path / "assets")]) == 2
    assert not (tmp_path / "assets").exists()
    assert not (tmp_path / "snaptix_dev.db").exists() or (tmp_path / "snaptix_dev.db").stat().st_size == 0


def test_the_demo_assessment_belongs_to_the_named_faculty_account(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "demo_store"))
    engine = create_engine(f"sqlite:///{tmp_path / 'demo.db'}", connect_args={"check_same_thread": False})
    set_engine(engine)
    m.Base.metadata.create_all(engine)
    prof = sign_in("faculty", email="prof@example.test")
    assert demo_seed.main(["--out", str(tmp_path / "assets"), "--owner", "Prof@Example.test"]) == 0
    assert demo_seed.main(["--out", str(tmp_path / "assets"), "--owner", "prof@example.test"]) == 0  # re-run is safe
    with new_session() as db:
        (a,) = db.query(m.Assessment).filter_by(is_demo=True).all()
        (member,) = db.query(m.AssessmentMember).filter_by(assessment_id=a.id).all()
        assert (member.user_id, member.role) == (user_id(prof), "owner")
    assert (tmp_path / "assets" / "demo_answer_sheet.png").exists()
    assert (tmp_path / "assets" / "demo_rubric.txt").read_text().startswith("Q1(a)")
    assert demo_seed.main(["--out", str(tmp_path / "assets"), "--owner", "nobody@example.test"]) == 2


@pytest.mark.parametrize("folder,ok", [("storage", False), ("demo_storage", True), ("Demo-Files", True), ("uploads", False)])
def test_only_demo_storage_folders_are_accepted(tmp_path, folder, ok):
    assert demo_seed.is_demo_storage(tmp_path / folder) is ok


def test_a_demo_database_with_the_real_storage_folder_is_refused(tmp_path, monkeypatch):
    """What once put four demo files into the real storage/: a demo database, but STORAGE_DIR left at ./storage."""
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    engine = create_engine(f"sqlite:///{tmp_path / 'demo.db'}", connect_args={"check_same_thread": False})
    set_engine(engine)
    m.Base.metadata.create_all(engine)
    sign_in("faculty", email="prof@example.test")
    assert demo_seed.main(["--out", str(tmp_path / "assets"), "--owner", "prof@example.test"]) == 2
    assert not (tmp_path / "storage").exists()
    with new_session() as db:
        assert db.query(m.Assessment).count() == 0
