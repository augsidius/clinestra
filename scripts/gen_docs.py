"""Regenerate docs/concepts.md and docs/definitions.md from the code. Run: python scripts/gen_docs.py

tests/test_docs.py fails when either page is out of date.
"""
import inspect
import re
from pathlib import Path
from typing import Literal, Union, get_args, get_origin

from pydantic import BaseModel
from pydantic_core import PydanticUndefined

from clinestra.concepts.common import SYSTEM_FIELDS
from clinestra.concepts.definitions import DEF_CONFIGS, DEF_INSTANCE_KIND
from clinestra.spec import SPECS

DOCS = Path(__file__).resolve().parent.parent / "docs"
NAMES = {"str": "text", "int": "integer", "float": "number", "bool": "true/false", "datetime": "date-time", "date": "date", "Any": "any",
         "dict": "object", "list": "list"}


def type_name(t, nested=None):
    """A readable type: ``low, high``, ``list of text``, ``list of Effect``. Nested models are collected in ``nested``."""
    origin, args = get_origin(t), get_args(t)
    if origin is Literal:
        return " | ".join(f"`{a}`" for a in args)
    if origin is Union or type(t).__name__ == "UnionType":
        return " or ".join(dict.fromkeys(type_name(a, nested) for a in args if a is not type(None)))
    if origin is list:
        return f"list of {type_name(args[0], nested)}"
    if origin is dict:
        return "object" if type_name(args[1]) == "any" else f"object of {type_name(args[1], nested)}"
    if inspect.isclass(t) and issubclass(t, BaseModel):
        if nested is not None:
            nested.setdefault(t.__name__, t)
        return f"[{t.__name__}](#{t.__name__.lower()})" if nested is not None else t.__name__
    name = getattr(t, "__name__", str(t))
    return NAMES.get(name, name)


def doc(model):
    """The docstring as Markdown: one paragraph per paragraph, single-backtick code."""
    text = inspect.cleandoc(model.__doc__ or "").replace("``", "`")
    return "\n\n".join(" ".join(p.split()) for p in re.split(r"\n\s*\n", text) if p.strip())


def field_rows(fields, readonly=(), nested=None):
    out = ["| Field | Type | Notes |", "|---|---|---|"]
    for name, f in fields.items():
        notes = []
        if name in readonly:
            notes.append("Set by the harness.")
        elif f.is_required():
            notes.append("**Required.**")
        if f.description:
            notes.append(f.description.strip())
        if f.default not in (None, PydanticUndefined, ""):
            value = str(f.default).lower() if isinstance(f.default, bool) else f.default
            notes.append(f"Default `{value}`.")
        text = " ".join(n if n[-1] in ".?!…*" else n + "." for n in notes)
        text = re.sub(r"<([a-z_]+)>", r"&lt;\1&gt;", text).replace("|", "/")
        kind = type_name(f.annotation, nested).replace(" | ", ", ")
        out.append(f"| `{name}` | {kind} | {text} |")
    return out + [""]


def codes(values, empty="None"):
    return ", ".join(f"`{v}`" for v in values) or empty


def concepts():
    out = ["# Concepts", "",
           f"The {len(SPECS)} record types, with their states, permissions and fields. This page is generated from the registry in "
           "`clinestra/spec.py`. For one concept as JSON Schema, run `clinestra concepts NAME`.", "",
           "Every concept has the same interface: `create`, `get`, `list`, `update`, `transition` and `delete`.", "",
           "| Term | Meaning |", "|---|---|",
           "| Clinical | Only a clinician can make the change. Reactions and agents can only propose it. |",
           "| Frozen | The record can't be edited or deleted in this state. |",
           "| Gated | Entering the state needs an approval from someone other than the requester. |", "",
           "Every record also has `id`, `site`, `status`, `created_at`, `created_by`, `updated_at`, `updated_by` and `deleted`. "
           "A record made from a definition keeps its `definition_key`, `definition_id` and `definition_version`.", ""]
    group = None
    for s in SPECS.values():
        if s.group != group:
            group = s.group
            out += [f"## {group}", ""]
        out += [f"### {s.kind}", "", doc(s.model), ""]
        moves = "<br>".join(f"`{a}` → {codes(bs)}" for a, bs in s.transitions.items()) or "Through its own operation"
        clinical = "Yes, every change" if s.clinical is True else "Orders, referrals and medications" if callable(s.clinical) else "No"
        if s.clinical_to:
            entering = f"ntering {codes(sorted(s.clinical_to))}"
            clinical = f"Only e{entering}" if clinical == "No" else f"{clinical}. Also e{entering}"
        writers = ", ".join(sorted(s.write_roles)) or "The harness only"
        if s.patient_can_create:
            writers += ". Patients can create their own"
        rows = [("REST path", f"`/v1/{s.plural}`"), ("Starts as", f"`{s.initial}`"), ("Moves", moves), ("Clinical", clinical),
                ("Frozen", codes(sorted(s.frozen_states))), ("Gated", codes(sorted(s.approval_states))), ("Written by", writers),
                ("Agents", "Can create drafts" if s.agent_can_create else "Propose only"),
                ("Definition kind", f"[`{s.definition_kind}`](definitions.md#{s.definition_kind})" if s.definition_kind else "None"),
                ("Delete", "Soft delete, with a reason" if s.deletable else "Not allowed. Move it to a closed or error state.")]
        out += ["| Rule | |", "|---|---|"] + [f"| {a} | {b} |" for a, b in rows] + [""]
        fields = {n: f for n, f in s.model.model_fields.items() if n not in SYSTEM_FIELDS and n != "definition_key"}
        out += field_rows(fields, s.readonly)
    return "\n".join(out).rstrip() + "\n"


def definitions():
    out = ["# Definitions", "",
           f"A definition is a versioned template for a record. There are {len(DEF_CONFIGS)} kinds. This page lists the `config` fields of "
           "each and is generated from the code. For one kind as JSON Schema, run `clinestra schema KIND`.", "",
           "## Create and publish", "",
           "```python",
           'admin = Actor(id="admin", site="clinic_1", role="admin")',
           'd = h.create(admin, "definition", {"def_kind": "task", "key": "task_bp_recheck", "name": "BP recheck",',
           '                                   "config": {"title": "Recheck blood pressure"}})',
           'h.transition(admin, "definition", d.id, "published")',
           "```", "",
           "- A published definition is frozen. To change it, create a new draft with the same `key`; it gets the next version.",
           "- A record keeps the version it was made from.",
           "- A site's own definition takes precedence over a pack definition with the same `key`.",
           "- `cohort`, `protocol`, `regimen` and `reaction` need evidence and an independent approval first. "
           "See [Publishing clinical content](safety_rules.md#publishing-clinical-content).", "",
           "Every config also accepts `defaults`, the fields copied into new records, and `approval_required_for`, extra states to gate.", ""]
    nested = {}
    for k, cfg in DEF_CONFIGS.items():
        target = DEF_INSTANCE_KIND[k]
        out += [f"## {k}", "", f"Creates [`{target}`](concepts.md#{target}) records." if target else "Read by the harness. It creates no record.", ""]
        fields = {n: f for n, f in cfg.model_fields.items() if n not in ("defaults", "approval_required_for")}
        if fields:
            out += field_rows(fields, nested=nested)
    out += ["## Shared shapes", "", "Objects used inside the configs above.", ""]
    done = set()
    while set(nested) - done:
        for name in sorted(set(nested) - done):
            done.add(name)
            out += [f"### {name}", ""] + ([doc(nested[name]), ""] if "__doc__" in vars(nested[name]) and nested[name].__doc__ else [])
            out += field_rows(nested[name].model_fields, nested=nested)
    return "\n".join(out).rstrip() + "\n"


PAGES = {"concepts.md": concepts, "definitions.md": definitions}

if __name__ == "__main__":
    for name, build in PAGES.items():
        (DOCS / name).write_text(build(), encoding="utf-8", newline="\n")
        print(f"Wrote docs/{name}")
