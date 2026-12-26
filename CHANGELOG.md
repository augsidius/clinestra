# Changelog

## 0.4.0

**This package is now the SDK only.** 0.3.1 was never released; its changes are included here.

- **The licence is now Apache-2.0.** Versions up to 0.3.0 stay under AGPL-3.0-or-later, as do clinestra-agents and clinestra-platform.
- The HTTP server, sign-in, patient portal, consent forms, clinical notes, and `clinestra serve`, `init`, `doctor`, `config`, `env` and `keys` moved to [clinestra-platform](https://github.com/augsidius/clinestra-platform).
- AI agents, model keys, the Augsidius adapter and the voice interview moved to [clinestra-agents](https://github.com/augsidius/clinestra-agents).
- The `server`, `ai`, `full` and `all` extras are gone. `postgres` stays. `import clinestra.server` raises an error that says where it went. To keep the old package, install `clinestra==0.3.0`.
- Agent tools are part of the SDK: `clinestra.server.agentic.tools` is now `clinestra.tools`, `.state` is `clinestra.state` and `.local` is `clinestra.inprocess`.
- Databases made by 0.3.0 open unchanged.
- New: MySQL 8 and MariaDB 10.6+ stores, `mysql://user:password@host:3306/database`. Install `clinestra[mysql]`.
- Removed two unused engine modules.
- The kernels' second argument is now named `reference_rows`. Positional calls are unchanged.

- Audit: simultaneous writers no longer break a patient's hash chain, and simultaneous edits to one record no longer overwrite each other. One write per site runs at a time, across threads and server processes.
- Audit: a record, its consequences and its history entries are saved together or not at all, so a crash cannot leave a record without history. Stores gain `transaction(site, readonly=False)`. A custom store without it still works, with a warning.
- Audit: history entries now hold a hash of the record. `verify_timeline` reports records that were `altered`, `missing` or `unlogged`, in a new `records` list, and `clinestra audit verify` prints them. Any direct database edit to a patient's records, including your own migration script, is now reported.
- Audit: records last written before this version are counted in `unsealed`. They stay valid, but their content cannot be checked until they next change.
- Audit: guardian flags set by a relationship, the usage link on a scored assessment, and completions logged from the journal now appear in the timeline.
- Upgrade every server process that shares a database together. An older one still running would break the chain.
- Optional clinical model services, passed as `Harness(clinical_services=...)`, add the `case_workup`, `decision_cards`, `extract_entities` and `clinical_model` tools. If a model is unavailable, the tool falls back to the built-in behaviour.
- If the evidence provider fails, `fetch_evidence` now falls back to the evidence in the packs instead of returning an error.
- Python 3.10 or later is required. Python 3.9 is end of life.
- On Python 3.10, timestamps ending in `Z` (for example a consent's `valid_until`) no longer raise `ValueError`.

## 0.3.0

- Records made from a `cohort_key`, `protocol_key` or `plugin_key` now store `definition_id` and `definition_version`. Previously only records created with `definition_key` did.
- Cohort entry and exit actions use the definition version the patient enrolled under, even if it has been retired. Records with no stored version still use the latest.
- In production mode, those same records now require a clinically approved definition, as `definition_key` records already did.
- `clinestra demo` no longer crashes on a Windows console that is not UTF-8.
- `LICENSE` contains the full GNU AGPL v3 text.
- Removed one concept, with its provider interface and routes. Concepts are now 31.
- The MDD pack is no longer installed. It lives in `examples/packs/mdd`; load it by path. The default packs are `core` only.
- `CLINESTRA_ADMIN_ALL_ROLES` is off by default, so an admin no longer acts as a clinician unless it is set to `1`.
- Install extras: `clinestra[full]` is the API and AI install. `[all]` is an alias of it and no longer installs test tools. Contributors use `[dev]`.
- `clinestra demo` runs on the core pack.
- The source package and wheel include `LICENSE`.
- New commands: `doctor`, `audit verify`, `schema`, `pack new`, `pack validate`. `concepts` and `packs` gain `--json`; `packs` prints a table by default. `serve --dev` is refused on non-local hosts. Errors are one line, with exit code 1.

## 0.2.0

- Regimens start as `proposed` and create medications only after a second clinician counter-signs and the regimen becomes `active`. Orders from a regimen are proposed care actions and are not dispatched.
- Definitions carry review metadata. Protocols, regimens, reactions and cohorts cannot be published without a citation and an approval from someone other than the author.
- Production mode refuses unapproved definitions, plaintext API keys, and a master key file next to the database.
- Portal OTP answers do not reveal whether a phone is registered. `dev_fixed` is limited to development. Sessions from a previous process epoch are rejected.
- API keys can be stored as HMAC-SHA256 hashes (`clinestra keys import`). New keys must be at least 32 characters.
- Calculator and assessment runs return a `usage_id`. A null reference range does not raise a flag. Expression errors return 422.
- The default AI policy does not send patient identifiers.
