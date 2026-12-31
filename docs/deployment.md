# Storage and operations

The SDK runs inside your own process. For a ready server, use [clinestra-platform](https://github.com/augsidius/clinestra-platform/blob/main/docs/deployment.md).

## Storage

| Store | Use |
|---|---|
| Postgres, MySQL 8 or MariaDB 10.6+ | Production and several server processes. Set `CLINESTRA_DATABASE_URL`. |
| SQLite | One server. It needs no driver. |
| Your own | Implement the `Store` protocol and pass it to `Harness(store=...)`. Keep the `site IN (actor_site, "*")` filter, and provide `transaction()`. |

Writes to one site take turns, across all server processes. A write waits up to 30 seconds for its turn, then fails without saving anything.

A custom store without `transaction()` is safe from one process only, and a crash can save a record without its history.

Run `clinestra db migrate` before starting your application on Postgres or MySQL.

## Settings

| Variable | Default | Purpose |
|---|---|---|
| `CLINESTRA_MODE` | `pilot` | `production` refuses unapproved definitions |
| `CLINESTRA_DATABASE_URL` | none | Database used by the `clinestra` command |
| `CLINESTRA_ADMIN_ALL_ROLES` | off | `1` lets admins act as clinicians, which removes separation of duties |
| `CLINESTRA_REGIMEN_COUNTER_SIGN` | `required` | `off` removes the second-clinician signature on regimens |

## Backups

Back up the database. The audit timeline lives in it. After a restore, run `clinestra audit verify --site <site>`.

Verification finds edits made directly in the database. It cannot find an edit by someone who also rebuilds the whole history, hashes included. To cover that, keep a copy of each patient's latest history hash somewhere database administrators cannot change.

## Periodic work

Call `h.tick(actor)` from a scheduler every few minutes. It:

- creates tasks for due routines;
- expires documents, consents and short-lived health profiles;
- proposes `unachieved` for outcomes past their due date.
