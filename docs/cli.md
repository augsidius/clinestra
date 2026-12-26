# CLI

Run `clinestra <command> --help` for every option. Commands that read data accept `--json`.

Exit codes are `0` for success, `1` when a check or action failed, and `2` for a usage error or missing configuration.

Commands that use a database read `CLINESTRA_DATABASE_URL` from the environment or a `.env` file.

## Start

| Command | Does |
|---|---|
| `clinestra demo` | Walks one patient through the system |
| `clinestra version` | Prints the version |

## Database

These work on SQLite, Postgres and MySQL.

| Command | Does |
|---|---|
| `clinestra db url` | Prints the URL with the password hidden |
| `clinestra db check` | Tests the connection |
| `clinestra db migrate` | Creates or updates tables. Safe to run again. |
| `clinestra db info` | Shows the database type and record counts |
| `clinestra db copy --from SOURCE --to TARGET` | Copies everything into an empty database and verifies it |

## Packs

| Command | Does |
|---|---|
| `clinestra packs` | Lists built-in and project packs |
| `clinestra pack info PACK` | Shows what a pack contains |
| `clinestra pack new ID` | Creates a starter pack |
| `clinestra pack validate PACK` | Checks a pack, and exits `1` on errors |
| `clinestra pack install PATH` | Validates and copies a pack to `packs/`. Add `--enable` to turn it on. For a built-in pack, pass its name. |
| `clinestra pack review-sheet PACK --out FILE` | Writes a CSV for clinical review |

## Reference and audit

| Command | Does |
|---|---|
| `clinestra concepts` | Lists resources and states. Add a name to see its fields. |
| `clinestra schema KIND` | Prints the config schema of a definition kind |
| `clinestra audit verify --site SITE` | Verifies timelines and the records they describe, and exits `1` if any was altered. Add `--patient ID` for one patient. |
