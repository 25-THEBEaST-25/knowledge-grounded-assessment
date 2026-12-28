"""Consensus judge: fixed rules that compare the separate AI readings of one answer. No model is asked, no marks are
calculated here, and it never picks or averages: readings that differ leave the marks to a person."""
from typing import Dict, List, Sequence, Set

from backend.app.services.assessment_engine import EvidenceItem


def differing_criteria(readings: Sequence[Sequence[EvidenceItem]]) -> List[str]:
    """The criteria without one and the same status in every reading. A reading that gives a criterion two statuses
    contradicts itself, so that criterion differs too, even if every reading does the same."""
    statuses: List[Dict[str, Set[str]]] = []
    for reading in readings:
        by_code: Dict[str, Set[str]] = {}
        for item in reading:
            by_code.setdefault(item.code, set()).add(item.status)
        statuses.append(by_code)
    return [code for code in sorted(set().union(*statuses))
            if len(set().union(*(s.get(code, {"NOT JUDGED"}) for s in statuses))) != 1]


def agreed_evidence(readings: Sequence[Sequence[EvidenceItem]]) -> List[EvidenceItem]:
    """For readings that agree: each criterion once, from the reading that was less sure. The status, and so the marks,
    are the same in all of them; only the confidence shown to the person who decides depends on this."""
    least_sure: Dict[str, EvidenceItem] = {}
    for item in (i for reading in readings for i in reading):
        if item.code not in least_sure or item.confidence < least_sure[item.code].confidence:
            least_sure[item.code] = item
    return list(least_sure.values())
