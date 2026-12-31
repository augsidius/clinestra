# Quickstart

Requires Python 3.10 or later.

## 1. Install

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install clinestra
clinestra demo
```

SQLite needs nothing else. For another database, install its driver:

| Command | Adds |
|---|---|
| `pip install "clinestra[postgres]"` | Postgres |
| `pip install "clinestra[mysql]"` | MySQL 8 and MariaDB 10.6+ |

## 2. Record a visit

```python
from clinestra import Actor, Harness, SQLiteStore

h = Harness(store=SQLiteStore("care.db"))
dr = Actor(id="dr_rao", site="clinic_1", role="clinician")

p = h.create(dr, "patient", {"name": "Asha K", "country": "IN", "gender": "female", "age_years": 34})
h.create(dr, "encounter", {"patient_id": p.id, "definition_key": "opd_visit"})
page = h.list(dr, "note_page", p.id)[0]
h.update(dr, "note_page", page.id, {"blocks": {"chief_complaint": "Headache", "bp_systolic": 150,
                                               "bp_diastolic": 96, "assessment_plan": "Start plan"}})
h.transition(dr, "note_page", page.id, "finalized")

print([(o.code, o.value) for o in h.list(dr, "observation", p.id)])
print(h.verify_timeline(dr, p.id)["valid"])
```

Your application decides who the `Actor` is. The harness decides what that actor may do. Finalizing the page wrote its coded fields as observations, and the timeline holds every step.

## Next

- [How it works](how_it_works.md)
- [Concepts](concepts.md)
- [Safety rules](safety_rules.md)
- [Longitudinal care](longitudinal_care.md)
- [Packs](packs.md)
- [Agent tools](tools.md)
- [CLI](cli.md)
- To serve this over HTTP, fork [clinestra-platform](https://github.com/augsidius/clinestra-platform/blob/main/docs/quickstart.md)
