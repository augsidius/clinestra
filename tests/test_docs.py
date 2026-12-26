"""Run the Python in the README and quickstart, so the published examples keep working."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("page", ["README.md", "docs/quickstart.md"])
def test_examples_run(page, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "my_pack").mkdir()
    (tmp_path / "my_pack" / "pack.json").write_text('{"pack_id": "my_pack", "version": "1", "definitions": []}')
    blocks = re.findall(r"```python\n(.*?)```", (ROOT / page).read_text(encoding="utf-8"), re.S)
    assert blocks
    scope = {}
    for block in blocks:
        kept = {k: scope[k] for k in ("h", "p", "dr", "agent") if k in scope}
        exec(compile(block, page, "exec"), scope)
        if "Harness(" in block and kept:   # a snippet that only shows another way to open a harness
            scope.update(kept)


def test_server_import_says_where_it_went():
    with pytest.raises(ImportError, match="clinestra-platform"):
        import clinestra.server  # noqa: F401
