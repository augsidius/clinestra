"""The audit trail under simultaneous writers, interrupted writes and records altered behind the harness's back.

Runs on every store. PostgreSQL and MySQL run only when CLINESTRA_TEST_POSTGRES_URL and
CLINESTRA_TEST_MYSQL_URL are set.
"""
import os
import threading
from datetime import datetime, timezone

import pytest

import clinestra.audit as audit
from clinestra import Actor, Harness, InvariantViolation
from clinestra.storage import MemoryStore, MySQLStore, PostgresStore, SQLiteStore

PG = os.environ.get("CLINESTRA_TEST_POSTGRES_URL")
DR = Actor(id="dr", site="s", role="clinician")
ADMIN = Actor(id="boss", site="s", role="admin")
PATIENT = {"name": "Asha", "country": "IN", "gender": "female", "age_years": 40}


@pytest.fixture(params=["memory", "sqlite", "postgres", "mysql"])
def open_store(request, tmp_path):
    """A function that opens the same database again, as a second server process would."""
    if request.param == "memory":
        shared = MemoryStore()
        yield lambda: shared
        return
    if request.param == "sqlite":
        yield lambda: SQLiteStore(str(tmp_path / "t.db"))
        return
    if request.param == "mysql":
        url = os.environ.get("CLINESTRA_TEST_MYSQL_URL")
        if not url:
            pytest.skip("CLINESTRA_TEST_MYSQL_URL is not set")
        stores = [MySQLStore(url)]
        stores[0]._run("DELETE FROM docs")

        def another():
            stores.append(MySQLStore(url))
            return stores[-1]
        yield another
        for s in stores:
            s.close()
        return
    if not PG:
        pytest.skip("CLINESTRA_TEST_POSTGRES_URL is not set")
    import psycopg
    with psycopg.connect(PG, autocommit=True) as c:
        c.execute("DROP TABLE IF EXISTS docs")
    opened = []

    def make():
        opened.append(PostgresStore(PG))
        return opened[-1]
    yield make
    for s in opened:
        s.close()


def start(store):
    h = Harness(store=store)
    return h, h.create(DR, "patient", PATIENT)


def bp(h, p, value=150):
    return h.create(DR, "observation", {"patient_id": p.id, "code": "sbp", "value": value})


def tamper(h, kind, id, **changes):
    h.store.put(kind, {**h.store.get(kind, id, "s"), **changes})


def problems(h, p):
    r = h.verify_timeline(DR, p.id)
    assert r["valid"] is (not r["records"] and r["broken_at"] is None)
    return {(x["kind"], x["id"]): x["problem"] for x in r["records"]}


# ── simultaneous writers ──
def in_threads(*jobs):
    errors = []

    def run(job):
        try:
            job()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
    threads = [threading.Thread(target=run, args=(j,)) for j in jobs]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert not errors


@pytest.mark.parametrize("shared", [True, False])
def test_simultaneous_writers_keep_one_chain(open_store, shared):
    a, p = start(open_store())
    b = a if shared else Harness(store=open_store())
    before = len(a.timeline(DR, p.id))
    in_threads(*[lambda h=h: [bp(h, p, i) for i in range(12)] for h in (a, b, a, b)])
    assert a.verify_timeline(DR, p.id)["valid"]
    assert len(a.timeline(DR, p.id)) == before + 48


def test_simultaneous_edits_are_not_lost(open_store):
    a, p = start(open_store())
    b = Harness(store=open_store())
    c = a.create(DR, "conversation", {"patient_id": p.id})
    in_threads(*[lambda h=h: [h.add_turn(DR, c.id, "hello") for _ in range(10)] for h in (a, b)])
    assert len(a.get(DR, "conversation", c.id).turns) == 20
    assert a.verify_timeline(DR, p.id)["valid"]


def test_chain_order_does_not_depend_on_the_clock(open_store, monkeypatch):
    h, p = start(open_store())
    real = audit.make_entry

    def behind(*a, **k):  # another server whose clock runs years slow
        return real(*a, **k, now=datetime(2001, 1, 1, tzinfo=timezone.utc))
    monkeypatch.setattr("clinestra.harness.make_entry", behind)
    bp(h, p)
    monkeypatch.undo()
    bp(h, p)
    assert h.verify_timeline(DR, p.id)["valid"]


# ── interrupted writes ──
def test_a_save_without_its_history_is_undone(open_store, monkeypatch):
    store = open_store()
    h, p = start(store)
    put, seen = store.put, len(h.timeline(DR, p.id))

    def failing(kind, doc):
        if kind == "timeline":
            raise OSError("power cut")
        put(kind, doc)
    monkeypatch.setattr(store, "put", failing)
    for write in (lambda: h.create(DR, "condition", {"patient_id": p.id, "code": "htn"}),
                  lambda: h.update(DR, "patient", p.id, {"name": "Changed"})):
        with pytest.raises(OSError):
            write()
    monkeypatch.undo()
    assert h.list(DR, "condition", p.id) == []
    assert h.get(DR, "patient", p.id).name == "Asha"
    assert len(h.timeline(DR, p.id)) == seen and h.verify_timeline(DR, p.id)["valid"]
    bp(h, p)  # the store is still usable
    assert h.verify_timeline(DR, p.id)["valid"]


def test_a_failure_in_a_consequence_undoes_the_whole_step(open_store, monkeypatch):
    h, p = start(open_store())
    monkeypatch.setattr(h, "_react", lambda *a, **k: (_ for _ in ()).throw(OSError("boom")))
    with pytest.raises(OSError):
        h.create(DR, "careplan", {"patient_id": p.id, "definition_key": "hypertension_basic"})
    monkeypatch.undo()
    assert h.list(DR, "careplan", p.id) == [] and h.list(DR, "care_action", p.id) == []


def test_a_caught_inner_failure_undoes_only_itself(open_store):
    store = open_store()
    doc = {"site": "s", "patient_id": "p", "created_at": "1"}
    with store.transaction("s"):
        store.put("x", {**doc, "id": "outer"})
        with pytest.raises(ValueError):
            with store.transaction("s"):
                store.put("x", {**doc, "id": "inner"})
                store.put("x", {**doc, "id": "outer", "changed": True})
                raise ValueError
        store.put("x", {**doc, "id": "after"})
    rows = store.list("x", "s")
    assert {r["id"] for r in rows} == {"outer", "after"} and not any(r.get("changed") for r in rows)


# ── records altered outside the harness ──
def test_an_altered_record_is_reported(open_store):
    h, p = start(open_store())
    o = bp(h, p)
    assert problems(h, p) == {}
    tamper(h, "observation", o.id, value=110)
    assert problems(h, p) == {("observation", o.id): "altered"}


def test_a_later_genuine_change_does_not_hide_an_alteration(open_store):
    h, p = start(open_store())
    tamper(h, "patient", p.id, name="Someone else")
    h.update(DR, "patient", p.id, {"country": "NP"})
    assert problems(h, p) == {("patient", p.id): "altered"}


def test_sharing_a_document_does_not_hide_an_alteration(open_store):
    h, p = start(open_store())
    d = h.create(DR, "clinical_document", {"patient_id": p.id, "title": "Letter", "doc_type": "report",
                                           "shareable_with_patient": True})
    h.transition(DR, "clinical_document", d.id, "ready")
    c = h.create(DR, "consent", {"patient_id": p.id, "consent_scope": "data_sharing"})
    h.transition(DR, "consent", c.id, "granted", "ok")
    tamper(h, "clinical_document", d.id, title="Forged")
    h.share_document(DR, d.id)
    assert problems(h, p) == {("clinical_document", d.id): "altered"}


def test_missing_and_unlogged_records_are_reported(open_store):
    h, p = start(open_store())
    gone, copied = bp(h, p), bp(h, p)
    planted = {**h.store.get("observation", copied.id, "s"), "id": "obs_planted"}
    h.store.delete("observation", gone.id, "s")
    h.store.put("observation", planted)
    assert problems(h, p) == {("observation", gone.id): "missing", ("observation", "obs_planted"): "unlogged"}


def test_removing_the_latest_history_is_reported(open_store):
    h, p = start(open_store())
    h.update(DR, "patient", p.id, {"name": "Renamed"})
    h.store.delete("timeline", h.timeline(DR, p.id)[-1]["id"], "s")
    assert problems(h, p) == {("patient", p.id): "altered"}


# ── no false alarms ──
def test_every_kind_of_write_leaves_a_valid_trail(open_store):
    h, p = start(open_store())
    child = h.create(DR, "patient", {**PATIENT, "name": "Child", "age_years": 5})
    h.create(DR, "relationship", {"patient_id": child.id, "related_patient_id": p.id, "relation": "mother",
                                  "is_guardian": True})
    h.create(DR, "assessment", {"patient_id": p.id, "definition_key": "bmi", "answers": {"weight": 58.0, "height": 160}})
    plan = h.create(DR, "careplan", {"patient_id": p.id, "definition_key": "hypertension_basic"})
    h.transition(DR, "careplan", plan.id, "active", "Agreed")
    action = h.create(DR, "care_action", {"patient_id": p.id, "title": "Take BP", "action_type": "self_care"})
    h.create(DR, "journal_entry", {"patient_id": p.id, "plugin_key": "vitals_log", "care_action_id": action.id, "data": {}})
    h.create(DR, "encounter", {"patient_id": p.id, "definition_key": "opd_visit"})
    t = h.create(DR, "task", {"patient_id": p.id, "title": "Call"})
    h.delete(DR, "task", t.id, "Not needed")
    h.reject_proposal(DR, h.propose(DR, "create", "condition", {"patient_id": p.id, "code": "x"}).id, "No")
    h.accept_proposal(DR, h.propose(DR, "create", "condition", {"patient_id": p.id, "code": "htn"}).id)
    for value in (1e16, 1e-7, 22.0, -0.0, 0.1 + 0.2, 12345678901234567890):
        bp(h, p, value)
    h.tick(DR)
    for who in (p, child):
        assert problems(h, who) == {}
        assert h.verify_timeline(DR, who.id)["unsealed"] == 0


def test_a_task_can_move_between_patients(open_store):
    h, a = start(open_store())
    b = h.create(DR, "patient", {**PATIENT, "name": "B"})
    t = h.create(DR, "task", {"patient_id": a.id, "title": "Call"})
    h.update(DR, "task", t.id, {"patient_id": b.id})
    h.update(DR, "task", t.id, {"title": "Call again"})
    assert problems(h, a) == {} and problems(h, b) == {}
    h.update(DR, "task", t.id, {"patient_id": a.id})
    assert problems(h, a) == {} and problems(h, b) == {}
    tamper(h, "task", t.id, patient_id=b.id)
    assert problems(h, a) == {("task", t.id): "missing"}


def test_history_from_before_record_hashes_still_verifies(open_store, monkeypatch):
    """0.3.0 entries had no seq or record hashes. They stay valid and are counted as unsealed until next written."""
    store = open_store()
    put, new = store.put, ("seq", "record_hash", "prev_record_hash")

    def old_style(kind, doc):
        if kind == "timeline":
            doc = {k: v for k, v in doc.items() if k not in new}
            prev = store.list("timeline", "s", doc["patient_id"])
            doc["prev_hash"] = prev[-1]["hash"] if prev else None
            doc["hash"] = audit._digest(doc)
        put(kind, doc)
    monkeypatch.setattr(store, "put", old_style)
    h, p = start(store)
    o = bp(h, p)
    monkeypatch.undo()
    first = h.verify_timeline(DR, p.id)
    assert first["valid"] and first["unsealed"] == 3  # patient, its health profile, the reading
    h.transition(DR, "observation", o.id, "amended", "Recheck")
    after = h.verify_timeline(DR, p.id)
    assert after["valid"] and after["unsealed"] == 2
    tamper(h, "observation", o.id, value=1)
    assert problems(h, p) == {("observation", o.id): "altered"}


def test_refused_changes_leave_nothing_behind(open_store):
    h, p = start(open_store())
    n = len(h.timeline(DR, p.id))
    with pytest.raises(InvariantViolation):
        h.transition(DR, "patient", p.id, "nonsense")
    assert len(h.timeline(DR, p.id)) == n and h.verify_timeline(DR, p.id)["valid"]


def test_a_store_without_transactions_still_works_but_warns():
    class Plain:
        def __init__(self):
            self._m = MemoryStore()
            self.put, self.get, self.list = self._m.put, self._m.get, self._m.list
    with pytest.warns(UserWarning, match="transaction"):
        h = Harness(store=Plain())
    p = h.create(DR, "patient", PATIENT)
    in_threads(*[lambda: [bp(h, p) for _ in range(10)] for _ in range(3)])
    assert h.verify_timeline(DR, p.id)["valid"]
