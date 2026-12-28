"""Programmes and the attainment of their POs and PSOs over the caller's own course plans.

Faculty session accounts only. A programme is its owner's alone: everyone else gets 404. See services/programmes.py."""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from backend.app.api import access
from backend.app.api.access import Caller
from backend.app.api.analytics import _change, _wrap
from backend.app.db.session import get_db
from backend.app.schemas.request_body import RequestBody
from backend.app.services import programme_attainment, programmes, report_csv

router = APIRouter(tags=["Analytics"])


class ProgrammeIn(RequestBody):
    institution: str
    department: str
    name: str


class ProgrammePatch(RequestBody):
    """Fields left out are unchanged; the defaults are never used (exclude_unset)."""
    institution: str = ""
    department: str = ""
    name: str = ""


def _view(db: Session, programme) -> dict:
    return programmes.view(programme, programmes.count_plans(db, programme.id))


@router.get("/programmes")
def list_programmes(db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    return {"programmes": programmes.mine(db, who.user.id)}


@router.post("/programmes", status_code=201)
def create_programme(body: ProgrammeIn, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    return _change(db, programmes.create, who.actor, body.model_dump(), view=_view)


@router.patch("/programmes/{programme_id}")
def change_programme(programme_id: str, body: ProgrammePatch, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    return _change(db, programmes.change, programme_id, who.actor, body.model_dump(exclude_unset=True), view=_view)


@router.delete("/programmes/{programme_id}")
def delete_programme(programme_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    return _change(db, programmes.delete, programme_id, who.actor, view=lambda _db, _programme: {"deleted": True})


@router.get("/programmes/{programme_id}/attainment")
def get_attainment(programme_id: str, academic_year: Optional[str] = Query(None, max_length=100), semester: Optional[str] = Query(None, max_length=100),
                   db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """Over the caller's own plans of the programme. Nobody sees a programme across several faculty members."""
    return programme_attainment.of_programme(db, _wrap(programmes.owned, db, programme_id, who.user.id), academic_year, semester)


@router.get("/programmes/{programme_id}/export")
def export_attainment(programme_id: str, academic_year: Optional[str] = Query(None, max_length=100), semester: Optional[str] = Query(None, max_length=100),
                      db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """The same figures as a CSV file. That it was made is recorded."""
    programme = _wrap(programmes.owned, db, programme_id, who.user.id)
    name, content = report_csv.export_programme(db, programme, academic_year, semester, who.actor, datetime.now(timezone.utc))
    db.commit()
    return Response(content, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": report_csv.content_disposition(name)})
