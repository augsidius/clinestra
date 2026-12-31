# Concepts

The 31 record types, with their states, permissions and fields. This page is generated from the registry in `clinestra/spec.py`. For one concept as JSON Schema, run `clinestra concepts NAME`.

Every concept has the same interface: `create`, `get`, `list`, `update`, `transition` and `delete`.

| Term | Meaning |
|---|---|
| Clinical | Only a clinician can make the change. Reactions and agents can only propose it. |
| Frozen | The record can't be edited or deleted in this state. |
| Gated | Entering the state needs an approval from someone other than the requester. |

Every record also has `id`, `site`, `status`, `created_at`, `created_by`, `updated_at`, `updated_by` and `deleted`. A record made from a definition keeps its `definition_key`, `definition_id` and `definition_version`.

## People

### patient

Anyone seeking health or care. Family members are registered as patients too, with a flag.

Mandatory: name, country, gender, and either `date_of_birth` or an `age_years` recorded on `age_recorded_on` (age is then computed, so it never goes stale).

| Rule | |
|---|---|
| REST path | `/v1/patients` |
| Starts as | `active` |
| Moves | `active` → `inactive`, `deceased`<br>`inactive` → `active`, `deceased` |
| Clinical | Only entering `deceased` |
| Frozen | None |
| Gated | None |
| Written by | admin, chw, clinician, coordinator, nurse |
| Agents | Propose only |
| Definition kind | None |
| Delete | Not allowed. Move it to a closed or error state. |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | Set by the harness. Same as id; set by the harness. |
| `name` | text | **Required.** |
| `country` | text | **Required.** |
| `gender` | `male`, `female`, `other`, `unknown` | **Required.** |
| `date_of_birth` | date |  |
| `age_years` | integer |  |
| `age_recorded_on` | date |  |
| `age_is_estimated` | true/false | Default `false`. |
| `demographics` | object | Standard optional fields enabled by the site. |
| `custom_fields` | object | Site-specific fields from the patient_fields definition. |
| `identifiers` | object of text | e.g. {'abha': '...', 'mrn': '...'}. |
| `is_guardian` | true/false | Default `false`. |
| `is_care_taker` | true/false | Default `false`. |

### relationship

Links a patient to a family member (another patient record). Consent and communication can be split.

| Rule | |
|---|---|
| REST path | `/v1/relationships` |
| Starts as | `active` |
| Moves | `active` → `ended` |
| Clinical | No |
| Frozen | None |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse |
| Agents | Propose only |
| Definition kind | None |
| Delete | Soft delete, with a reason |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `related_patient_id` | text | **Required.** |
| `relation` | text | **Required.** mother, spouse, son, friend ... |
| `is_guardian` | true/false | Default `false`. |
| `is_care_taker` | true/false | Default `false`. |
| `consent_scopes` | list of text | Consent scopes this person may grant for the patient. |
| `receives_communication` | true/false | Default `false`. |

### provider

Primary care provider: any clinician (generalist, specialist, super-specialist) who makes clinical decisions.

| Rule | |
|---|---|
| REST path | `/v1/providers` |
| Starts as | `active` |
| Moves | `active` → `in_break`, `resigned`<br>`in_break` → `active`, `resigned` |
| Clinical | No |
| Frozen | None |
| Gated | None |
| Written by | admin, coordinator |
| Agents | Propose only |
| Definition kind | None |
| Delete | Not allowed. Move it to a closed or error state. |

| Field | Type | Notes |
|---|---|---|
| `name` | text | **Required.** |
| `specialty` | text |  |
| `super_specialty` | text |  |
| `qualifications` | list of text |  |
| `registration_no` | text |  |
| `user_id` | text | Login id of this person, to match an authenticated actor. |

### care_team_member

Anyone in a role other than the primary clinical decision-maker: nurses, coordinators, CHWs, dietitians ...

| Rule | |
|---|---|
| REST path | `/v1/care-team-members` |
| Starts as | `active` |
| Moves | `active` → `in_break`, `resigned`<br>`in_break` → `active`, `resigned` |
| Clinical | No |
| Frozen | None |
| Gated | None |
| Written by | admin, coordinator |
| Agents | Propose only |
| Definition kind | None |
| Delete | Not allowed. Move it to a closed or error state. |

| Field | Type | Notes |
|---|---|---|
| `name` | text | **Required.** |
| `skills` | list of text |  |
| `roles` | list of text | Roles this person may fill, e.g. nurse, coordinator. |
| `reports_to` | text | Provider or care team member id. |
| `user_id` | text |  |

### care_team

The roster of people caring for one patient. The primary care provider is the member in the 'primary' role.

| Rule | |
|---|---|
| REST path | `/v1/care-teams` |
| Starts as | `active` |
| Moves | `active` → `disbanded` |
| Clinical | No |
| Frozen | None |
| Gated | None |
| Written by | clinician, coordinator, system |
| Agents | Propose only |
| Definition kind | [`care_team`](definitions.md#care_team) |
| Delete | Soft delete, with a reason |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `name` | text | Default `Care team`. |
| `members` | list of TeamSlot |  |

### clinical_setting

A group of available services that clinical orders can be mapped to, with flags and integrations.

| Rule | |
|---|---|
| REST path | `/v1/clinical-settings` |
| Starts as | `active` |
| Moves | `active` → `inactive`<br>`inactive` → `active` |
| Clinical | No |
| Frozen | None |
| Gated | None |
| Written by | admin |
| Agents | Propose only |
| Definition kind | [`clinical_setting`](definitions.md#clinical_setting) |
| Delete | Soft delete, with a reason |

| Field | Type | Notes |
|---|---|---|
| `name` | text | **Required.** |
| `setting_type` | text | opd, ipd, home, tele, lab, pharmacy ... |
| `services` | list of text | Services/orders this setting can fulfil. |
| `flags` | object of true/false | e.g. {'has_pharmacy': true, 'accepts_referrals': true}. |
| `integrations` | list of object | [{name, kind, endpoint}] order fulfilment, LIS, devices. |

## How they are

### observation

The atomic clinical fact. Note pages, assessments, journals, devices and conversations all write observations.

| Rule | |
|---|---|
| REST path | `/v1/observations` |
| Starts as | `final` |
| Moves | `preliminary` → `final`, `entered_in_error`<br>`final` → `amended`, `entered_in_error`<br>`amended` → `amended`, `entered_in_error` |
| Clinical | No |
| Frozen | `entered_in_error` |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse, system |
| Agents | Propose only |
| Definition kind | None |
| Delete | Not allowed. Move it to a closed or error state. |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `code` | text | **Required.** Coded concept, e.g. 'phq9_score', 'bp_systolic', 'loinc:8480-6'. |
| `display` | text |  |
| `system` | text | Code system, e.g. loinc, snomed, local. |
| `category` | `vital`, `lab`, `score`, `symptom`, `finding`, `social`, `lifestyle`, `note`, `other` | Default `finding`. |
| `value` | number or integer or true/false or text or object |  |
| `unit` | text |  |
| `effective_at` | date-time |  |
| `perceived_by` | `patient`, `care_team`, `device` | Default `care_team`. |
| `source_kind` | text | Concept that produced it: note_page, assessment, journal_entry ... |
| `source_id` | text |  |
| `encounter_id` | text |  |
| `tags` | list of text |  |

### condition

A diagnosis or problem. Recording one is a clinical decision.

| Rule | |
|---|---|
| REST path | `/v1/conditions` |
| Starts as | `active` |
| Moves | `active` → `remission`, `resolved`, `entered_in_error`<br>`remission` → `active`, `resolved`<br>`resolved` → `active` |
| Clinical | Yes, every change |
| Frozen | None |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse |
| Agents | Propose only |
| Definition kind | None |
| Delete | Not allowed. Move it to a closed or error state. |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `code` | text | **Required.** |
| `display` | text |  |
| `system` | text |  |
| `verification` | `provisional`, `confirmed` | Default `provisional`. |
| `onset` | date-time |  |
| `severity` | text |  |
| `encounter_id` | text |  |
| `notes` | text |  |

### medication

A medicine the patient is taking (prescribed here, or reported).

| Rule | |
|---|---|
| REST path | `/v1/medications` |
| Starts as | `active` |
| Moves | `active` → `stopped`, `completed` |
| Clinical | Yes, every change |
| Frozen | `completed`, `stopped` |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse |
| Agents | Propose only |
| Definition kind | None |
| Delete | Soft delete, with a reason |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `code` | text | **Required.** |
| `display` | text |  |
| `dose` | text |  |
| `frequency` | text |  |
| `route` | text |  |
| `regimen_id` | text |  |
| `reported_only` | true/false | True when reported by the patient, not prescribed here. Default `false`. |
| `source` | text |  |
| `signed_by` | text |  |
| `counter_signed_by` | text |  |
| `start` | date-time |  |
| `end` | date-time |  |

### clinical_state

Grading/severity of a condition, or a general state (emergency, pregnant ...).

At most one *current* state per patient for the general scope and per condition. A new one supersedes the old; nothing is overwritten.

| Rule | |
|---|---|
| REST path | `/v1/clinical-states` |
| Starts as | `current` |
| Moves | `current` → `entered_in_error` |
| Clinical | Yes, every change |
| Frozen | `current`, `entered_in_error`, `superseded` |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse |
| Agents | Propose only |
| Definition kind | None |
| Delete | Not allowed. Move it to a closed or error state. |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `scope` | `general`, `condition` | **Required.** |
| `condition_code` | text | Required when scope='condition'. |
| `state` | text | **Required.** e.g. 'moderate', 'severe', 'remission'; general: 'emergency', 'pregnant' ... |
| `grade` | text |  |
| `basis` | list of text | Observation/assessment ids this rests on. |
| `source_outcome_id` | text |  |
| `note` | text |  |

### outcome

A terminal or semi-terminal point expected in a clinical state; perceived by the patient or the care team.

| Rule | |
|---|---|
| REST path | `/v1/outcomes` |
| Starts as | `expected` |
| Moves | `expected` → `achieved`, `unachieved`<br>`unachieved` → `expected` |
| Clinical | Yes, every change |
| Frozen | `achieved` |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse |
| Agents | Propose only |
| Definition kind | None |
| Delete | Soft delete, with a reason |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `name` | text | **Required.** |
| `outcome_type` | `clinical`, `functional`, `patient_reported`, `process`, `experience` | Default `clinical`. |
| `perceived_by` | `patient`, `care_team` | Default `care_team`. |
| `condition_code` | text |  |
| `measure_code` | text | Observation code tracked, e.g. 'phq9_score'. |
| `comparator` | `<`, `<=`, `>`, `>=`, `==` |  |
| `target` | number |  |
| `due_by` | date-time |  |
| `on_achieved_state` | text | Clinical state to propose when achieved, e.g. 'remission'. |
| `protocol_assignment_id` | text |  |
| `evidence` | list of text | Observation ids that showed it. |

### health_profile

A tagged, annotated view over a patient's observations. Shows what is present and what is absent.

Every patient gets a 'general' profile. Others can be condition-specific or short-lived (e.g. a surgery profile).

| Rule | |
|---|---|
| REST path | `/v1/health-profiles` |
| Starts as | `active` |
| Moves | `active` → `pinned`, `inactive`<br>`pinned` → `active`, `inactive`<br>`inactive` → `active` |
| Clinical | No |
| Frozen | None |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse, system |
| Agents | Propose only |
| Definition kind | [`health_profile`](definitions.md#health_profile) |
| Delete | Soft delete, with a reason |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `name` | text | **Required.** |
| `profile_type` | `general`, `condition`, `episode` | Default `general`. |
| `tags` | ProfileTags |  |
| `priority_states` | list of text | Clinical states that raise this profile's priority. |
| `expires_at` | date-time |  |

## What can be done

### cohort_membership

A patient belonging to a cohort (definition kind 'cohort'). Entering/exiting runs the cohort's actions.

| Rule | |
|---|---|
| REST path | `/v1/cohort-memberships` |
| Starts as | `active` |
| Moves | `active` → `closed` |
| Clinical | Yes, every change |
| Frozen | `closed` |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse |
| Agents | Propose only |
| Definition kind | [`cohort`](definitions.md#cohort) |
| Delete | Not allowed. Move it to a closed or error state. |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `cohort_key` | text | **Required.** |
| `overridden` | true/false | True when added despite the cohort rule not matching. Default `false`. |
| `reason` | text | **Required.** |

### protocol_assignment

A protocol (definition kind 'protocol') assigned to a patient. Assigning instantiates its templates.

| Rule | |
|---|---|
| REST path | `/v1/protocol-assignments` |
| Starts as | `assigned` |
| Moves | `assigned` → `cancelled`, `compromised` |
| Clinical | Yes, every change |
| Frozen | `cancelled`, `compromised` |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse |
| Agents | Propose only |
| Definition kind | [`protocol`](definitions.md#protocol) |
| Delete | Not allowed. Move it to a closed or error state. |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `protocol_key` | text | **Required.** |
| `cohort_membership_id` | text |  |
| `reason` | text |  |

## What is being done

### careplan

Everything planned for the patient: care actions (patient does) and tasks (care team does).

A prescription, once given, becomes a careplan. Activating one is a clinical decision.

| Rule | |
|---|---|
| REST path | `/v1/careplans` |
| Starts as | `draft` |
| Moves | `draft` → `active`, `cancelled`<br>`active` → `completed`, `cancelled` |
| Clinical | Only entering `active` |
| Frozen | `cancelled`, `completed` |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse, system |
| Agents | Propose only |
| Definition kind | [`careplan`](definitions.md#careplan) |
| Delete | Soft delete, with a reason |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `title` | text | **Required.** |
| `protocol_assignment_id` | text |  |
| `encounter_id` | text |  |
| `goals` | list of text | Outcome ids this plan is aiming at. |

### care_action

Something the patient does or receives: an order, referral, education, journalling, medication, self care.

Orders, referrals and medications are clinical. Repeating ones carry a schedule and surface in the patient journal.

| Rule | |
|---|---|
| REST path | `/v1/care-actions` |
| Starts as | `planned` |
| Moves | `planned` → `active`, `cancelled`<br>`active` → `completed`, `cancelled` |
| Clinical | Orders, referrals and medications |
| Frozen | `cancelled`, `completed` |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse, system |
| Agents | Propose only |
| Definition kind | None |
| Delete | Soft delete, with a reason |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `careplan_id` | text |  |
| `action_type` | `order`, `referral`, `education`, `journal`, `medication`, `self_care`, `lifestyle`, `appointment` | **Required.** |
| `title` | text | **Required.** |
| `code` | text |  |
| `details` | object |  |
| `setting_id` | text | Clinical setting that fulfils it (orders, referrals). |
| `journal_plugin_key` | text | For journal actions: plugin used to log it. |
| `schedule` | Schedule |  |
| `completions` | list of date-time |  |
| `order_kind` | `lab`, `imaging`, `procedure`, `vaccination`, `other` |  |
| `order_status` | `proposed`, `signed`, `sent`, `resulted`, `closed` |  |

### task

Something the care team does. Can ask for a note page or assessment, or be a simple checklist.

| Rule | |
|---|---|
| REST path | `/v1/tasks` |
| Starts as | `open` |
| Moves | `open` → `in_progress`, `done`, `cancelled`<br>`in_progress` → `open`, `done`, `cancelled` |
| Clinical | No |
| Frozen | `cancelled`, `done` |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse, system |
| Agents | Propose only |
| Definition kind | [`task`](definitions.md#task) |
| Delete | Soft delete, with a reason |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text |  |
| `title` | text | **Required.** |
| `careplan_id` | text |  |
| `encounter_id` | text |  |
| `assignee_role` | text |  |
| `assignee_id` | text |  |
| `due_at` | date-time |  |
| `checklist` | list of ChecklistItem |  |
| `target_kind` | text | Concept this task asks for, e.g. assessment, note_page. |
| `target_definition_key` | text |  |
| `target_id` | text | Set when the requested record is created. |
| `routine_id` | text |  |
| `occurrence` | date-time |  |
| `priority` | `low`, `normal`, `high`, `urgent` | Default `normal`. |
| `usage_id` | text |  |

### routine

A repeating task tagged to a role or a member, active while they are on duty. Generates tasks when due.

| Rule | |
|---|---|
| REST path | `/v1/routines` |
| Starts as | `active` |
| Moves | `active` → `paused`, `ended`<br>`paused` → `active`, `ended` |
| Clinical | No |
| Frozen | `ended` |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse |
| Agents | Propose only |
| Definition kind | [`routine`](definitions.md#routine) |
| Delete | Soft delete, with a reason |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text |  |
| `title` | text | **Required.** |
| `assignee_role` | text |  |
| `assignee_id` | text |  |
| `duty_state` | text | e.g. 'on_shift', 'on_call'; empty = always. |
| `schedule` | Schedule | **Required.** |
| `task_template` | object | Fields copied into each generated task. |

### regimen

Evidence-based orders and drugs prescribed together. Prescribing is clinical; it lands in a careplan.

| Rule | |
|---|---|
| REST path | `/v1/regimens` |
| Starts as | `proposed` |
| Moves | `proposed` → `signed`, `active`, `stopped`<br>`signed` → `counter_signed`, `stopped`<br>`counter_signed` → `active`, `stopped`<br>`active` → `stopped`, `superseded` |
| Clinical | Yes, every change. Also entering `active`, `counter_signed`, `signed` |
| Frozen | `stopped`, `superseded` |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse |
| Agents | Can create drafts |
| Definition kind | [`regimen`](definitions.md#regimen) |
| Delete | Soft delete, with a reason |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `name` | text | **Required.** |
| `regimen_type` | `management`, `diagnostic`, `self_care` | Default `management`. |
| `careplan_id` | text |  |
| `orders` | list of CodedItem |  |
| `drugs` | list of CodedItem |  |
| `reason` | text |  |
| `supersedes` | text |  |
| `signed_by` | text | Set by the harness. |
| `counter_signed_by` | text | Set by the harness. |

### journey

A patient's path through configurable states, tied to a care setting, encounter or care program.

| Rule | |
|---|---|
| REST path | `/v1/journeys` |
| Starts as | `active` |
| Moves | `active` → `completed`, `cancelled` |
| Clinical | No |
| Frozen | `cancelled`, `completed` |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse, system |
| Agents | Propose only |
| Definition kind | [`journey`](definitions.md#journey) |
| Delete | Soft delete, with a reason |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `association_type` | `care_setting`, `encounter`, `care_program` | Default `care_program`. |
| `association_id` | text |  |
| `state` | text | Set by the harness. Current journey state; set from the definition's initial state. |
| `history` | list of JourneyStep | Set by the harness. |

## Interactions

### encounter

A clinical interaction between care team and patient, grouped by time or care setting.

| Rule | |
|---|---|
| REST path | `/v1/encounters` |
| Starts as | `pending` |
| Moves | `pending` → `scheduled`, `closed`, `cancelled`<br>`scheduled` → `pending`, `closed`, `cancelled` |
| Clinical | No |
| Frozen | `cancelled`, `closed` |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse, system |
| Agents | Propose only |
| Definition kind | [`encounter`](definitions.md#encounter) |
| Delete | Soft delete, with a reason |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `encounter_type` | text | opd_visit, teleconsult, home_visit, admission ... Default `visit`. |
| `setting_id` | text |  |
| `start_at` | date-time |  |
| `duration_min` | integer |  |
| `reason` | text |  |

### clinical_record

The group of note pages captured for one encounter. Holds no clinical data itself.

Always belongs to an encounter: if none is given, one is created.

| Rule | |
|---|---|
| REST path | `/v1/clinical-records` |
| Starts as | `pending` |
| Moves | `pending` → `saved`, `finalized`<br>`saved` → `pending`, `finalized` |
| Clinical | Only entering `finalized` |
| Frozen | `finalized` |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse, system |
| Agents | Propose only |
| Definition kind | None |
| Delete | Soft delete, with a reason |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `encounter_id` | text |  |
| `title` | text | Default `Clinical record`. |

### note_page

A page in a clinical record: a case sheet (structured blocks) or a clinical chart (observation query + capture).

Finalized pages cannot change; blocks mapped to observation codes become observations on finalize.

| Rule | |
|---|---|
| REST path | `/v1/note-pages` |
| Starts as | `drafted` |
| Moves | `drafted` → `unapproved`, `approved`, `finalized`<br>`unapproved` → `drafted`, `approved`<br>`approved` → `finalized` |
| Clinical | Only entering `finalized` |
| Frozen | `approved`, `finalized` |
| Gated | `approved` |
| Written by | chw, clinician, coordinator, nurse |
| Agents | Can create drafts |
| Definition kind | [`note_page`](definitions.md#note_page) |
| Delete | Soft delete, with a reason |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `record_id` | text | **Required.** |
| `page_type` | `case_sheet`, `chart` | Default `case_sheet`. |
| `title` | text | Default `Case sheet`. |
| `blocks` | object | Block key -> captured value. |
| `chart` | object | Chart config: observation query and component id. |
| `page_clinical_data` | list of object | Canvas sections (EMR editor shape): section_id, section_name, section_type, config, data, is_deleted. Values also land in blocks. |
| `template_metadata` | object | Canvas template metadata (name, key, description, type). |
| `addenda` | list of Addendum | Set by the harness. |
| `ai_drafted` | true/false | Set by the harness. Default `false`. |

### assessment

Just-in-time structured capture: a questionnaire or a clinical calculator. Need not belong to an encounter.

| Rule | |
|---|---|
| REST path | `/v1/assessments` |
| Starts as | `pending` |
| Moves | `pending` → `saved`, `finalized`<br>`saved` → `pending`, `finalized` |
| Clinical | No |
| Frozen | `finalized` |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse. Patients can create their own |
| Agents | Propose only |
| Definition kind | [`assessment`](definitions.md#assessment) |
| Delete | Soft delete, with a reason |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `assessment_type` | `questionnaire`, `calculator` | Set by the harness. Default `questionnaire`. |
| `encounter_id` | text |  |
| `answers` | object |  |
| `taken_at` | date-time |  |
| `result` | object | Set by the harness. |
| `score` | number | Set by the harness. |
| `band` | text | Set by the harness. |
| `safety_flag` | true/false | Set by the harness. Default `false`. |
| `usage_id` | text | Set by the harness. |

### clinical_document

Anything printable that leaves the system: prescription, report, MLC document, consent form ...

| Rule | |
|---|---|
| REST path | `/v1/clinical-documents` |
| Starts as | `draft` |
| Moves | `draft` → `ready`<br>`ready` → `expired` |
| Clinical | Only entering `ready` |
| Frozen | `expired`, `ready` |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse |
| Agents | Can create drafts |
| Definition kind | [`clinical_document`](definitions.md#clinical_document) |
| Delete | Soft delete, with a reason |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `doc_type` | text | **Required.** prescription, clinical_report, mlc, consent_form, diet_chart ... |
| `title` | text | **Required.** |
| `source_kind` | text | clinical_record, note_page or assessment. |
| `source_id` | text |  |
| `body_html` | text |  |
| `header_html` | text |  |
| `footer_html` | text |  |
| `watermark` | text |  |
| `blob_ref` | text | Set by the harness. Where the rendered file lives (S3 URL, path ...), from the blob store. |
| `shareable_with_patient` | true/false | Default `false`. |
| `protected` | true/false | Default `false`. |
| `signed` | true/false | Set by the harness. Default `false`. |
| `signed_by` | text | Set by the harness. |
| `expires_at` | date-time |  |

### journal_entry

A patient-side log through a journal plugin. Mapped fields become (patient-perceived) observations.

| Rule | |
|---|---|
| REST path | `/v1/journal-entries` |
| Starts as | `recorded` |
| Moves | `recorded` → `entered_in_error` |
| Clinical | No |
| Frozen | `entered_in_error`, `recorded` |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse, patient, system. Patients can create their own |
| Agents | Propose only |
| Definition kind | [`journal_plugin`](definitions.md#journal_plugin) |
| Delete | Not allowed. Move it to a closed or error state. |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `plugin_key` | text | **Required.** |
| `care_action_id` | text |  |
| `data` | object |  |
| `recorded_at` | date-time |  |

### conversation

An AI-driven conversation, about one patient or general. The actor role shapes its structure.

| Rule | |
|---|---|
| REST path | `/v1/conversations` |
| Starts as | `open` |
| Moves | `open` → `closed` |
| Clinical | No |
| Frozen | `closed` |
| Gated | None |
| Written by | admin, chw, clinician, coordinator, nurse, patient. Patients can create their own |
| Agents | Can create drafts |
| Definition kind | [`conversation`](definitions.md#conversation) |
| Delete | Soft delete, with a reason |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text |  |
| `scope` | `patient`, `general` | Default `patient`. |
| `actor_role` | text | Whose conversation this is: clinician, patient, coordinator ... Default `clinician`. |
| `title` | text | Default `Conversation`. |
| `structure` | object | From the conversation definition for this actor role. |
| `turns` | list of Turn | Set by the harness. |

## Governance

### consent

A patient's (or guardian's) consent for one scope. Gated actions are refused without an active one.

| Rule | |
|---|---|
| REST path | `/v1/consents` |
| Starts as | `requested` |
| Moves | `requested` → `granted`, `refused`<br>`granted` → `withdrawn`, `expired` |
| Clinical | No |
| Frozen | `expired`, `refused`, `withdrawn` |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse, patient. Patients can create their own |
| Agents | Propose only |
| Definition kind | None |
| Delete | Not allowed. Move it to a closed or error state. |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text | **Required.** |
| `consent_scope` | `treatment`, `data_sharing`, `ai`, `procedure`, `communication`, `research` | **Required.** |
| `granted_by` | `self`, `guardian` | Default `self`. |
| `guardian_id` | text | Patient id of the guardian, when granted_by='guardian'. |
| `document_id` | text | Signed consent form (clinical document). |
| `valid_until` | date-time |  |
| `details` | text |  |

### approval

A request to move a record into a gated state. Decided by someone other than the requester.

| Rule | |
|---|---|
| REST path | `/v1/approvals` |
| Starts as | `pending` |
| Moves | Through its own operation |
| Clinical | No |
| Frozen | `approved`, `rejected` |
| Gated | None |
| Written by | The harness only |
| Agents | Propose only |
| Definition kind | None |
| Delete | Not allowed. Move it to a closed or error state. |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text |  |
| `subject_kind` | text | **Required.** |
| `subject_id` | text | **Required.** |
| `to_state` | text | **Required.** |
| `reason` | text |  |
| `decided_by` | text | Set by the harness. |
| `decision_note` | text | Set by the harness. |

### proposal

A change suggested by a reaction, an AI agent or a cohort rule. A clinician accepts or rejects it.

| Rule | |
|---|---|
| REST path | `/v1/proposals` |
| Starts as | `pending` |
| Moves | Through its own operation |
| Clinical | No |
| Frozen | `accepted`, `rejected` |
| Gated | None |
| Written by | chw, clinician, coordinator, nurse, system |
| Agents | Can create drafts |
| Definition kind | None |
| Delete | Not allowed. Move it to a closed or error state. |

| Field | Type | Notes |
|---|---|---|
| `patient_id` | text |  |
| `op` | `create`, `transition`, `update` | **Required.** |
| `target_kind` | text | **Required.** |
| `target_id` | text |  |
| `data` | object |  |
| `to_state` | text |  |
| `origin` | text | **Required.** reaction:&lt;key&gt;, agent:&lt;id&gt;, cohort_rule:&lt;key&gt; ... |
| `rationale` | text |  |
| `result_id` | text | Set by the harness. |
| `decided_by` | text | Set by the harness. |

### definition

A configured template for a concept (a cohort, a protocol, a note page layout ...). Versioned; published ones are frozen.

Library definitions come from packs and are shared across sites; sites can add their own.

| Rule | |
|---|---|
| REST path | `/v1/definitions` |
| Starts as | `draft` |
| Moves | `draft` → `published`<br>`published` → `retired` |
| Clinical | No |
| Frozen | `published`, `retired` |
| Gated | None |
| Written by | admin, clinician, coordinator |
| Agents | Propose only |
| Definition kind | None |
| Delete | Soft delete, with a reason |

| Field | Type | Notes |
|---|---|---|
| `def_kind` | text | **Required.** |
| `key` | text | **Required.** |
| `version` | integer | Set by the harness. Default `1`. |
| `name` | text | **Required.** |
| `description` | text |  |
| `config` | object |  |
| `pack_id` | text | Set by the harness. |
| `review_status` | `draft`, `in_review`, `approved`, `rejected` | Set by the harness. Default `draft`. |
| `reviewed_by` | text | Set by the harness. |
| `reviewed_at` | date-time | Set by the harness. |
| `review_ref` | text | Set by the harness. |
| `review_notes` | text | Set by the harness. |
