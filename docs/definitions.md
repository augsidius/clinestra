# Definitions

A definition is a versioned template for a record. There are 18 kinds. This page lists the `config` fields of each and is generated from the code. For one kind as JSON Schema, run `clinestra schema KIND`.

## Create and publish

```python
admin = Actor(id="admin", site="clinic_1", role="admin")
d = h.create(admin, "definition", {"def_kind": "task", "key": "task_bp_recheck", "name": "BP recheck",
                                   "config": {"title": "Recheck blood pressure"}})
h.transition(admin, "definition", d.id, "published")
```

- A published definition is frozen. To change it, create a new draft with the same `key`; it gets the next version.
- A record keeps the version it was made from.
- A site's own definition takes precedence over a pack definition with the same `key`.
- `cohort`, `protocol`, `regimen` and `reaction` need evidence and an independent approval first. See [Publishing clinical content](safety_rules.md#publishing-clinical-content).

Every config also accepts `defaults`, the fields copied into new records, and `approval_required_for`, extra states to gate.

## health_profile

Creates [`health_profile`](concepts.md#health_profile) records.

| Field | Type | Notes |
|---|---|---|
| `profile_type` | `general`, `condition`, `episode` | Default `general`. |
| `tags` | [ProfileTags](#profiletags) |  |
| `ttl_days` | integer | Short-lived profiles expire after this many days. |
| `auto_for_conditions` | list of text | Create this profile when one of these conditions is recorded. |

## cohort

Creates [`cohort_membership`](concepts.md#cohort_membership) records.

| Field | Type | Notes |
|---|---|---|
| `rule` | text | safe_eval expression over patient facts (age, gender, country, cond_&lt;code&gt;, state_&lt;state&gt;, obs_&lt;code&gt;). |
| `manual_only` | true/false | Set to false to let suggest_cohorts propose patients who match the rule. Default `true`. |
| `protocols` | list of text | Protocol keys surfaced to members. |
| `entry_actions` | list of [Effect](#effect) |  |
| `exit_actions` | list of [Effect](#effect) |  |

## careplan

Creates [`careplan`](concepts.md#careplan) records.

| Field | Type | Notes |
|---|---|---|
| `care_actions` | list of object |  |
| `tasks` | list of object |  |

## journal_plugin

Creates [`journal_entry`](concepts.md#journal_entry) records.

| Field | Type | Notes |
|---|---|---|
| `fields` | list of [JournalField](#journalfield) |  |

## note_page

Creates [`note_page`](concepts.md#note_page) records.

| Field | Type | Notes |
|---|---|---|
| `page_type` | `case_sheet`, `chart` | Default `case_sheet`. |
| `blocks` | list of [Block](#block) |  |
| `chart` | object | {component, query: {codes: [...]}, capture_blocks: [...]}. |
| `exports_to` | list of text | Clinical document definition keys. |

## encounter

Creates [`encounter`](concepts.md#encounter) records.

| Field | Type | Notes |
|---|---|---|
| `encounter_type` | text | Default `visit`. |
| `default_duration_min` | integer |  |
| `note_pages` | list of text | Note page definitions opened in the record by default. |
| `workflow` | text | Journey definition (association_type encounter) started with each encounter. |

## journey

Creates [`journey`](concepts.md#journey) records.

| Field | Type | Notes |
|---|---|---|
| `states` | list of text | **Required.** |
| `initial` | text | **Required.** |
| `transitions` | object of list of text | state -> allowed next states; empty = any. |
| `terminal` | list of text |  |
| `association_type` | `care_setting`, `encounter`, `care_program` | Default `care_program`. |
| `on_enter` | object of list of [Effect](#effect) | Journey state -> effects. |
| `on_exit` | object of list of [Effect](#effect) | Journey state -> effects when it is left. |
| `stages` | object of [Stage](#stage) | Board presentation of each state. |
| `gates` | object of list of text | State -> operations allowed: ['case_sheet', 'close_encounter', 'finalize_record']. |
| `requires` | object of list of [Requirement](#requirement) | State -> what must be done before leaving it. |
| `advance_on` | list of [AdvanceRule](#advancerule) | Automatic moves on encounter events. |

## care_team

Creates [`care_team`](concepts.md#care_team) records.

| Field | Type | Notes |
|---|---|---|
| `roles` | list of [Role](#role) | **Required.** |

## assessment

Creates [`assessment`](concepts.md#assessment) records.

| Field | Type | Notes |
|---|---|---|
| `assessment_type` | `questionnaire`, `calculator` | Default `questionnaire`. |
| `patient_reported` | true/false | Default `false`. |
| `items` | list of object | [{param, text, options: [{label, points}]}]; empty = free inputs. |
| `kernel` | text | Engine kernel that scores it. Default `weighted_point_sum`. |
| `reference_rows` | list of object |  |
| `kernel_config` | object |  |
| `observation_code` | text | Score is written as this observation on finalize. |
| `lower_is_better` | true/false |  |
| `inputs` | list of any | Input names, or {name, unit, min, max, required}. |
| `alert_bands` | list of text | Bands that raise an urgent task as soon as the result exists. |
| `flag_rules` | list of object |  |

## clinical_document

Creates [`clinical_document`](concepts.md#clinical_document) records.

| Field | Type | Notes |
|---|---|---|
| `doc_type` | text | **Required.** |
| `header_html` | text |  |
| `footer_html` | text |  |
| `watermark` | text |  |
| `body_template` | text | HTML with {placeholders} filled from the source record. |
| `shareable_with_patient` | true/false | Default `false`. |
| `protected` | true/false | Default `false`. |
| `expires_after_days` | integer |  |
| `consent_scope` | `treatment`, `data_sharing`, `ai`, `procedure`, `communication`, `research` |  |
| `signers` | list of `patient`, `clinician`, `witness` | Who must sign before the form is complete. |
| `require_otp` | true/false | The patient's signing link asks for a one-time code first. Default `false`. |
| `link_expiry_minutes` | integer | Default `30`. |
| `language` | text | BCP 47 language tag of the form's text. Default `en`. |

## clinical_setting

Creates [`clinical_setting`](concepts.md#clinical_setting) records.

## regimen

Creates [`regimen`](concepts.md#regimen) records.

## protocol

Creates [`protocol_assignment`](concepts.md#protocol_assignment) records.

| Field | Type | Notes |
|---|---|---|
| `cohorts` | list of text |  |
| `patient_criteria` | text | safe_eval expression; must be true to assign. |
| `templates` | list of [Template](#template) | Instantiated when the protocol is assigned. |
| `pico` | object of text |  |
| `evidence` | list of object |  |

## task

Creates [`task`](concepts.md#task) records.

## routine

Creates [`routine`](concepts.md#routine) records.

| Field | Type | Notes |
|---|---|---|
| `schedule` | [Schedule](#schedule) |  |

## patient_fields

Read by the harness. It creates no record.

| Field | Type | Notes |
|---|---|---|
| `standard` | list of [FieldSpec](#fieldspec) | Which standard demographics are enabled/required. |
| `custom` | list of [FieldSpec](#fieldspec) | Site-only fields. |

## reaction

Read by the harness. It creates no record.

| Field | Type | Notes |
|---|---|---|
| `when_kind` | text | **Required.** |
| `when_state` | text | **Required.** Fires when a record of when_kind enters this state (creation counts). |
| `condition` | text | safe_eval expression over the record's fields. |
| `effects` | list of [Effect](#effect) | **Required.** |

## conversation

Creates [`conversation`](concepts.md#conversation) records.

| Field | Type | Notes |
|---|---|---|
| `actor_role` | text | Default `clinician`. |
| `scope` | `patient`, `general` | Default `patient`. |
| `structure` | object | Sections, tone, allowed tools for this actor. |

## Shared shapes

Objects used inside the configs above.

### AdvanceRule

Move the journey automatically when a record of the encounter enters a state.

| Field | Type | Notes |
|---|---|---|
| `when_kind` | text | **Required.** |
| `when_state` | text | **Required.** |
| `to` | text | **Required.** |
| `from_states` | list of text | Only from these states; empty = any earlier state. |
| `definition_key` | text |  |

### Block

| Field | Type | Notes |
|---|---|---|
| `key` | text | **Required.** |
| `label` | text | **Required.** |
| `input_type` | `narrative`, `free_text`, `number`, `choice`, `boolean`, `date`, `coded`, `structured_pick` | Default `free_text`. |
| `required` | true/false | Default `false`. |
| `options` | list of text |  |
| `observation_code` | text | Becomes an observation with this code on finalize. |
| `unit` | text |  |

### Effect

What a reaction does when a source concept changes state.

Values in `data` that are strings starting with `$` are looked up in the source record, e.g. `"$patient_id"` or `"$id"`. Effects on clinical concepts become proposals; everything else is applied automatically.

| Field | Type | Notes |
|---|---|---|
| `op` | `create`, `transition` | Default `create`. |
| `kind` | text | **Required.** |
| `data` | object |  |
| `target_id` | text | For transition: id (or $field) of the record to move. |
| `to` | text |  |
| `rationale` | text |  |

### FieldSpec

| Field | Type | Notes |
|---|---|---|
| `key` | text | **Required.** |
| `label` | text |  |
| `field_type` | `text`, `number`, `choice`, `boolean`, `date` | Default `text`. |
| `options` | list of text |  |
| `required` | true/false | Default `false`. |
| `enabled` | true/false | Default `true`. |

### JournalField

| Field | Type | Notes |
|---|---|---|
| `key` | text | **Required.** |
| `label` | text | **Required.** |
| `field_type` | `number`, `text`, `choice`, `boolean`, `scale` | Default `number`. |
| `options` | list of text |  |
| `observation_code` | text |  |
| `unit` | text |  |

### ProfileTags

| Field | Type | Notes |
|---|---|---|
| `conditions` | list of text |  |
| `measurements` | list of text | Observation codes tracked. |
| `medications` | list of text |  |
| `outcomes` | list of text |  |

### Requirement

Something that must be true for the encounter before the journey may leave a state (unless forced).

| Field | Type | Notes |
|---|---|---|
| `kind` | `note_page`, `clinical_record`, `assessment`, `task`, `observation` | **Required.** |
| `state` | text | Required state, e.g. finalized; empty = exists. |
| `definition_key` | text |  |
| `label` | text |  |

### Role

| Field | Type | Notes |
|---|---|---|
| `key` | text | **Required.** |
| `label` | text | **Required.** |
| `person_kind` | `provider`, `care_team_member` | Default `care_team_member`. |
| `skills` | list of text |  |
| `max` | integer |  |

### Schedule

A repeating schedule, computed by the cadence engine.

| Field | Type | Notes |
|---|---|---|
| `every_days` | integer | **Required.** |
| `anchor` | date-time | First occurrence; defaults to creation time. |
| `until` | date-time |  |
| `grace_days` | integer | Default `2`. |

### Stage

How a journey state shows on the workflow board.

| Field | Type | Notes |
|---|---|---|
| `label` | text |  |
| `category` | `todo`, `in_progress`, `done` | Default `in_progress`. |
| `color` | text | Column accent, e.g. #0d9488. |
| `description` | text |  |
| `sla_minutes` | integer | Cards waiting longer than this are flagged on the board. |

### Template

| Field | Type | Notes |
|---|---|---|
| `kind` | text | **Required.** Concept to instantiate: careplan, task, assessment, health_profile, journey, outcome, regimen ... |
| `definition_key` | text |  |
| `data` | object |  |
| `required` | true/false | Default `false`. |
