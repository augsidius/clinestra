# Upgrade to 0.4

Version 0.4.0 splits the package in three. `clinestra` is now the SDK only. The server and the agents have their own repositories.

## What moved

| In 0.3 | In 0.4 |
|---|---|
| `clinestra[server]`, `clinestra serve`, sign-in, portal, consent forms, notes | [clinestra-platform](https://github.com/augsidius/clinestra-platform/blob/main/docs/quickstart.md) |
| `clinestra init`, `doctor`, `config`, `env`, `keys` | `clinestra-platform init`, `doctor`, `config`, `env`, `keys` |
| `clinestra[ai]`, agents, model keys, voice interview | [clinestra-agents](https://github.com/augsidius/clinestra-agents/blob/main/docs/running.md) |
| `clinestra[full]`, `clinestra[all]` | Removed. Install the platform and the agents |
| `clinestra.server.agentic.tools` | `clinestra.tools` |
| `clinestra.server.agentic.state` | `clinestra.state` |
| `clinestra.server.agentic.local` | `clinestra.inprocess` |

`import clinestra.server` raises an error that names the new location. To stay on the single package, pin `clinestra==0.3.0`.

## Upgrade

1. Back up the database.
2. Stop **every** process that uses it. An older process that keeps writing would break the audit chain.
3. Upgrade, and change the imports above:

   ```bash
   pip install --upgrade clinestra
   ```

4. Start the new version, then check the history:

   ```bash
   clinestra audit verify --site clinic_1
   ```

Databases made by 0.3.0 open unchanged. Records last written before 0.4.0 are counted as `unsealed`: they are valid, but their content can't be checked until they next change.

## Also new

- MySQL 8 and MariaDB 10.6+ stores, with `clinestra[mysql]`.
- A record, its consequences and its history are saved together, or not at all.
- `verify_timeline` finds records changed outside Clinestra. This includes your own SQL migrations.
- Optional clinical model services.
- The kernels' second argument is named `reference_rows`. Positional calls are unchanged.
- Python 3.10 or later is required.

## Licence

`clinestra` is Apache-2.0 from 0.4.0. Versions up to 0.3.0 stay under AGPL-3.0-or-later, as do clinestra-platform and clinestra-agents.
