# Safety rules

The harness checks these rules on every call, whether it comes from Python, the HTTP API or an agent tool. A refused call changes nothing and raises an error.

| Rule | In practice |
|---|---|
| Only declared moves are allowed | A completed careplan can't become active again |
| Clinical changes need a clinician | Nurses, coordinators, reactions and agents can't diagnose, prescribe or order |
| Automation proposes | Clinical effects from reactions, cohort rules and agents wait as proposals |
| Agents need `ai` consent | Without it, an agent can't even read the patient's record |
| Gated states need a second person | Nobody approves their own request |
| History is kept | Signed pages take addenda. Stopped regimens stay stopped. Clinical data is marked `entered_in_error`, never deleted |
| Frozen records refuse edits | Finalized pages, published definitions, completed plans |
| Complete before final | A note page needs its required blocks, and an assessment needs every answer |
| Sharing needs consent | Releasing a document needs `data_sharing`. Guardians act only within their delegated scopes |
| Every write is recorded | A record and its history are saved together |
| Sites are isolated | Patient data is visible only within its site |
| Reactions are bounded | A chain stops at `max_reaction_depth`, 4 by default |

## Actors

Every call takes an `Actor`. Your application authenticates the person or program and builds it.

```python
from clinestra import Actor

clinician = Actor(id="dr_rao", site="clinic_1", role="clinician")
nurse = Actor(id="nurse_meena", site="clinic_1", role="nurse")
agent = Actor(id="copilot", site="clinic_1", role="clinician", actor_type="agent")
```

| Field | Values |
|---|---|
| `role` | `clinician`, `nurse`, `chw`, `coordinator`, `admin`, `clinical_lead`, `patient`, `system` |
| `actor_type` | `human` (default), `agent`, `system`, `device` |
| `site` | The tenant. It is never read from a record or a request body |
| `patient_id` | Required for the `patient` role: the person this actor is |
| `represents` | Other patients a guardian may act for |

Only a human with the `clinician` role makes clinical decisions. An agent with that role still proposes.

## Errors

| Error | HTTP | Raised when |
|---|---|---|
| `NotFound` | 404 | The record doesn't exist, or is in another site |
| `PermissionDenied` | 403 | The role or actor type may not do this, or consent is missing |
| `InvariantViolation` | 409 | A state or safety rule refused it |
| `Invalid` | 422 | The data is invalid or incomplete |

All four extend `ClinestraError`.

```python
from clinestra import Harness, PermissionDenied

h = Harness()
p = h.create(clinician, "patient", {"name": "Asha K", "country": "IN", "gender": "female", "age_years": 34})

try:
    h.create(nurse, "condition", {"patient_id": p.id, "code": "htn"})
except PermissionDenied as error:
    print(error)
```

## Proposals

A proposal holds a change until a clinician decides. The change is then made under the clinician's name.

```python
consent = h.create(clinician, "consent", {"patient_id": p.id, "consent_scope": "ai"})
h.transition(clinician, "consent", consent.id, "granted", "Signed at registration")

proposal = h.propose(agent, "create", "condition", {"patient_id": p.id, "code": "htn"}, rationale="BP 150/96 twice")
condition = h.accept_proposal(clinician, proposal.id, edits={"verification": "confirmed"})
```

`edits` changes the data before it is accepted. `h.reject_proposal(actor, id, reason)` closes it without a change.

## Approvals

Moving a record into a gated state returns an `approval` instead of the record. Someone else decides it with `h.decide_approval(actor, approval_id, approve=True)`. The [concept reference](concepts.md) lists the gated states, and a definition adds more with `approval_required_for`.

## Publishing clinical content

`cohort`, `protocol`, `regimen` and `reaction` definitions change care, so publishing one needs two things:

1. **Evidence.** `config.evidence` lists at least one item with an `id`, a `title` and a `source_type`.
2. **An independent review.** Someone other than the author approves it.

```python
admin = Actor(id="admin", site="clinic_1", role="admin")
lead = Actor(id="dr_iyer", site="clinic_1", role="clinical_lead")

d = h.create(admin, "definition", {
    "def_kind": "cohort", "key": "htn_followup", "name": "Hypertension follow-up",
    "config": {"rule": "cond_htn or obs_bp_systolic >= 140", "manual_only": False,
               "evidence": [{"id": "sop_12", "title": "Clinic hypertension SOP", "source_type": "local_sop"}]}})
h.review_definition(lead, d.id, "approve", review_ref="Clinical meeting, 14 March")
h.transition(admin, "definition", d.id, "published")
```

With `CLINESTRA_MODE=production`, the harness also refuses to create records from a definition that isn't approved, including definitions from packs.

## Audit trail

Every write is appended to the patient's hash-chained timeline.

```python
h.timeline(clinician, p.id)          # every event, oldest first
h.verify_timeline(clinician, p.id)   # {'valid': True, 'checked': ..., 'broken_at': None, 'records': [], 'unsealed': 0}
```

| Result | Meaning |
|---|---|
| `valid` | The history and the stored records agree |
| `broken_at` | The first history entry that doesn't fit the chain |
| `records` | Records that were `altered`, are `missing`, or were `unlogged` |
| `unsealed` | Records last written before 0.4.0. Their content can't be checked until they next change |

`clinestra audit verify --site clinic_1` checks a whole site. For what verification can't detect, see [Backups](deployment.md#backups).
