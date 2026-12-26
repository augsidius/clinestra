import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from clinestra.cli import main


def test_pack_new_then_validate(tmp_path, capsys):
    d = tmp_path / "htn"
    assert main(["pack", "new", "htn", "--dir", str(d)]) == 0
    capsys.readouterr()
    assert main(["pack", "validate", str(d), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True


def test_validate_reports_bad_config(tmp_path):
    (tmp_path / "pack.json").write_text(json.dumps({"pack_id": "bad", "version": "1", "definitions": ["d.json"]}))
    (tmp_path / "d.json").write_text(json.dumps({"def_kind": "nonsense", "key": "x", "version": 1, "config": {}}))
    assert main(["pack", "validate", str(tmp_path)]) == 1


def test_audit_verify_detects_tampering(tmp_path, capsys):
    import sqlite3
    from clinestra import Actor, Harness, SQLiteStore
    db = str(tmp_path / "c.db")
    dr = Actor(id="d", site="s", role="clinician")
    p = Harness(store=SQLiteStore(db), packs=("core",)).create(dr, "patient", {"name": "A", "country": "IN", "gender": "other", "age_years": 40})
    assert main(["audit", "verify", "--db", db, "--site", "s"]) == 0
    con = sqlite3.connect(db)
    tables = [r[0] for r in con.execute("select name from sqlite_master where type='table'")]
    assert "docs" in tables
    rows = con.execute("select rowid, data from docs where patient_id=? and kind not in ('patient')", (p.id,)).fetchall()
    assert rows
    for rowid, data in rows:
        con.execute("update docs set data=? where rowid=?", (data.replace('"patient.', '"tampered.').replace('"d"', '"x"'), rowid))
    con.commit(); con.close()
    assert main(["audit", "verify", "--db", db, "--site", "s"]) == 1


def test_errors_are_clean(capsys):
    assert main(["concepts", "nope"]) == 1
    assert "Unknown concept" in capsys.readouterr().err


def test_demo_survives_a_cp1252_console(monkeypatch):
    buf = io.BytesIO()
    stream = io.TextIOWrapper(buf, encoding="cp1252", errors="strict", line_buffering=True)
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "stderr", stream)
    assert main(["demo"]) == 0
    stream.flush()
    text = buf.getvalue().decode("utf-8")
    assert "People" in text
    assert "Timeline valid" in text


def test_demo_cli_survives_cp1252_subprocess():
    env = os.environ.copy()
    env["PYTHONUTF8"] = "0"
    env["PYTHONIOENCODING"] = "cp1252:strict"
    root = Path(__file__).resolve().parents[1]
    env["PYTHONPATH"] = str(root / "src") + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run([sys.executable, "-m", "clinestra.cli", "demo"], capture_output=True, env=env, cwd=root)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    assert "People" in proc.stdout.decode("utf-8")


def test_license_is_apache_2():
    root = Path(__file__).resolve().parents[1]
    text = (root / "LICENSE").read_text(encoding="utf-8")
    assert "Version 2.0, January 2004" in text
    assert "END OF TERMS AND CONDITIONS" in text
    assert "GNU" not in text
    assert 'license = "Apache-2.0"' in (root / "pyproject.toml").read_text(encoding="utf-8")
    assert "Copyright the Clinestra contributors" in (root / "NOTICE").read_text(encoding="utf-8")


# ── setup commands ──
PG = "postgresql://clin:s3cret-pw@db.example:5432/care"


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A temporary project folder; anything loaded from .env is removed afterwards."""
    import os
    before = dict(os.environ)
    for name in [k for k in os.environ if k.startswith("CLINESTRA_") or k == "DATABASE_URL"]:
        monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)
    yield tmp_path
    os.environ.clear()
    os.environ.update(before)


def test_db_sqlite_lifecycle(project, capsys):
    from clinestra import Actor, Harness, SQLiteStore
    (project / ".env").write_text("CLINESTRA_DATABASE_URL=sqlite:///clinestra.db\n")
    assert main(["db", "check"]) == 1          # not created yet, and check must not create it
    assert not (project / "clinestra.db").exists()
    assert main(["db", "migrate"]) == 0
    assert main(["db", "check"]) == 0
    dr = Actor(id="d", site="s", role="clinician")
    Harness(store=SQLiteStore("clinestra.db")).create(dr, "patient", {"name": "A", "country": "IN", "gender": "other", "age_years": 40})
    capsys.readouterr()
    assert main(["db", "info", "--json"]) == 0
    info = json.loads(capsys.readouterr().out)
    assert info["kind"] == "sqlite" and info["counts"]["patient"] == 1
    assert main(["audit", "verify", "--site", "s", "--json"]) == 0


def test_db_plain_sqlite_path_from_old_setting(project, capsys, monkeypatch):
    monkeypatch.setenv("CLINESTRA_DB", "old.db")
    assert main(["db", "url"]) == 0
    assert capsys.readouterr().out.strip() == "sqlite:///old.db"


def test_db_without_configuration(project):
    assert main(["db", "check"]) == 2


class FakeStore:
    fail = False

    def ping(self):
        if self.fail:
            raise RuntimeError(f"could not connect to {PG}")
        return True

    def migrate(self):
        return None


def test_db_postgres_commands_redact(project, capsys, monkeypatch):
    monkeypatch.setattr("clinestra.storage.store_from_url", lambda url: FakeStore())
    (project / ".env").write_text(f"CLINESTRA_DATABASE_URL={PG}\n")
    assert main(["db", "url"]) == 0
    assert main(["db", "check", "--json"]) == 0
    assert main(["db", "migrate"]) == 0
    out = capsys.readouterr().out
    assert "s3cret-pw" not in out and "postgresql" in out


def test_db_failure_is_one_redacted_line(project, capsys, monkeypatch):
    bad = FakeStore()
    bad.fail = True
    monkeypatch.setattr("clinestra.storage.store_from_url", lambda url: bad)
    monkeypatch.setenv("CLINESTRA_DATABASE_URL", PG)
    assert main(["db", "check"]) == 1
    err = capsys.readouterr().err
    assert "s3cret-pw" not in err and len(err.strip().splitlines()) == 1


def test_pack_install_info_list_enable(project, capsys):
    (project / ".env").write_text("CLINESTRA_PACKS=core\n")
    assert main(["pack", "new", "htn", "--dir", "src_pack"]) == 0
    assert main(["pack", "install", "src_pack", "--enable"]) == 0
    assert (project / "packs/htn/pack.json").exists()
    assert "packs/htn" in (project / ".env").read_text()
    assert main(["pack", "install", "src_pack"]) == 1
    assert main(["pack", "install", "src_pack", "--force"]) == 0
    capsys.readouterr()
    assert main(["pack", "list", "--json"]) == 0
    assert {"core", "htn"} <= {p["pack_id"] for p in json.loads(capsys.readouterr().out)}
    assert main(["pack", "info", "htn", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["pack_id"] == "htn"


def test_pack_install_rejects_paths_outside_the_pack(project):
    src = project / "evil"
    src.mkdir()
    (project / "secret.json").write_text(json.dumps({"def_kind": "task", "key": "x", "version": 1, "config": {}}))
    (src / "pack.json").write_text(json.dumps({"pack_id": "evil", "version": "1", "definitions": ["../secret.json"]}))
    assert main(["pack", "install", "evil"]) == 1
    assert not (project / "packs/evil").exists()


def test_every_command_has_help():
    import argparse
    from clinestra.cli import build_parser

    def walk(p, path):
        yield path
        for a in p._actions:
            if isinstance(a, argparse._SubParsersAction):
                for name, child in a.choices.items():
                    yield from walk(child, path + [name])
    paths = list(walk(build_parser(), []))
    assert len(paths) > 15
    for path in paths:
        with pytest.raises(SystemExit) as e:
            main(path + ["--help"])
        assert e.value.code == 0


# ── database paths, key expiry, master key ──
def _seed(path):
    from clinestra import Actor, Harness, SQLiteStore
    store = SQLiteStore(str(path))
    p = Harness(store=store, packs=("core",)).create(Actor(id="d", site="s", role="clinician"), "patient",
                                                     {"name": "A", "country": "IN", "gender": "other", "age_years": 40})
    return p.id


def test_db_copy_sqlite_to_sqlite_and_refuses_non_empty(tmp_path, capsys):
    import json as j
    a, b = tmp_path / "a.db", tmp_path / "b.db"
    _seed(a)
    assert main(["db", "copy", "--from", str(a), "--to", str(b), "--json"]) == 0
    res = j.loads(capsys.readouterr().out)
    assert res["ok"] and res["counts_match"] and res["timelines_checked"] == 1
    assert main(["db", "copy", "--from", str(a), "--to", str(b)]) == 1
    assert "already holds" in capsys.readouterr().err
    assert main(["audit", "verify", "--db", str(b), "--site", "s"]) == 0


def test_db_copy_needs_a_source(tmp_path):
    assert main(["db", "copy", "--from", str(tmp_path / "no.db"), "--to", str(tmp_path / "b.db")]) == 1


def test_core_import_needs_no_server_or_driver():
    import subprocess, sys
    code = "import sys, clinestra; clinestra.PostgresStore; clinestra.MySQLStore; print([m for m in ('fastapi','psycopg','pymysql','anthropic') if m in sys.modules])"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip() == "[]"


def _server(kind):
    """An empty database on a real server, or skip."""
    import os

    from clinestra.storage import store_from_url
    name = f"CLINESTRA_TEST_{kind}_URL"
    url = os.environ.get(name)
    if not url:
        pytest.skip(f"{name} is not set")
    store = store_from_url(url)
    store._run("DELETE FROM docs")
    store.close()
    return url


@pytest.mark.parametrize("kind", ["POSTGRES", "MYSQL"])
def test_server_copy_audit(kind, tmp_path, capsys):
    import json as j
    url = _server(kind)
    a = tmp_path / "a.db"
    _seed(a)
    assert main(["db", "copy", "--from", str(a), "--to", url, "--json"]) == 0
    out = capsys.readouterr().out
    res = j.loads(out)
    assert res["ok"] and res["timelines_checked"] == 1
    assert main(["db", "copy", "--from", str(a), "--to", url]) == 1
    capsys.readouterr()
    assert main(["audit", "verify", "--db", url, "--site", "s", "--json"]) == 0
    assert j.loads(capsys.readouterr().out)["checked"] == 1
    _server(kind)
