"""Typed actions. The AI may only propose verifiable actions that match this schema;
there are no free-text commands."""

import hashlib
import json
import os
import re
from dataclasses import dataclass

from .. import constant

UNIT_RE = re.compile(r"^[A-Za-z0-9:_.@\-]{1,200}\.(service|timer|socket|path|mount)$")
MAX_EDIT_CHARS = 20_000

ACTION_TYPES = ("report_only", "reset_failed", "restart_service", "edit_file")


class ActionError(ValueError):
    pass


@dataclass(frozen=True)
class Action:
    type: str
    unit: str = ""
    path: str = ""
    old_string: str = ""
    new_string: str = ""
    reason: str = ""

    def canonical(self) -> dict:
        d = {"type": self.type}
        if self.type in ("reset_failed", "restart_service"):
            d["unit"] = self.unit
        elif self.type == "edit_file":
            d.update(path=self.path, old_string=self.old_string, new_string=self.new_string)
        return d

    def digest(self) -> str:
        """Fingerprint the approval is bound to: if the action changes, the approval is void."""
        blob = json.dumps(self.canonical(), sort_keys=True, ensure_ascii=False).encode()
        return hashlib.sha256(blob).hexdigest()

    def describe(self) -> str:
        if self.type == "report_only":
            return constant.ACTION_REPORT_ONLY
        if self.type in ("reset_failed", "restart_service"):
            return f"{self.type} {self.unit}"
        if self.type == "edit_file":
            return constant.ACTION_EDIT_FILE.format(self.path, len(self.old_string), len(self.new_string))
        return self.type

    def to_dict(self) -> dict:
        d = self.canonical()
        d["reason"] = self.reason
        return d


def _s(raw: dict, key: str, limit: int = 1000) -> str:
    v = raw.get(key, "")
    if v is None:
        return ""
    if not isinstance(v, str):
        raise ActionError(constant.ACTION_FIELD_NOT_TEXT.format(key))
    if len(v) > limit:
        raise ActionError(constant.ACTION_FIELD_TOO_LONG.format(key))
    return v


def parse_action(raw) -> Action:
    """Validate a raw (AI-supplied) dict; raise ActionError if it is invalid."""
    if not isinstance(raw, dict):
        raise ActionError(constant.ACTION_NOT_OBJECT)
    atype = raw.get("type")
    if atype not in ACTION_TYPES:
        raise ActionError(constant.ACTION_TYPE_NOT_ALLOWED.format(str(atype)[:40]))
    reason = _s(raw, "reason", 500)
    if atype == "report_only":
        return Action(type=atype, reason=reason)
    if atype in ("reset_failed", "restart_service"):
        unit = _s(raw, "unit", 200)
        if not UNIT_RE.match(unit):
            raise ActionError(constant.ACTION_INVALID_SERVICE.format(unit[:60]))
        return Action(type=atype, unit=unit, reason=reason)
    # edit_file
    path = _s(raw, "path", 4096)
    old, new = _s(raw, "old_string", MAX_EDIT_CHARS), _s(raw, "new_string", MAX_EDIT_CHARS)
    if not path or "\x00" in path or not os.path.isabs(path):
        raise ActionError(constant.ACTION_PATH_REQUIRED)
    if not old:
        raise ActionError(constant.ACTION_OLD_STRING_EMPTY)
    if old == new:
        raise ActionError(constant.ACTION_STRINGS_IDENTICAL)
    return Action(type=atype, path=path, old_string=old, new_string=new, reason=reason)
