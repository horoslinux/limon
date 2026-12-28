"""Plain-dict views of stored events and tasks, shared by the daemon (IPC) and the offline CLI."""

import json

from .store import Store

_EVENT_KEYS = ("id", "kind", "unit", "severity", "summary", "status", "count", "first_seen", "last_seen", "note")


def event_view(event: dict) -> dict:
    try:
        diagnosis = json.loads(event["diagnosis"]) if event["diagnosis"] else {}
    except ValueError:
        diagnosis = {}
    view = {key: event[key] for key in _EVENT_KEYS}
    view.update(diagnosis=diagnosis.get("summary", ""), root_cause=diagnosis.get("root_cause", ""))
    return view


def approval_view(store: Store, task: dict) -> dict:
    event = store.get_event(task["event_id"]) or {}
    return {"id": task["id"], "action": json.loads(task["action"]), "risk": task["risk"], "reasons": task["reasons"],
            "event": event.get("summary", ""), "expires": task["expires"], "created": task["created"]}
