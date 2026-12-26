"""
Timeline: an append-only, hash-chained record of everything done to a patient.

Each
entry stores a SHA-256 hash of its content plus the previous entry's hash, so
an edited or removed entry is detectable with :func:`verify_chain`.

An entry about a stored record also carries a hash of the record as it was just
before and just after the change, so :func:`verify_records` can tell when a
record was altered, removed or added without going through the harness.

What this cannot show: someone who can write to the database and rebuilds the
whole chain, hashes included. Detecting that needs a copy of the latest hash
kept somewhere they cannot reach.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple

from pydantic import BaseModel, Field

from .base import Actor, new_id, utcnow

__all__ = ["TimelineEntry", "make_entry", "in_order", "record_hash", "verify_chain", "verify_records"]


class TimelineEntry(BaseModel):
    id: str
    site: str
    patient_id: Optional[str]
    event: str = Field(..., description="What happened, e.g. 'cohort.assigned'")
    subject_kind: str
    subject_id: str
    actor_id: str
    actor_role: str
    actor_type: str
    data: Dict[str, Any] = {}
    created_at: datetime = Field(default_factory=utcnow)
    seq: Optional[int] = Field(None, description="Position in the chain. Entries written before 0.4.0 have none.")
    record_hash: Optional[str] = Field(None, description="Hash of the record after this change")
    prev_record_hash: Optional[str] = Field(None, description="Hash of the record found in the store just before it")
    prev_hash: Optional[str] = None
    hash: str = ""


def _digest(entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def _canonical(v: Any) -> Any:
    """The same value whichever store it came back from (PostgreSQL's JSONB returns 1e16 as a whole number)."""
    if isinstance(v, dict):
        return {k: _canonical(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_canonical(x) for x in v]
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if v != v or abs(v) >= 2 ** 53:  # NaN, or too large to hold exactly
            try:
                return repr(float(v))
            except OverflowError:
                return str(v)
        return int(v) if v == int(v) else v
    return v


def record_hash(doc: Optional[dict]) -> Optional[str]:
    """SHA-256 of a stored record, or ``None`` when there is no record."""
    if doc is None:
        return None
    plain = _canonical(json.loads(json.dumps(doc, default=str)))
    return hashlib.sha256(json.dumps(plain, sort_keys=True).encode()).hexdigest()


def make_entry(actor: Actor, patient_id: Optional[str], event: str, subject_kind: str, subject_id: str,
               data: Optional[dict], prev_hash: Optional[str], *, seq: Optional[int] = None,
               record_hash: Optional[str] = None, prev_record_hash: Optional[str] = None,
               now: Optional[datetime] = None) -> TimelineEntry:
    e = TimelineEntry(id=new_id("evt"), site=actor.site, patient_id=patient_id, event=event,
                      subject_kind=subject_kind, subject_id=subject_id, actor_id=actor.id,
                      actor_role=actor.role, actor_type=actor.actor_type, data=data or {}, prev_hash=prev_hash,
                      seq=seq, record_hash=record_hash, prev_record_hash=prev_record_hash, created_at=now or utcnow())
    d = json.loads(e.model_dump_json())
    e.hash = _digest(d)
    return e


def in_order(entries: Iterable[dict]) -> List[dict]:
    """Chain order. Entries without ``seq`` are older and keep the order given; clocks do not decide the rest."""
    return sorted(entries, key=lambda e: (e.get("seq") is not None, e.get("seq") or 0))


def verify_chain(entries: List[dict]) -> Dict[str, Any]:
    """Check a patient's timeline. Returns ``{"valid": bool, "checked": n, "broken_at": id|None}``."""
    prev = None
    for i, e in enumerate(in_order(entries)):
        if e.get("prev_hash") != prev or _digest(e) != e.get("hash"):
            return {"valid": False, "checked": i, "broken_at": e.get("id")}
        prev = e["hash"]
    return {"valid": True, "checked": len(entries), "broken_at": None}


MOVED = "moved_to_patient"  # the record left this patient's timeline; the new patient's timeline covers it from here


def verify_records(entries: List[dict], docs: Dict[Tuple[str, str], dict]) -> Dict[str, Any]:
    """Compare stored records with what the timeline says they contained.

    ``docs`` maps ``(kind, id)`` to every stored record of this patient. Returns ``{"records": [...], "unsealed": n}``:
    ``records`` lists each problem as ``{kind, id, problem, entry}``, where ``problem`` is ``altered`` (the content
    differs), ``missing`` (it is gone, or no longer this patient's) or ``unlogged`` (the timeline never mentions it). ``unsealed`` counts records last
    written before the timeline held content hashes: they cannot be checked until they next change.
    """
    last: Dict[Tuple[str, str], Tuple[Optional[str], str]] = {}  # latest content hash and entry of each record here
    bad: Dict[Tuple[str, str], Tuple[str, str]] = {}
    seen = set()
    for e in in_order(entries):
        key = (e["subject_kind"], e["subject_id"])
        seen.add(key)
        if e["event"].endswith("." + MOVED):
            last.pop(key, None)
            continue
        if not e.get("record_hash"):
            continue
        before = last.get(key)
        if before and before[0] != e.get("prev_record_hash"):
            bad.setdefault(key, ("altered", e["id"]))
        last[key] = (e["record_hash"], e["id"])
    for key, (expected, entry) in last.items():
        if key not in docs:
            bad.setdefault(key, ("missing", entry))
        elif record_hash(docs[key]) != expected:
            bad.setdefault(key, ("altered", entry))
    for key in docs:
        if key not in seen:
            bad[key] = ("unlogged", key[1])
    return {"records": [{"kind": k, "id": i, "problem": p, "entry": e} for (k, i), (p, e) in bad.items()],
            "unsealed": sum(1 for key in docs if key in seen and key not in last)}
