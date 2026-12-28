"""Error context collection, diagnosis through the provider, and response validation.

Security note: log content is UNTRUSTED data. It is placed in a delimited block in the prompt and
is not to be followed as instructions; the real defense is not here but in policy.py:
whatever the AI says, only validated, allowed, event-related actions get through.

The existing Agent (the loop with file/shell tools) is deliberately NOT used: giving shell access to
a background model exposed to text from logs is an injection surface. Instead, the provider's chat
interface is called with a single "submit_diagnosis" schema tool; that tool is never executed,
it only captures structured output."""

import json
import re
from dataclasses import dataclass, field
from typing import List, Optional

from .. import constant
from .actions import ACTION_TYPES, Action, ActionError, parse_action
from .redact import safe

MAX_ACTIONS = 3
SEVERITIES = ("info", "warning", "critical")

DIAG_SYSTEM_PROMPT = constant.DIAG_SYSTEM_PROMPT

DIAGNOSIS_TOOL = {
    "name": "submit_diagnosis",
    "description": constant.DIAG_TOOL_DESCRIPTION,
    "parameters": {
        "type": "object",
        "properties": {
            "summary": {"type": "string", "description": constant.DIAG_SUMMARY_DESCRIPTION},
            "root_cause": {"type": "string", "description": constant.DIAG_ROOT_CAUSE_DESCRIPTION},
            "severity": {"type": "string", "enum": list(SEVERITIES)},
            "confidence": {"type": "number", "description": constant.DIAG_CONFIDENCE_DESCRIPTION},
            "actions": {
                "type": "array",
                "description": constant.DIAG_ACTIONS_DESCRIPTION,
                "items": {
                    "type": "object",
                    "properties": {
                        "type": {"type": "string", "enum": list(ACTION_TYPES)},
                        "unit": {"type": "string", "description": constant.DIAG_UNIT_DESCRIPTION},
                        "path": {"type": "string", "description": constant.DIAG_PATH_DESCRIPTION},
                        "old_string": {"type": "string"},
                        "new_string": {"type": "string"},
                        "reason": {"type": "string"},
                    },
                    "required": ["type"],
                },
            },
        },
        "required": ["summary", "severity", "actions"],
    },
}


WEB_ADDENDUM = constant.DIAG_WEB_ADDENDUM


class DiagnosisError(Exception):
    """The AI response does not match the schema / cannot be used."""


@dataclass
class Diagnosis:
    summary: str
    root_cause: str
    severity: str
    confidence: float
    actions: List[Action] = field(default_factory=list)
    rejected: List[str] = field(default_factory=list)  # why invalid actions were dropped

    def to_json(self) -> str:
        return json.dumps({
            "summary": self.summary, "root_cause": self.root_cause, "severity": self.severity,
            "confidence": self.confidence, "actions": [a.to_dict() for a in self.actions],
            "rejected": self.rejected,
        }, ensure_ascii=False)


def _extract_json(text: str) -> Optional[dict]:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                try:
                    obj = json.loads(text[start:i + 1])
                except json.JSONDecodeError:
                    return None
                return obj if isinstance(obj, dict) else None
    return None


def parse_diagnosis(raw) -> Diagnosis:
    """Validate raw AI output (dict or JSON text). Raises DiagnosisError if broken.
    Individual invalid actions are dropped (listed in rejected); a broken response itself is an error."""
    if isinstance(raw, str):
        raw = _extract_json(raw)
    if not isinstance(raw, dict):
        raise DiagnosisError(constant.DIAG_NOT_JSON)
    summary = raw.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise DiagnosisError(constant.DIAG_SUMMARY_MISSING)
    severity = raw.get("severity")
    if severity not in SEVERITIES:  # required field: the response is broken if it is missing or invalid
        raise DiagnosisError(constant.DIAG_BAD_SEVERITY.format(str(severity)[:30]))
    root = raw.get("root_cause", "")
    root = root if isinstance(root, str) else ""
    conf = raw.get("confidence", 0.0)
    if isinstance(conf, bool) or not isinstance(conf, (int, float)):
        conf = 0.0
    conf = max(0.0, min(1.0, float(conf)))
    acts = raw.get("actions")
    if not isinstance(acts, list):
        raise DiagnosisError(constant.DIAG_ACTIONS_MISSING)
    diag = Diagnosis(safe(summary, 600, False), safe(root, 800, False), severity, conf)
    for i, a in enumerate(acts):
        if len(diag.actions) >= MAX_ACTIONS:
            diag.rejected.append(constant.DIAG_ACTION_LIMIT.format(i, MAX_ACTIONS))
            continue
        try:
            diag.actions.append(parse_action(a))
        except ActionError as e:
            diag.rejected.append(f"#{i}: {e}")
    return diag


# ---- context collection -------------------------------------------------------------------

def _fmt_logs(entries: List[dict], max_chars: int) -> str:
    lines = []
    for e in entries:
        lines.append(f"[{e['priority']}] {e['ident']}: {e['message']}")
    return safe("\n".join(lines), max_chars, keep_tail=True)


def collect_context(event: dict, platform, cfg, window_seconds: Optional[int] = None) -> str:
    """Context text for an event. Sensitive data is filtered and the total size is limited.
    A collection failure does not empty the context; it is added as an error line."""
    parts = [constant.CONTEXT_EVENT_KIND.format(event['kind']), constant.CONTEXT_SEVERITY.format(event['severity']), constant.CONTEXT_SUMMARY.format(safe(event['summary'], 500, False))]
    unit = event.get("unit") or ""
    if unit:
        try:
            props = platform.services.show(unit)
            keep = {k: props[k] for k in ("ActiveState", "SubState", "Result", "NRestarts", "ExecMainStatus", "LoadState") if k in props}
            parts.append(constant.CONTEXT_SERVICE_STATE.format(unit, json.dumps(keep, ensure_ascii=False)))
        except Exception as e:
            parts.append(constant.CONTEXT_STATE_UNAVAILABLE.format(safe(str(e), 200, False)))
        try:
            logs = platform.logs.tail(unit, cfg.journal_lines, window_seconds)
            parts.append(constant.CONTEXT_RECENT_LOGS + _fmt_logs(logs, cfg.journal_max_chars).replace(constant.DATA_END, "") + "\n" + constant.DATA_END)
        except Exception as e:
            parts.append(constant.CONTEXT_LOGS_UNAVAILABLE.format(safe(str(e), 200, False)))
    try:
        detail = json.loads(event.get("detail") or "{}")
    except (TypeError, ValueError):
        detail = {}
    if detail.get("disk"):
        parts.append(f"Disk: {json.dumps(detail['disk'])}")
    if detail.get("sample"):
        parts.append(constant.CONTEXT_SAMPLE_ERROR + safe(str(detail["sample"]), 500, False).replace(constant.DATA_END, "") + "\n" + constant.DATA_END)
    try:
        disks = platform.probe.disk_usage(cfg.disk_mounts)
        parts.append(constant.CONTEXT_DISK_USAGE + ", ".join(f"{d['mount']} %{d['percent']}" for d in disks))
    except Exception:
        pass
    text = "\n".join(parts)
    return safe(text, cfg.context_max_chars, keep_tail=False)


class Diagnoser:
    """Produces a diagnosis through the provider interface (provider independent).
    If `searcher` is given (opt-in), the model may run a limited number of web searches."""

    def __init__(self, provider, searcher=None):
        self.provider = provider
        self.searcher = searcher

    def diagnose(self, context: str) -> Diagnosis:
        from .websearch import SEARCH_TOOL

        history = [{"role": "user", "content": constant.DIAGNOSE_REQUEST.format(context)}]
        rounds = self.searcher.max_rounds if self.searcher else 0
        system = DIAG_SYSTEM_PROMPT + (WEB_ADDENDUM if rounds else "")
        tools = [DIAGNOSIS_TOOL] + ([SEARCH_TOOL] if rounds else [])

        for turn in range(rounds + 1):
            result = self.provider.chat(system, history, tools)
            calls = result.tool_calls or []
            for tc in calls:
                if tc.name == DIAGNOSIS_TOOL["name"]:
                    return parse_diagnosis(tc.arguments)
            if not calls:
                return parse_diagnosis(result.text)  # some models return the JSON as text
            if turn < rounds and all(tc.name == SEARCH_TOOL["name"] for tc in calls):
                outputs = [self.searcher.search((tc.arguments or {}).get("query")) for tc in calls]
                self.provider.append_tool_results(history, result.raw_assistant_message, calls, outputs)
                if turn + 1 == rounds:
                    tools = [DIAGNOSIS_TOOL]  # last round: only a diagnosis can be submitted now
                continue
            raise DiagnosisError(constant.DIAG_UNEXPECTED_TOOL.format(calls[0].name[:40]))
        raise DiagnosisError(constant.DIAG_ROUNDS_EXHAUSTED)
