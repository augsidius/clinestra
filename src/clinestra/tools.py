"""
The AI harness: tools for agents, generated from the concept registry, plus general harness tools.

Two layers:

* **Clinical API tools** - for every concept: ``<kind>_list``, ``_get``,
  ``_create``, ``_update``, ``_transition`` and ``_propose``. They are scoped
  by context: a *patient* context pins ``patient_id``, an *encounter* context
  pins ``patient_id`` and ``encounter_id``, a *setting* context exposes
  site-wide concepts. For an AI agent the registry offers only what it may do:
  read, create drafts where allowed, and propose everything else.
* **Harness tools** - ``generate_definition``, ``extract_observations``,
  ``summarize_patient``, ``clinical_reasoning``, ``fetch_clinical_data``,
  ``fetch_evidence``, ``pending_actions`` and ``definition_schema``. They work
  without an LLM (deterministic fallbacks) and get better with one
  (:class:`~clinestra.providers.LLMProvider`).

Tool definitions use the common ``{name, description, input_schema}`` shape,
so they can be handed to any LLM tool-use API or served over MCP.
"""
from __future__ import annotations

import json
import re
import weakref
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from pydantic import BaseModel

from .base import Actor
from .concepts.definitions import DEF_CONFIGS
from .providers import ClinicalServiceError
from .errors import Invalid, NotFound, PermissionDenied
from .spec import SPECS, ConceptSpec

__all__ = ["Tool", "ToolRegistry", "Context", "registry"]

CONTEXTS = ("patient", "encounter", "setting", "general")

_STR_LIST = {"type": "array", "items": {"type": "string"}}
# Clinical models the site's own model stands in for when the hosted one is not granted (same purpose, structured output).
_LLM_FALLBACKS = {
    "care-plan": (
        "You draft a care plan for clinician review from the case below. Use only facts in the case; never invent results. "
        "Goals are short strings. Staff actions are tasks; things the patient does themself (daily or per shift) are self-care "
        "actions with a frequency. Each item carries a one-line rationale. Flag anything urgent first.",
        {"type": "object", "properties": {
            "title": {"type": "string"}, "goals": _STR_LIST, "urgent": _STR_LIST,
            "staff_tasks": {"type": "array", "items": {"type": "object", "properties": {
                "title": {"type": "string"}, "assignee_role": {"type": "string", "enum": ["clinician", "nurse", "coordinator"]},
                "priority": {"type": "string", "enum": ["urgent", "high", "normal"]}, "rationale": {"type": "string"}},
                "required": ["title", "rationale"]}},
            "self_care": {"type": "array", "items": {"type": "object", "properties": {
                "title": {"type": "string"}, "details": {"type": "string"}, "frequency": {"type": "string"},
                "rationale": {"type": "string"}}, "required": ["title", "details"]}},
            "review_in": {"type": "string"}}, "required": ["title", "goals"]}),
    "triage": (
        "You triage the case below for a clinician. Use only facts in the case. Red flags are findings needing action now. "
        "Urgency: emergency (now), urgent (today), soon (within days) or routine. Never diagnose; give the reasons.",
        {"type": "object", "properties": {
            "urgency": {"type": "string", "enum": ["emergency", "urgent", "soon", "routine"]}, "red_flags": _STR_LIST,
            "reasons": _STR_LIST, "disposition": {"type": "string"}, "questions_to_ask": _STR_LIST},
         "required": ["urgency", "reasons"]}),
}


class Context(BaseModel):
    scope: str = "patient"
    patient_id: Optional[str] = None
    encounter_id: Optional[str] = None


@dataclass
class Tool:
    name: str
    description: str
    input_schema: Dict[str, Any]
    scopes: tuple
    layer: str  # "clinical_api" | "harness"
    fn: Callable[[Actor, dict, Context], Any]
    concept: Optional[str] = None
    op: Optional[str] = None
    agent_ok: Callable[[], bool] = field(default=lambda: True)

    def definition(self) -> dict:
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema}


def _dump(x):
    if isinstance(x, BaseModel):
        return x.model_dump(mode="json")
    if isinstance(x, list):
        return [_dump(i) for i in x]
    if isinstance(x, dict):
        return {k: _dump(v) for k, v in x.items()}
    return x


def _schema(model) -> dict:
    s = model.model_json_schema()
    s.pop("title", None)
    return s


def _obj(props: dict, required=()) -> dict:
    return {"type": "object", "properties": props, "required": list(required), "additionalProperties": False}


_REGISTRIES: "weakref.WeakKeyDictionary" = None  # set below


def registry(harness) -> "ToolRegistry":
    """The tool registry for a harness, built once. Tools are API-layer: the core harness knows nothing about them."""
    global _REGISTRIES
    if _REGISTRIES is None:
        _REGISTRIES = weakref.WeakKeyDictionary()
    reg = _REGISTRIES.get(harness)
    if reg is None:
        reg = _REGISTRIES[harness] = ToolRegistry(harness)
    return reg


class ToolRegistry:
    def __init__(self, harness):
        self.h = harness
        self.tools: Dict[str, Tool] = {}
        for spec in SPECS.values():
            if spec.kind in ("approval",):
                continue
            self._concept_tools(spec)
        self._harness_tools()

    # ───────────────────────── discovery and calls ─────────────────────────
    def list(self, context: Optional[dict] = None, actor: Optional[Actor] = None) -> List[Tool]:
        ctx = Context(**(context or {}))
        if ctx.scope not in CONTEXTS:
            raise Invalid(f"scope must be one of {CONTEXTS}")
        out = [t for t in self.tools.values() if ctx.scope in t.scopes]
        if actor is not None and actor.actor_type == "agent":
            out = [t for t in out if self._agent_may(t)]
        return out

    def definitions(self, context: Optional[dict] = None, actor: Optional[Actor] = None) -> List[dict]:
        """Tool definitions for an LLM: patient/encounter ids are pinned by context, not chosen by the model."""
        ctx = Context(**(context or {}))
        out = []
        for t in self.list(context, actor):
            d = t.definition()
            d["input_schema"] = self._pin_schema(d["input_schema"], ctx)
            out.append(d)
        return out

    def call(self, actor: Actor, name: str, args: Optional[dict] = None, context: Optional[dict] = None) -> Any:
        ctx = Context(**(context or {}))
        tool = self.tools.get(name)
        if not tool or ctx.scope not in tool.scopes:
            raise NotFound(f"No tool '{name}' in a {ctx.scope} context")
        if actor.actor_type == "agent" and not self._agent_may(tool):
            raise PermissionDenied(f"Tool '{name}' is not available to AI agents; use the matching _propose tool")
        if ctx.scope in ("patient", "encounter") and not ctx.patient_id:
            raise Invalid(f"A {ctx.scope} context needs patient_id")
        if ctx.scope == "encounter" and not ctx.encounter_id:
            raise Invalid("An encounter context needs encounter_id")
        return _dump(tool.fn(actor, dict(args or {}), ctx))

    @staticmethod
    def _agent_may(t: Tool) -> bool:
        if t.layer == "harness" or t.op in ("list", "get", "propose"):
            return True
        spec = SPECS[t.concept]
        if t.op == "create":
            return spec.agent_can_create and not callable(spec.clinical) and not spec.clinical
        if t.op == "update":
            return spec.agent_can_create
        return False

    @staticmethod
    def _pin_schema(schema: dict, ctx: Context) -> dict:
        s = json.loads(json.dumps(schema))
        targets = [s] + [v for v in s.get("properties", {}).values() if isinstance(v, dict) and "properties" in v]
        for target in targets:
            for key, val in (("patient_id", ctx.patient_id), ("encounter_id", ctx.encounter_id)):
                if val and key in target.get("properties", {}):
                    target["properties"].pop(key)
                    if key in target.get("required", []):
                        target["required"].remove(key)
        return s

    @staticmethod
    def _bind(ctx: Context, data: dict, spec: ConceptSpec) -> dict:
        fields = spec.model.model_fields
        if ctx.patient_id and "patient_id" in fields:
            data["patient_id"] = ctx.patient_id
        if ctx.encounter_id and "encounter_id" in fields:
            data["encounter_id"] = ctx.encounter_id
        return data

    def _in_context(self, ctx: Context, rec) -> None:
        pid = getattr(rec, "patient_id", None)
        if ctx.patient_id and pid and pid != ctx.patient_id:
            raise PermissionDenied("That record belongs to another patient than this context")

    # ───────────────────────── clinical API tools ─────────────────────────
    def _concept_tools(self, spec: ConceptSpec):
        k, h = spec.kind, self.h
        if spec.scope == "patient":
            scopes = ("patient", "encounter") if spec.encounter_scoped else ("patient",)
            if k == "patient":
                scopes = ("patient", "encounter", "setting")
        elif spec.scope == "mixed":
            scopes = ("patient", "encounter", "setting") if spec.encounter_scoped else ("patient", "setting")
        else:
            scopes = ("setting", "general") if k == "definition" else ("setting",)
        label = k.replace("_", " ")
        id_prop = {"id": {"type": "string"}}

        def lst(actor, a, ctx):
            filters = {f: a[f] for f in ("status",) if a.get(f)}
            pid = ctx.patient_id if spec.scope != "global" else None
            if k == "patient" and ctx.patient_id:
                return [h.get(actor, "patient", ctx.patient_id)]
            where = {}
            if ctx.encounter_id and "encounter_id" in spec.model.model_fields and a.get("this_encounter_only", True):
                where["encounter_id"] = ctx.encounter_id
            if k == "definition" and a.get("def_kind"):
                where["def_kind"] = a["def_kind"]
            return h.list(actor, k, pid, **filters, **where)[: int(a.get("limit", 50))]

        def get(actor, a, ctx):
            rec = h.get(actor, k, a["id"])
            self._in_context(ctx, rec)
            return rec

        def create(actor, a, ctx):
            return h.create(actor, k, self._bind(ctx, dict(a), spec))

        def update(actor, a, ctx):
            self._in_context(ctx, h.get(actor, k, a["id"]))
            return h.update(actor, k, a["id"], a.get("patch") or {})

        def transition(actor, a, ctx):
            self._in_context(ctx, h.get(actor, k, a["id"]))
            return h.transition(actor, k, a["id"], a["to"], a.get("reason"))

        def propose(actor, a, ctx):
            if a.get("op", "create") == "create":
                return h.propose(actor, "create", k, self._bind(ctx, dict(a.get("data") or {}), spec),
                                 rationale=a.get("rationale"))
            self._in_context(ctx, h.get(actor, k, a["target_id"]))
            return h.propose(actor, a["op"], k, a.get("data") or {}, target_id=a["target_id"],
                             to_state=a.get("to"), rationale=a.get("rationale"))

        list_props = {"status": {"type": "string", "enum": list(spec.states)}, "limit": {"type": "integer"}}
        if k == "definition":
            list_props["def_kind"] = {"type": "string", "enum": sorted(DEF_CONFIGS)}
        if "encounter_id" in spec.model.model_fields:
            list_props["this_encounter_only"] = {"type": "boolean"}
        self._add(Tool(f"{k}_list", f"List {label} records in this context. {spec.summary}", _obj(list_props),
                       scopes, "clinical_api", lst, k, "list"))
        self._add(Tool(f"{k}_get", f"Read one {label}.", _obj(id_prop, ["id"]), scopes, "clinical_api", get, k, "get"))
        if k in ("proposal",):
            return
        clinical = " Clinical: a clinician must do this." if spec.clinical is True else ""
        self._add(Tool(f"{k}_create", f"Create a {label}. {spec.summary}{clinical}", _schema(spec.api_create_model),
                       scopes, "clinical_api", create, k, "create"))
        self._add(Tool(f"{k}_update", f"Change fields of a {label} (not allowed once {sorted(spec.frozen_states)}).",
                       _obj({**id_prop, "patch": _schema(spec.update_model)}, ["id", "patch"]),
                       scopes, "clinical_api", update, k, "update"))
        if spec.transitions:
            moves = "; ".join(f"{a}->{'/'.join(b)}" for a, b in spec.transitions.items())
            self._add(Tool(f"{k}_transition", f"Move a {label} to another state ({moves}).",
                           _obj({**id_prop, "to": {"type": "string", "enum": list(spec.states)},
                                 "reason": {"type": "string"}}, ["id", "to"]),
                           scopes, "clinical_api", transition, k, "transition"))
        self._add(Tool(f"{k}_propose", f"Propose creating or moving a {label}; a clinician accepts or rejects it.",
                       _obj({"op": {"type": "string", "enum": ["create", "transition", "update"]},
                             "data": {"type": "object"}, "target_id": {"type": "string"},
                             "to": {"type": "string", "enum": list(spec.states)}, "rationale": {"type": "string"}},
                            ["op", "rationale"]),
                       scopes, "clinical_api", propose, k, "propose"))

    def _add(self, t: Tool):
        self.tools[t.name] = t

    # ───────────────────────── harness tools ─────────────────────────
    def _harness_tools(self):
        h = self.h
        P = ("patient", "encounter")

        def need_pid(ctx, a):
            pid = ctx.patient_id or a.get("patient_id")
            if not pid:
                raise Invalid("patient_id is required")
            return pid

        def fetch(actor, a, ctx):
            pid = need_pid(ctx, a)
            codes = set(a.get("codes") or [])
            obs = [o for o in h.list(actor, "observation", pid) if o.status != "entered_in_error"
                   and (not codes or o.code in codes)]
            obs.sort(key=lambda o: str(o.effective_at))
            return {"observations": obs[-int(a.get("limit", 100)):],
                    "states": h.current_states(actor, pid),
                    "conditions": [c for c in h.list(actor, "condition", pid) if c.status in ("active", "remission")],
                    "medications": h.list(actor, "medication", pid, status="active"),
                    "careplans": [c for c in h.list(actor, "careplan", pid) if c.status in ("draft", "active")]}

        _OPS = {"gt": lambda x, y: x > y, "ge": lambda x, y: x >= y, "lt": lambda x, y: x < y,
                "le": lambda x, y: x <= y, "eq": lambda x, y: x == y}

        def _num(v):
            try:
                return float(str(v).split("/")[0])
            except (TypeError, ValueError):
                return None

        def cohort(actor, a, ctx):
            """Patients of the site matching criteria on their latest results, conditions or overdue tasks."""
            from datetime import datetime, timezone
            now = datetime.now(timezone.utc)
            patients, obs, conds, tasks, blocked = {}, [], [], [], 0
            want_c = any(c.get("condition") for c in (a.get("criteria") or []))
            want_t = any(c.get("overdue_task") is not None for c in (a.get("criteria") or []))
            for p in h.list(actor, "patient", None) if actor.actor_type != "agent" else [
                    h.get(actor, "patient", d["id"]) for d in h.store.list("patient", actor.site, None)
                    if h._has_consent(actor.site, d["id"], "ai")]:
                if p.status != "active":
                    continue
                try:
                    obs += [o for o in h.list(actor, "observation", p.id) if o.status != "entered_in_error"]
                    conds += [x for x in h.list(actor, "condition", p.id) if x.status in ("active", "remission")] if want_c else []
                    tasks += [t for t in h.list(actor, "task", p.id) if t.status in ("open", "in_progress")] if want_t else []
                    patients[p.id] = p
                except PermissionDenied:
                    blocked += 1
            latest = {}
            for o in sorted(obs, key=lambda o: str(o.effective_at)):
                latest[(o.patient_id, o.code)] = o
            criteria = a.get("criteria") or []
            if not criteria:  # discovery: what can be asked about
                counts = {}
                for (_, code), o in latest.items():
                    counts.setdefault(code, {"code": code, "display": o.display, "unit": o.unit, "patients": 0})["patients"] += 1
                return {"patients": len(patients), "observation_codes": sorted(counts.values(), key=lambda x: -x["patients"])[:80],
                        "note": "Pass criteria to filter, e.g. {code: 'fev1_fvc', op: 'lt', value: 70}."}
            out = []
            for pid, p in patients.items():
                hits, ok_all, ok_any = [], True, False
                for c in criteria:
                    found = None
                    if c.get("code"):
                        q = c["code"].lower()
                        cand = [o for (ppid, code), o in latest.items() if ppid == pid and (q == code.lower() or q in code.lower()
                                or q in (o.display or "").lower())]
                        for o in cand:
                            op = c.get("op", "present")
                            v, ref = _num(o.value), _num(c.get("value"))
                            if op == "present" or (op == "abnormal" and str(o.value).lower() not in ("normal", "false", "0")) or \
                                    (op in _OPS and v is not None and ref is not None and _OPS[op](v, ref)):
                                found = {"code": o.code, "display": o.display, "value": o.value, "unit": o.unit,
                                         "at": str(o.effective_at)[:10]}
                                break
                    elif c.get("condition"):
                        q = c["condition"].lower()
                        m = next((x for x in conds if x.patient_id == pid and (q in x.code.lower() or q in (x.display or "").lower())), None)
                        found = {"condition": m.display or m.code} if m else None
                    elif c.get("overdue_task") is not None:
                        q = str(c["overdue_task"]).lower()
                        m = next((t for t in tasks if t.patient_id == pid and t.due_at and t.due_at < now
                                  and (not q or q in (t.title or "").lower())), None)
                        found = {"overdue_task": m.title, "due": str(m.due_at)[:10]} if m else None
                    if found:
                        hits.append(found)
                        ok_any = True
                    else:
                        ok_all = False
                if (ok_all if a.get("match", "all") == "all" else ok_any):
                    out.append({"patient_id": pid, "name": p.name, "age_years": getattr(p, "age_years", None), "matched": hits})
            return {"matched": len(out), "of": len(patients), "patients": out[: int(a.get("limit", 50))],
                    **({"not_included": f"{blocked} patients without AI consent"} if blocked else {})}

        def summarize(actor, a, ctx):
            pid = need_pid(ctx, a)
            s = h.patient_summary(actor, pid)
            p = s["patient"]
            lines = [f"{p['name']}, {p.get('age')}y {p['gender']}, {p['country']}"]
            for prof in s["profiles"]:
                states = ", ".join(f"{x['state']}" + (f" ({x['condition_code']})" if x.get("condition_code") else "")
                                   for x in prof["states"])
                meas = ", ".join(f"{m['code']}={m['latest']}{m['unit'] or ''}" for m in prof["measurements"] if m["present"])
                absent = [m["code"] for m in prof["measurements"] if not m["present"]]
                lines.append(f"[{prof['profile']['name']}] states: {states or 'none'}; latest: {meas or 'none'}"
                             + (f"; not yet measured: {', '.join(absent)}" if absent else ""))
            lines.append(f"Pending actions: {len(s['pending_actions'])}")
            text = "\n".join(lines)
            if h.llm and a.get("prose"):
                text = h.llm.complete("Summarise this patient for a clinician in 5 lines. Do not invent facts.",
                                      json.dumps(s, default=str))
            return {"summary": text, "structured": s}

        def extract(actor, a, ctx):
            pid = need_pid(ctx, a)
            text = a["text"]
            if h.llm:
                schema = {"type": "object", "properties": {"observations": {"type": "array", "items": {
                    "type": "object", "properties": {"code": {"type": "string"}, "display": {"type": "string"},
                                                     "value": {}, "unit": {"type": "string"}}, "required": ["code", "value"]}}}}
                found = (h.llm.complete("Extract clinical observations as coded values. Use the vocabulary given.",
                                        json.dumps({"text": text, "vocabulary": self._vocabulary(actor)}), schema)
                         or {}).get("observations", [])
            else:
                found = self._rule_extract(actor, text)
            props = [h.propose(actor, "create", "observation",
                               {"patient_id": pid, "code": f["code"], "display": f.get("display"), "value": f["value"],
                                "unit": f.get("unit"), "source_kind": a.get("source_kind"), "source_id": a.get("source_id"),
                                "encounter_id": ctx.encounter_id},
                               rationale=f"Extracted from text: {f.get('evidence', '')}".strip())
                     for f in found] if a.get("propose", True) else []
            return {"extracted": found, "proposals": props}

        def evidence(actor, a, ctx):
            q = a["query"]
            fallback_note = None
            if h.evidence_provider:
                try:
                    results = h.evidence_provider.search(q, int(a.get("limit", 5)))
                    out = {"source": "evidence_provider", "results": results}
                    last = getattr(h.evidence_provider, "last", None)   # the cited answer, when the provider gives one
                    if isinstance(last, dict):
                        out.update({k: last.get(k) for k in ("answer", "citations", "verification", "refusal", "refusal_code")})
                    return out
                except Exception as e:  # provider down or not enabled: fall back to the pack's own evidence
                    fallback_note = f"Evidence provider unavailable ({getattr(e, 'code', type(e).__name__)}); pack evidence only."
            words = [w for w in re.findall(r"\w+", q.lower()) if len(w) > 2]
            hits = []
            for d in h.store.list("definition", actor.site, None):
                blob = json.dumps({k: d.get(k) for k in ("name", "description")} | {"config": {
                    k: d["config"].get(k) for k in ("pico", "evidence") if d["config"].get(k)}}).lower()
                score = sum(w in blob for w in words)
                if score and (d["config"].get("evidence") or d["config"].get("pico")):
                    hits.append({"score": score, "definition": f"{d['def_kind']}:{d['key']}", "name": d["name"],
                                 "pico": d["config"].get("pico"), "evidence": d["config"].get("evidence")})
            hits.sort(key=lambda x: -x["score"])
            return {"source": "pack_definitions", "results": hits[: int(a.get("limit", 5))],
                    "note": fallback_note or (None if hits else "No evidence provider connected and no pack evidence matched.")}

        svc = getattr(h, "clinical_services", None)

        def _unavailable(e):
            return {"available": False, "code": getattr(e, "code", type(e).__name__),
                    "note": "This clinical model is not available here; continue with the record and the other tools."}

        def _case_text(actor, ctx, a):
            text = (a.get("text") or "").strip()
            if a.get("include_record", True) and (ctx.patient_id or a.get("patient_id")):
                rec = summarize(actor, {"patient_id": a.get("patient_id")}, ctx)["summary"]
                text = (rec + ("\n\n" + text if text else "")).strip()
            return text

        def case_workup(actor, a, ctx):
            pid = ctx.patient_id or a.get("patient_id")
            key = f"{actor.site}:{pid}" if pid else None
            first = a.get("new_case") or not (a.get("session_id") or (key and svc._session(key)))
            text = _case_text(actor, ctx, a) if first else (a.get("text") or "")
            try:
                return {"available": True, **svc.case_workup(text, a.get("observations"), key, a.get("session_id"),
                                                            a.get("provider_scope"), bool(a.get("new_case")), a.get("mode"))}
            except ClinicalServiceError as e:
                return _unavailable(e)

        def cards(actor, a, ctx):
            try:
                return {"available": True, **svc.decision_cards(_case_text(actor, ctx, a), a.get("observations"),
                                                                a.get("provider_scope"))}
            except ClinicalServiceError as e:
                return _unavailable(e)

        def entities(actor, a, ctx):
            pid = ctx.patient_id or a.get("patient_id")
            try:
                out = svc.extract(a["text"])
            except ClinicalServiceError as e:
                return {**_unavailable(e), "fallback": extract(actor, a, ctx) if pid else None}
            props, medicines, skipped = [], [], []
            if pid and a.get("propose", True):
                for ent in out["entities"]:
                    concept = ent.get("concept") or {}
                    codes = ent.get("codes") or ent.get("coding") or []
                    first = codes[0] if codes else {}
                    code = str(first.get("code") or concept.get("id") or ent.get("text"))
                    common = {"patient_id": pid, "code": code, "display": concept.get("name") or ent.get("text"),
                              "system": first.get("system") or (getattr(svc, "SYSTEM", None) if concept.get("id") else None)}
                    why = f"Extracted from {a.get('source_kind') or 'text'}: \"{ent.get('text', '')}\" ({ent.get('status', 'present')})"
                    cat, kind, status = ent.get("category"), concept.get("kind"), ent.get("status", "present")
                    try:
                        if cat == "drug" or kind == "drug":
                            medicines.append({"name": concept.get("name") or ent.get("text"), "as_said": ent.get("text")})
                        elif kind in ("condition", "disorder", "disease") and status == "present":
                            props.append(h.propose(actor, "create", "condition", {**common, "verification": "provisional",
                                                   "encounter_id": ctx.encounter_id, "notes": why}, rationale=why))
                        elif cat == "measurement" and ent.get("value") is not None and status != "absent":
                            props.append(h.propose(actor, "create", "observation", {
                                **common, "value": ent.get("value"), "unit": ent.get("unit"), "source_kind": a.get("source_kind"),
                                "source_id": a.get("source_id"), "encounter_id": ctx.encounter_id}, rationale=why))
                        elif status in ("present", "absent") and cat in ("symptom", "sign", "finding", "complaint", "history", None):
                            props.append(h.propose(actor, "create", "observation", {
                                **common, "value": status == "present", "source_kind": a.get("source_kind"),
                                "source_id": a.get("source_id"), "encounter_id": ctx.encounter_id,
                                **({"perceived_by": "patient"} if a.get("source_kind") in ("conversation", "ai_interview") else {})},
                                rationale=why))
                        else:
                            skipped.append(ent.get("text"))
                    except Invalid as e:
                        skipped.append(f"{ent.get('text')}: {str(e)[:80]}")
            return {"available": True, **out, "proposals": props, "medicines_mentioned": medicines, "not_proposed": skipped}

        def any_model(actor, a, ctx):
            text = _case_text(actor, ctx, a)
            try:
                return {"available": True, **svc.run(a["model"], text, a.get("params"))}
            except ClinicalServiceError as e:
                fb = next((v for k, v in _LLM_FALLBACKS.items() if a["model"].lower().replace("_", "-").endswith(k)), None)
                if fb and h.llm:  # not granted to this key: the site's own model does it, same output shape
                    system, schema = fb
                    out = h.llm.complete(system, text, schema) or {}
                    return {"available": True, "model": a["model"], "via": "site_model", "code": e.code,
                            "lines": [], "content": None, "result": out}
                return _unavailable(e)

        def reasoning(actor, a, ctx):
            pid = need_pid(ctx, a)
            facts = dict(h.patient_facts(actor, pid))
            matches = []
            for d in h.store.list("definition", actor.site, None, def_kind="cohort"):
                rule = d["config"].get("rule")
                if d["status"] == "published" and rule and h._rule(rule, h.patient_facts(actor, pid)):
                    matches.append(d["key"])
            context = {"question": a.get("question"), "facts": facts, "matching_cohorts": sorted(set(matches)),
                       "pending_actions": h.pending_actions(actor, pid)}
            if not h.llm:
                return {"mode": "deterministic", "context": context,
                        "note": "Connect an LLMProvider for narrative reasoning. Suggestions here are rule-based only."}
            schema = {"type": "object", "properties": {"assessment": {"type": "string"}, "suggestions": {
                "type": "array", "items": {"type": "object", "properties": {
                    "kind": {"type": "string"}, "data": {"type": "object"}, "rationale": {"type": "string"}},
                    "required": ["kind", "data", "rationale"]}}}, "required": ["assessment"]}
            out = h.llm.complete("You support a clinician. Reason step by step from the facts only. Suggest, never decide.",
                                 json.dumps(_dump(context), default=str), schema) or {}
            props = []
            for s in out.get("suggestions", []):
                if s.get("kind") in SPECS:
                    props.append(h.propose(actor, "create", s["kind"], {**s.get("data", {}), "patient_id": pid},
                                           rationale=s.get("rationale")))
            return {"mode": "llm", "assessment": out.get("assessment"), "proposals": props}

        def generate(actor, a, ctx):
            kind = a["def_kind"]
            schema = h.definition_schema(kind)
            if not h.llm:
                return {"needs_llm": True, "def_kind": kind, "schema": schema,
                        "note": "No LLMProvider connected: fill this schema and create the definition yourself."}
            cfg = h.llm.complete(f"Write a Clinestra '{kind}' definition config. Return JSON matching the schema.",
                                 a["brief"], schema)
            cfg = h._validate_config(kind, cfg)
            data = {"def_kind": kind, "key": a["key"], "name": a.get("name") or a["key"], "config": cfg,
                    "description": a["brief"][:500]}
            if actor.actor_type == "agent":
                return {"proposal": h.propose(actor, "create", "definition", data,
                                              rationale="Generated definition draft")}
            return {"definition": h.create(actor, "definition", data)}

        reg = [
            Tool("fetch_clinical_data", "Observations (optionally filtered by codes), current clinical states, active "
                 "conditions, medications and careplans for the patient in context.",
                 _obj({"codes": {"type": "array", "items": {"type": "string"}}, "limit": {"type": "integer"},
                       "patient_id": {"type": "string"}}), P, "harness", fetch),
            Tool("summarize_patient", "Summary built from the patient's health profiles: states, latest measurements, "
                 "what is not yet measured, pending actions.",
                 _obj({"prose": {"type": "boolean"}, "patient_id": {"type": "string"}}), P, "harness", summarize),
            Tool("extract_observations", "Extract coded observations from free text (a note, a transcript). Each one "
                 "becomes a proposal for a clinician to accept.",
                 _obj({"text": {"type": "string"}, "source_kind": {"type": "string"}, "source_id": {"type": "string"},
                       "propose": {"type": "boolean"}, "patient_id": {"type": "string"}}, ["text"]),
                 P, "harness", extract),
            Tool("clinical_reasoning", "Gather the facts, matching cohorts, pending actions for a "
                 "question; with an LLM, reason over them and propose (never perform) actions.",
                 _obj({"question": {"type": "string"}, "patient_id": {"type": "string"}}, ["question"]),
                 P, "harness", reasoning),
            Tool("pending_actions", "What is waiting for this patient (open tasks, due care actions, pending assessments "
                 "and proposals), each with its performer. When talking to the patient, pass performer 'patient': staff "
                 "work and proposals under review are not theirs to act on.",
                 _obj({"patient_id": {"type": "string"}, "performer": {"type": "string", "enum": ["patient", "care_team"]}}),
                 P, "harness",
                 lambda actor, a, ctx: [x for x in h.pending_actions(actor, need_pid(ctx, a))
                                        if not a.get("performer") or x.get("performer") == a["performer"]]),
            Tool("cohort_query", "Population questions across the site's patients: who has a latest result matching a "
                 "threshold (code + op gt/ge/lt/le/eq/present/abnormal + value), an active condition, or an overdue task. "
                 "Call with no criteria first to see which result codes exist. Returns names and the matching values.",
                 _obj({"criteria": {"type": "array", "items": {"type": "object", "properties": {
                     "code": {"type": "string"}, "op": {"type": "string", "enum": ["gt", "ge", "lt", "le", "eq", "present", "abnormal"]},
                     "value": {}, "condition": {"type": "string"}, "overdue_task": {"type": "string"}}}},
                     "match": {"type": "string", "enum": ["all", "any"]}, "limit": {"type": "integer"}}),
                 ("setting", "general"), "harness", cohort),
            Tool("fetch_evidence", "Look up evidence for a clinical question (evidence provider, else pack PICO/evidence). "
                 "When the result has an answer with [n] markers, keep the markers in your reply and end with a Sources list "
                 "(n. title, year, PMID or link, certainty). Never state evidence without its source.",
                 _obj({"query": {"type": "string"}, "limit": {"type": "integer"}}, ["query"]),
                 CONTEXTS, "harness", evidence),
            Tool("definition_schema", "JSON schema of a definition kind's config (to write templates).",
                 _obj({"def_kind": {"type": "string", "enum": sorted(DEF_CONFIGS)}}, ["def_kind"]),
                 ("setting", "general"), "harness", lambda actor, a, ctx: h.definition_schema(a["def_kind"])),
            Tool("generate_definition", "Generate a config/template (cohort, protocol, note page, journey, assessment "
                 "...) from a brief. Agents get a proposal; people get a draft definition.",
                 _obj({"def_kind": {"type": "string", "enum": sorted(DEF_CONFIGS)}, "key": {"type": "string"},
                       "name": {"type": "string"}, "brief": {"type": "string"}}, ["def_kind", "key", "brief"]),
                 ("setting", "general"), "harness", generate),
        ]
        if svc is not None:
            obs = {"type": "array", "items": {"type": "object", "properties": {
                "text": {"type": "string"}, "concept_id": {"type": "string"}, "present": {"type": "boolean"}}}}
            scope = {"type": "array", "items": {"type": "string", "enum": ["ask", "examine", "measure", "test"]}}
            reg += [
                Tool("case_workup", "Case work-up for the patient in context: problems, possible conditions (unranked, "
                     "must-not-miss flagged), missing observations to check and next best actions (ask, examine, measure, "
                     "test), each with references. The first call sends the record; later calls send only what is new "
                     "(text, or observations such as a missing observation answered present or absent) and the case is "
                     "re-planned. Suggestions only: propose any task or order for a clinician to accept.",
                     _obj({"text": {"type": "string"}, "observations": obs, "provider_scope": scope,
                           "new_case": {"type": "boolean"}, "session_id": {"type": "string"},
                           "include_record": {"type": "boolean"}, "patient_id": {"type": "string"},
                           "mode": {"type": "string", "enum": ["high_speed", "balanced", "high_trust"]}}),
                     P, "harness", case_workup),
                Tool("decision_cards", "Evidence-based decision cards (CDS Hooks) for the case: emergency rule-outs, "
                     "contraindications and interactions, diagnostic work-up and documentation gaps, as critical, warning "
                     "or info alerts with sources. Add planned medicines or new findings in text.",
                     _obj({"text": {"type": "string"}, "observations": obs, "provider_scope": scope,
                           "include_record": {"type": "boolean"}, "patient_id": {"type": "string"}}),
                     CONTEXTS, "harness", cards),
                Tool("extract_entities", "Extract coded clinical entities (SNOMED CT / ICD-11) from text such as a "
                     "conversation or transcript. Measured values become observation proposals for a clinician.",
                     _obj({"text": {"type": "string"}, "source_kind": {"type": "string"}, "source_id": {"type": "string"},
                           "propose": {"type": "boolean"}, "patient_id": {"type": "string"}}, ["text"]),
                     CONTEXTS, "harness", entities),
                Tool("clinical_model", "Run another clinical model on the case or a text. Purposes care-plan and triage always work when the site has a "
                     "model of its own. When a model is not available, continue without it.",
                     _obj({"model": {"type": "string", "description": "Model id, or a purpose: care-plan, triage"}, "text": {"type": "string"},
                           "params": {"type": "object"}, "include_record": {"type": "boolean"},
                           "patient_id": {"type": "string"}}, ["model"]),
                     CONTEXTS, "harness", any_model),
            ]
        offers = getattr(svc, "offers", None)   # a service may leave some of its tools out
        for t in reg:
            if offers and t.name in ("case_workup", "decision_cards", "extract_entities") and not offers(t.name):
                continue
            self._add(t)

    # ───────────────────────── deterministic extraction ─────────────────────────
    def _vocabulary(self, actor: Actor) -> List[dict]:
        vocab: Dict[str, dict] = {}
        for d in self.h.store.list("definition", actor.site, None):
            for b in d["config"].get("blocks", []) + d["config"].get("fields", []):
                if b.get("observation_code"):
                    vocab.setdefault(b["observation_code"], {"code": b["observation_code"], "label": b["label"],
                                                             "unit": b.get("unit")})
            if d["def_kind"] == "assessment" and d["config"].get("observation_code"):
                vocab.setdefault(d["config"]["observation_code"], {"code": d["config"]["observation_code"],
                                                                   "label": d["name"], "unit": None})
        return list(vocab.values())

    def _rule_extract(self, actor: Actor, text: str) -> List[dict]:
        found = []
        bp = re.search(r"\bBP\b[^\d]{0,10}(\d{2,3})\s*/\s*(\d{2,3})", text, re.I)
        if bp:
            found += [{"code": "bp_systolic", "value": float(bp.group(1)), "unit": "mmHg", "evidence": bp.group(0)},
                      {"code": "bp_diastolic", "value": float(bp.group(2)), "unit": "mmHg", "evidence": bp.group(0)}]
        taken = {f["code"] for f in found}
        for v in self._vocabulary(actor):
            if v["code"] in taken:
                continue
            label = v["label"].split("(")[0].strip()
            names = {label, label.split(" ")[0], v["code"].replace("_", " "), v["code"].split("_")[0]}
            for n in sorted(names, key=len, reverse=True):
                if len(n) < 3:
                    continue
                m = re.search(rf"\b{re.escape(n)}\b[^\d\n]{{0,12}}(-?\d+(?:\.\d+)?)", text, re.I)
                if m:
                    found.append({"code": v["code"], "display": v["label"], "value": float(m.group(1)),
                                  "unit": v.get("unit"), "evidence": m.group(0)})
                    break
        return found
