"""The ``clinestra`` command. Run ``clinestra --help`` for the list.

Exit codes: 0 success; 1 a check failed or the command could not finish; 2 usage or missing configuration.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import sys
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__

EXIT_OK, EXIT_FAIL, EXIT_USAGE = 0, 1, 2


# ── helpers ──
class Stop(Exception):
    """A clean, one-line failure with an exit code."""

    def __init__(self, message: str, code: int = EXIT_FAIL):
        super().__init__(message)
        self.code = code


def configure_stdio() -> None:
    """Keep the CLI from crashing when the console encoding is not UTF-8.

    Windows pipes and the legacy console use cp1252. ``clinestra demo`` prints
    box-drawing characters and arrows, and those raise UnicodeEncodeError on
    that encoding. Switch the stream to UTF-8 when it cannot hold them, and
    substitute any character it still cannot encode.
    """
    sample = "── →"
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        encoding = getattr(stream, "encoding", None) or ""
        try:
            sample.encode(encoding or "utf-8")
        except (LookupError, UnicodeEncodeError):
            pass
        else:
            continue
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):
            try:
                reconfigure(errors="replace")
            except (AttributeError, OSError, ValueError):
                pass


def redact_url(text) -> str:
    """Hide passwords in connection strings wherever they appear, including in driver error messages."""
    out = re.sub(r"(://[^:/@\s]*:)[^@\s]*(@)", r"\1***\2", str(text))
    return re.sub(r"(?i)(password=)[^\s&'\"]+", r"\1***", out)


def _dump(data) -> None:
    print(json.dumps(data, indent=2, default=str))


def _env_path(args) -> Path:
    return Path(getattr(args, "env_file", None) or ".env")


def _load(args) -> None:
    """Load the .env file. Variables already set in the process win."""
    path = _env_path(args)
    if not path.is_file():
        if getattr(args, "env_file", None):
            raise Stop(f"No env file at {path}", EXIT_USAGE)
        return
    from .settings import load_env
    load_env(str(path), override=False)


DEFAULT_DB_URL = None   # an application on top of the SDK can set one


def _db_url():
    from .settings import database_url
    url = database_url() or DEFAULT_DB_URL
    return f"sqlite:///{Path(url).as_posix()}" if url and "://" not in url else url  # CLINESTRA_DB is a plain path


def _as_url(value: str) -> str:
    """A connection URL from a URL or a plain SQLite path."""
    return value if "://" in value else f"sqlite:///{Path(value).as_posix()}"


def _db_kind(url: str) -> str:
    scheme = urlsplit(url).scheme.split("+")[0]
    return {"postgres": "postgresql", "mariadb": "mysql"}.get(scheme, scheme)


def _sqlite_path(url: str):
    return url[len("sqlite:///"):] if url.startswith("sqlite:///") else None


def _open_store(url: str):
    from .storage import store_from_url
    return store_from_url(url)


def _require_existing_sqlite(url: str) -> None:
    path = _sqlite_path(url)
    if path and path != ":memory:" and not Path(path).is_file():
        raise Stop(f"No database at {path}. Create it with: clinestra db migrate")


def _counts(url: str) -> dict:
    sql = "SELECT kind, COUNT(*) FROM docs GROUP BY kind ORDER BY kind"
    path = _sqlite_path(url)
    if path:
        con = sqlite3.connect(path)
        try:
            return dict(con.execute(sql).fetchall())
        finally:
            con.close()
    if _db_kind(url) == "mysql":
        return _open_store(url).counts()
    import psycopg  # installed with the Postgres extra
    with psycopg.connect(url) as con:
        return dict(con.execute(sql).fetchall())


def _write_private(path: Path, text: str) -> None:
    """Write through a temporary file, readable by the owner where the platform allows it."""
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(str(tmp), str(path))
    try:
        os.chmod(str(path), 0o600)
    except OSError:
        pass


def _resolve_pack(name: str) -> str:
    local = Path("packs") / name
    return str(local) if not (Path(name) / "pack.json").exists() and (local / "pack.json").exists() else name


# ── serve and basics ──


def _demo(_args):
    from .examples_demo import run
    run()


def _concepts(args):
    from .errors import NotFound
    from .spec import SPECS
    specs = list(SPECS.values())
    if args.kind:
        if args.kind not in SPECS:
            raise NotFound(f"Unknown concept '{args.kind}'. Run: clinestra concepts")
        specs = [SPECS[args.kind]]
    if args.group:
        specs = [s for s in specs if s.group.lower() == args.group.lower()]
    if args.json:
        _dump([{"kind": s.kind, "group": s.group, "path": f"/v1/{s.plural}", "moves": s.transitions,
                "clinical": s.clinical if isinstance(s.clinical, bool) else "by_state"} for s in specs])
        return
    if args.kind:
        _dump(specs[0].model.model_json_schema())
        return
    for s in specs:
        moves = "; ".join(f"{a}->{'/'.join(b)}" for a, b in s.transitions.items()) or "-"
        flag = "clinical" if s.clinical is True else ("clinical*" if callable(s.clinical) else "")
        print(f"{s.kind:20} {s.group:20} {flag:9} {moves}")


def _schema(args):
    from .harness import Harness
    _dump(Harness(packs=()).definition_schema(args.kind))


# ── init ──


# ── env and config ──


# ── database ──
def _need_url(args) -> str:
    _load(args)
    url = _db_url()
    if not url:
        raise Stop("No database configured. Set CLINESTRA_DATABASE_URL in .env.", EXIT_USAGE)
    return url


def _db_url_cmd(args):
    url = _need_url(args)
    if args.json:
        _dump({"url": redact_url(url), "kind": _db_kind(url)})
    else:
        print(redact_url(url))


def _db_check(args):
    url = _need_url(args)
    _require_existing_sqlite(url)
    _open_store(url).ping()
    if args.json:
        _dump({"ok": True, "kind": _db_kind(url), "url": redact_url(url)})
    else:
        print(f"Connected to {_db_kind(url)}: {redact_url(url)}")


def _db_migrate(args):
    url = _need_url(args)
    _open_store(url).migrate()
    if args.json:
        _dump({"ok": True, "kind": _db_kind(url), "url": redact_url(url)})
    else:
        print(f"Database is up to date: {redact_url(url)}")


def _db_info(args):
    url = _need_url(args)
    _require_existing_sqlite(url)
    _open_store(url).ping()
    counts = _counts(url)
    if args.json:
        _dump({"kind": _db_kind(url), "url": redact_url(url), "total": sum(counts.values()), "counts": counts})
        return
    print(f"{_db_kind(url)}: {redact_url(url)}")
    print(f"{sum(counts.values())} records")
    for kind, n in counts.items():
        print(f"  {kind:28} {n}")


def _rows(url: str) -> list:
    """Every stored record as (kind, doc), in the order it was written."""
    path = _sqlite_path(url)
    if path:
        con = sqlite3.connect(path)
        try:
            return [(k, json.loads(d)) for k, d in con.execute("SELECT kind, data FROM docs ORDER BY rowid")]
        finally:
            con.close()
    if _db_kind(url) == "mysql":
        return _open_store(url).rows()
    import psycopg
    with psycopg.connect(url) as con:
        return [(k, json.loads(d) if isinstance(d, str) else d)
                for k, d in con.execute("SELECT kind, data FROM docs ORDER BY seq")]


def _timelines(store, patients) -> dict:
    from .base import Actor
    from .harness import Harness
    h = Harness(store=store, packs=())
    out = {}
    for doc in patients:
        actor = Actor(id="cli_copy", site=doc["site"], role="clinician")
        try:
            out[doc["id"]] = bool(h.verify_timeline(actor, doc["id"])["valid"])
        except Exception:
            out[doc["id"]] = False
    return out


def _db_copy(args):
    src, dst = _as_url(args.source), _as_url(args.target)
    if src == dst:
        raise Stop("The source and target are the same database.", EXIT_USAGE)
    _require_existing_sqlite(src)
    source = _open_store(src)
    target = _open_store(dst)
    target.migrate()
    existing = sum(_counts(dst).values())
    if existing:
        raise Stop(f"The target already holds {existing} records. Copy only into an empty database: {redact_url(dst)}")
    rows = _rows(src)
    for kind, doc in rows:
        target.put(kind, doc)
    before, after = _counts(src), _counts(dst)
    patients = [d for k, d in rows if k == "patient"]
    src_ok, dst_ok = _timelines(source, patients), _timelines(target, patients)
    damaged = sorted(i for i, ok in dst_ok.items() if not ok and src_ok[i])
    already = sorted(i for i, ok in src_ok.items() if not ok)
    ok = before == after and not damaged
    result = {"ok": ok, "from": redact_url(src), "to": redact_url(dst), "records": sum(after.values()),
              "counts_match": before == after, "timelines_checked": len(patients),
              "timelines_damaged_by_copy": damaged, "timelines_already_broken_in_source": already}
    if args.json:
        _dump(result)
    else:
        print(f"Copied {result['records']} records from {result['from']} to {result['to']}")
        print(f"  record counts   {'match' if before == after else 'DO NOT MATCH'}")
        print(f"  timelines       {len(patients)} checked, {len(damaged)} damaged by the copy")
        if already:
            print(f"  warning: {len(already)} timelines were already broken in the source: {', '.join(already)}")
        if not ok:
            print("The copy failed verification. Do not use the target; empty it before trying again.")
    return EXIT_OK if ok else EXIT_FAIL


# ── keys ──


# ── packs ──
def _packs(args):
    from .packs_loader import builtin_packs, load_pack
    rows = [{**load_pack(p).summary(), "source": "built-in"} for p in builtin_packs()]
    local = Path("packs")
    if local.is_dir():
        rows += [{**load_pack(str(d)).summary(), "source": str(d)} for d in sorted(local.iterdir()) if (d / "pack.json").exists()]
    if args.json:
        _dump(rows)
        return
    for s in rows:
        print(f"{s['pack_id']:16} {s['version']:8} {sum(len(v) for v in s['definitions'].values()):4} definitions  {s['name']}  ({s['source']})")


def _pack_info(args):
    from .packs_loader import load_pack
    summary = load_pack(_resolve_pack(args.pack)).summary()
    if args.json:
        _dump(summary)
        return
    print(f"{summary['pack_id']} {summary['version']}: {summary['name']}")
    print(f"Licence: {summary['licence']}")
    for kind, keys in summary["definitions"].items():
        print(f"  {kind:20} {', '.join(keys)}")


def _pack_install(args):
    from .packs_loader import builtin_packs, load_pack
    source = Path(args.path)
    if args.path in builtin_packs() and not (source / "pack.json").is_file():
        # Built-in packs ship with the library, so enabling one is all an install needs.
        if not args.enable:
            print(f"{args.path} is built in. Enable it with: clinestra pack install {args.path} --enable")
            return EXIT_OK
        path = _env_path(args)
        if not path.is_file():
            raise Stop(f"No env file at {path} to enable the pack in.", EXIT_USAGE)
        _enable_pack(path, args.path)
        print(f"Added {args.path} to CLINESTRA_PACKS in {path}. Restart the server to load it.")
        return EXIT_OK
    if not (source / "pack.json").is_file():
        raise Stop(f"No pack.json in {source}")
    pack = load_pack(str(source))
    if _validate_definitions(pack):
        raise Stop(f"The pack has errors. See: clinestra pack validate {source}")
    target = Path(args.packs_dir) / pack.pack_id
    if target.exists():
        if not args.force:
            raise Stop(f"{target} already exists. Pass --force to replace it.")
        shutil.rmtree(str(target))
    names = ["pack.json", *pack.manifest.get("definitions", [])]
    if any(Path(n).is_absolute() or ".." in Path(n).parts for n in names):
        raise Stop("The pack manifest lists a file outside the pack folder.")
    for name in names:
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(str(source / name), str(dest))
    print(f"Installed {pack.pack_id} {pack.version} into {target}.")
    if args.enable:
        path = _env_path(args)
        if not path.is_file():
            raise Stop(f"No env file at {path} to enable the pack in.", EXIT_USAGE)
        _enable_pack(path, target.as_posix())
        print(f"Added it to CLINESTRA_PACKS in {path}.")
    else:
        print(f"Load it with: Harness(packs=['core', '{target.as_posix()}'])")


def _enable_pack(path: Path, entry: str) -> None:
    lines = path.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        if line.startswith("CLINESTRA_PACKS="):
            packs = [p for p in line.split("=", 1)[1].strip("\"' ").split(",") if p]
            if entry not in packs:
                packs.append(entry)
            lines[i] = "CLINESTRA_PACKS=" + ",".join(packs)
            break
    else:
        from .packs_loader import DEFAULT_PACKS
        lines.append("CLINESTRA_PACKS=" + ",".join(dict.fromkeys([*DEFAULT_PACKS, entry])))
    _write_private(path, "\n".join(lines) + "\n")


def _validate_definitions(pack) -> list:
    from .harness import Harness
    errors, seen = [], set()
    for d in pack.definitions:
        ref = f"{d['def_kind']}:{d['key']}@{d.get('version', 1)}"
        if ref in seen:
            errors.append(f"{ref}: defined twice")
        seen.add(ref)
        try:
            Harness._validate_config(d["def_kind"], d.get("config") or {})
        except Exception as exc:
            errors.append(f"{ref}: {exc}")
    return errors


def _pack_validate(args):
    from .harness import Harness
    from .packs_loader import load_pack
    source = _resolve_pack(args.pack)
    pack = load_pack(source)
    errors = _validate_definitions(pack)
    if not errors:
        try:
            Harness(packs=("core", source) if pack.pack_id != "core" else ("core",))
        except Exception as exc:
            errors.append(f"Loading failed: {exc}")
    unsummed = [n for n in pack.manifest.get("definitions", []) if n not in (pack.manifest.get("checksums") or {})]
    result = {"ok": not errors, "pack_id": pack.pack_id, "version": pack.version,
              "definitions": len(pack.definitions), "errors": errors, "files_without_checksum": unsummed}
    if args.json:
        _dump(result)
    else:
        print(f"{pack.pack_id} {pack.version}: {len(pack.definitions)} definitions, {len(errors)} errors")
        for e in errors:
            print(f"  error: {e}")
        if unsummed:
            print(f"  note: {len(unsummed)} files have no checksum")
    return EXIT_OK if not errors else EXIT_FAIL


def _pack_new(args):
    if not re.fullmatch(r"[a-z][a-z0-9_]*", args.pack_id):
        sys.exit("The pack id must be lowercase letters, digits and underscores, starting with a letter.")
    folder = Path(args.dir or args.pack_id)
    if folder.exists() and any(folder.iterdir()):
        sys.exit(f"{folder} already exists and is not empty.")
    folder.mkdir(parents=True, exist_ok=True)
    name = f"task_{args.pack_id}_follow_up.json"
    manifest = {"pack_id": args.pack_id, "name": args.pack_id.replace("_", " ").title(), "version": "0.1.0",
                "licence": "CC-BY-4.0", "definitions": [name]}
    definition = {"def_kind": "task", "key": f"{args.pack_id}_follow_up", "version": 1, "name": "Follow-up", "config": {}}
    (folder / "pack.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (folder / name).write_text(json.dumps(definition, indent=2) + "\n", encoding="utf-8")
    print(f"Created {folder}. Next:\n  clinestra pack validate {folder}\n  Harness(packs=['core', '{folder}'])")


def _review_sheet(args):
    from .pack_review import apply_review, write_sheet
    from .packs_loader import load_pack
    if args.apply:
        print(json.dumps(apply_review(args.pack, args.apply)))
        return
    if not args.out:
        sys.exit("Pass --out to write a review sheet.")
    pack = load_pack(args.pack)
    count = write_sheet(pack.definitions, args.out)
    print(f"Wrote {count} rows to {args.out}")


# ── audit and doctor ──
def _audit_verify(args):
    from .base import Actor
    from .harness import Harness
    _load(args)
    url = _as_url(args.db) if args.db else _db_url()
    if not url:
        raise Stop("Pass --db, or set CLINESTRA_DATABASE_URL.", EXIT_USAGE)
    _require_existing_sqlite(url)
    h = Harness(store=_open_store(url), packs=())
    actor = Actor(id="cli_audit", site=args.site, role="clinician")
    ids = [args.patient] if args.patient else [d["id"] for d in h.store.list("patient", args.site)]
    results = [{"patient_id": i, **h.verify_timeline(actor, i)} for i in ids]
    broken = [r for r in results if not r["valid"]]
    if args.json:
        _dump({"ok": not broken, "checked": len(results), "broken": broken})
    else:
        print(f"Checked {len(results)} patient timelines in site {args.site}: {len(broken)} broken")
        for r in broken:
            print(f"  {r['patient_id']}: broken at {r['broken_at']}")
            for x in r["records"]:
                print(f"    {x['kind']} {x['id']}: {x['problem']}")
        unsealed = sum(r["unsealed"] for r in results)
        if unsealed:
            print(f"{unsealed} records were last written before 0.4.0, so their content cannot be checked until they next change.")
    return EXIT_OK if not broken else EXIT_FAIL


# ── parser ──
def build_parser(prog: str = "clinestra", version: str = __version__, start: str = "", extend=None) -> argparse.ArgumentParser:
    """The command line. ``extend(sub, cmd, env_p, json_p)`` adds an application's own commands to it."""
    raw = argparse.RawDescriptionHelpFormatter
    env_p = argparse.ArgumentParser(add_help=False)
    env_p.add_argument("--env-file", metavar="PATH", help="Env file to read (default: .env)")
    json_p = argparse.ArgumentParser(add_help=False)
    json_p.add_argument("--json", action="store_true", help="Print JSON")

    def cmd(group, name, summary, fn=None, parents=(), examples=()):
        epilog = "examples:\n" + "\n".join("  " + e for e in examples) if examples else None
        p = group.add_parser(name, help=summary, description=summary, parents=list(parents), epilog=epilog, formatter_class=raw)
        if fn:
            p.set_defaults(fn=fn)
        return p

    ap = argparse.ArgumentParser(
        prog=prog, description="Clinestra: longitudinal clinical care, as records with rules.",
        formatter_class=raw,
        epilog="get started:\n" + (start or """  clinestra demo                                   walk through the care structure
  clinestra concepts                               list the concepts
  clinestra pack new my_pack                       start a pack
""") + "\nexit codes: 0 success, 1 a check or action failed, 2 usage or missing configuration")
    ap.add_argument("-V", "--version", action="version", version=f"{prog} {version}")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="command")

    cmd(sub, "demo", "Walk one patient through the whole care structure in the terminal", _demo)

    db = cmd(sub, "db", "Check and prepare the database (SQLite, Postgres or MySQL)")
    group = db.add_subparsers(dest="db_cmd", required=True, metavar="action")
    cmd(group, "url", "Print the configured database URL with the password hidden", _db_url_cmd, [env_p, json_p], ("clinestra db url",))
    cmd(group, "check", "Test the connection; exit 1 if it fails", _db_check, [env_p, json_p], ("clinestra db check",))
    cmd(group, "migrate", "Create or update the database tables", _db_migrate, [env_p, json_p], ("clinestra db migrate",))
    p = cmd(group, "copy", "Copy every record into an empty database, then verify it", _db_copy, [json_p],
            ("clinestra db copy --from care.db --to postgresql://user:pass@host/clinestra",))
    p.add_argument("--from", dest="source", required=True, metavar="URL", help="Source URL, or a SQLite file path")
    p.add_argument("--to", dest="target", required=True, metavar="URL", help="Target URL, or a SQLite file path. Must be empty.")
    cmd(group, "info", "Show the database type and record counts", _db_info, [env_p, json_p], ("clinestra db info --json",))

    cmd(sub, "packs", "List built-in and project packs", _packs, [json_p])
    pack = cmd(sub, "pack", "Create, validate, install and review packs")
    group = pack.add_subparsers(dest="pack_cmd", required=True, metavar="action")
    cmd(group, "list", "List built-in and project packs", _packs, [json_p])
    p = cmd(group, "info", "Show what a pack contains", _pack_info, [json_p], ("clinestra pack info core",))
    p.add_argument("pack", help="Folder, project pack or built-in name")
    p = cmd(group, "new", "Create a starter pack folder", _pack_new, examples=("clinestra pack new htn",))
    p.add_argument("pack_id")
    p.add_argument("--dir", help="Folder to create (default: the pack id)")
    p = cmd(group, "validate", "Check a pack's definitions; exit 1 on errors", _pack_validate, [json_p], ("clinestra pack validate ./htn",))
    p.add_argument("pack", help="Folder or built-in pack name")
    p = cmd(group, "install", "Validate a pack and copy it into this project's packs folder", _pack_install, [env_p],
            ("clinestra pack install ./htn --enable",))
    p.add_argument("path", help="Pack folder, or the name of a built-in pack")
    p.add_argument("--packs-dir", default="packs", help="Destination (default: packs)")
    p.add_argument("--enable", action="store_true", help="Add it to CLINESTRA_PACKS in .env")
    p.add_argument("--force", action="store_true", help="Replace an installed copy")
    p = cmd(group, "review-sheet", "Write a review CSV. Does not change clinical values.", _review_sheet)
    p.add_argument("pack")
    p.add_argument("--out", help="CSV to write")
    p.add_argument("--apply", help="CSV of decisions to record. Never edits config.")

    p = cmd(sub, "concepts", "List the concepts and their states; name one to see its fields", _concepts, [json_p],
            ("clinestra concepts", "clinestra concepts patient", 'clinestra concepts --group "People"'))
    p.add_argument("kind", nargs="?")
    p.add_argument("--group", help='Only this group, e.g. "People"')
    p = cmd(sub, "schema", "Print the config schema of a definition kind", _schema, examples=("clinestra schema cohort",))
    p.add_argument("kind", help="e.g. cohort, protocol, note_page")

    audit = cmd(sub, "audit", "Verify the hash-chained patient timelines")
    group = audit.add_subparsers(dest="audit_cmd", required=True, metavar="action")
    p = cmd(group, "verify", "Exit 1 if any timeline has been altered", _audit_verify, [env_p, json_p],
            ("clinestra audit verify --site clinic_1",))
    p.add_argument("--db", help="Database URL or SQLite file (default: the configured database)")
    p.add_argument("--site", required=True)
    p.add_argument("--patient", help="One patient id (default: every patient in the site)")

    cmd(sub, "version", "Print the version", lambda a: print(version))
    if extend:
        extend(sub, cmd, env_p, json_p)
    return ap


def main(argv=None, parser=None, reads_env_itself=()):
    configure_stdio()
    args = (parser or build_parser()).parse_args(argv)
    from .errors import ClinestraError
    try:
        if args.fn not in reads_env_itself:
            _load(args)
        return args.fn(args) or EXIT_OK
    except Stop as exc:
        print(f"error: {redact_url(exc)}", file=sys.stderr)
        return exc.code
    except ImportError as exc:
        print(f"error: a required package is missing: {redact_url(exc)}", file=sys.stderr)
        return EXIT_FAIL
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.", file=sys.stderr)
        return EXIT_FAIL
    except SystemExit:
        raise
    except (ClinestraError, OSError, ValueError, KeyError, RuntimeError, sqlite3.Error) as exc:
        print(f"error: {redact_url(exc)}", file=sys.stderr)
        return EXIT_FAIL
    except Exception as exc:  # database drivers raise their own types
        print(f"error: {type(exc).__name__}: {redact_url(exc)}", file=sys.stderr)
        return EXIT_FAIL


if __name__ == "__main__":
    raise SystemExit(main())
