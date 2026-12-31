# Clinical engine

`clinestra.engine` holds the calculations: scores, doses, schedules and trends. It is plain Python with no I/O and no model calls, so the same input always gives the same result.

## Kernels

A calculator is a kernel plus reference rows. The rows carry the clinical content, and the kernel never changes.

| Kernel | For | Reference rows |
|---|---|---|
| `weighted_point_sum` | Scored instruments such as PHQ-9 | Bands: `min`, `max`, `band_label` |
| `eval_reference_equation` | Equations such as BMI and eGFR | One row: `expression`, `coefficients`, `reference_range_low`, `reference_range_high` |
| `weight_banded_dose` | Doses by weight and renal function | `min_weight`, `max_weight`, `min_egfr`, `max_egfr`, `dose_mg`, `renal_band` |
| `logistic_risk` | Risk models | `intercept`, then `predictor` and `beta` per row |
| `exposure_integral` | Cumulative exposure, such as occupational dust | `agent`, `weight` |
| `boolean_gate` | Decision rules and triage | `gate_id`, `expression`, `verdict`, highest priority first |

```python
from clinestra.engine import run_kernel

run_kernel("weighted_point_sum", {"q1": 2, "q2": 3},
           [{"min": 0, "max": 4, "band_label": "low"}, {"min": 5, "max": 9, "band_label": "mild"}],
           {"max_score": 27})["band_label"]                                     # 'mild'

run_kernel("eval_reference_equation", {"weight": 58, "height": 160},
           [{"expression": "weight / (height / 100) ** 2",
             "reference_range_low": 18.5, "reference_range_high": 24.9}])["value"]   # 22.6562

run_kernel("boolean_gate", {"sbp": 190},
           [{"gate_id": "bp", "expression": "sbp >= 180", "verdict": "defer"}])["verdict"]   # 'defer'
```

These rows are illustrations, not clinical content.

## Run a calculator on a record

To keep the result on the patient's record, define the calculator as an [`assessment`](definitions.md#assessment) and create one. The harness scores the answers when the record is saved.

```python
from clinestra import Actor, Harness

h = Harness()
dr = Actor(id="dr_rao", site="clinic_1", role="clinician")
p = h.create(dr, "patient", {"name": "Asha K", "country": "IN", "gender": "female", "age_years": 34})

bmi = h.create(dr, "assessment", {"patient_id": p.id, "definition_key": "bmi",
                                  "answers": {"weight": 58, "height": 160}})
print(bmi.score)   # 22.6562
```

`h.run_calculator(actor, kernel, inputs, reference_rows, config)` runs a kernel without a record and returns a `usage_id` for your logs. In production mode, only an `admin` or `clinical_lead` can pass their own reference rows.

## Expressions

Equations, gates, cohort rules and reaction conditions use one sandboxed evaluator. Python's `eval` is never called.

| Allowed | |
|---|---|
| Operators | Arithmetic, comparisons, `and`, `or`, `not`, `x if test else y` |
| Functions | `abs`, `min`, `max`, `round`, `pow`, `sqrt`, `exp`, `log`, `log10`, `floor`, `ceil` |

Cohort rules and protocol criteria can read these facts about a patient:

| Name | Value |
|---|---|
| `age`, `gender`, `country`, `is_guardian` | From the patient record |
| `cond_<code>` | True if the condition is active or in remission |
| `state_<state>` | True if it is a current clinical state |
| `obs_<code>` | The latest numeric value |

In a code, `:` and `-` become `_`, so `loinc:8480-6` is `obs_loinc_8480_6`. `h.patient_facts(actor, patient_id)` shows the facts for one patient.

## Schedules

A schedule has `every_days`, `anchor`, `until` and `grace_days`. The engine marks each occurrence done, due, overdue or missed, and works out adherence.

```python
h.pending_actions(dr, p.id)            # what is waiting for this patient
```

`h.schedule_status(actor, care_action_id)` returns the detail for one care action.

## Trends

```python
from datetime import datetime, timedelta, timezone
from clinestra.engine import compute_trajectory

now = datetime.now(timezone.utc)
trend = compute_trajectory([{"at": now - timedelta(days=60), "value": 8.4}, {"at": now, "value": 7.1}],
                           comparator="<=", target=7)
print(trend["change_from_baseline"], trend["status"])   # -1.3 on_track
```

`h.evaluate_outcome(actor, outcome_id)` does this for an `outcome` record against its own target. It informs the clinician and never changes the outcome.
