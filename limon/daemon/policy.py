"""Local policy engine: whatever the AI proposes, the final word is here.

Verdict: DENY | APPROVAL (user approval required) | AUTO (run without approval).
danger.py is kept as an extra signal and is not the only boundary: the real limits are the typed
action list, the event-related target check, protected units, path roots and rate limits."""

import os
import time
from dataclasses import dataclass, field
from typing import Callable, List, Optional

from .. import constant
from .. import danger
from .actions import Action
from .config import DaemonConfig
from .matching import matches_any
from .store import Store

DENY, APPROVAL, AUTO = "deny", "approval", "auto"

_BASE_RISK = {"report_only": 0, "reset_failed": 1, "restart_service": 3, "edit_file": 7}

# patterns edit_file never touches (even inside an allowed root)
_NEVER_EDIT = ("/.ssh/", "/.gnupg/", "/.aws/", "/.config/limon/", "/shadow", "/sudoers", "/etc/passwd")


@dataclass
class Decision:
    verdict: str
    risk: int
    reasons: List[str] = field(default_factory=list)

    def describe(self) -> str:
        return "; ".join(self.reasons) if self.reasons else "—"


def normalize_path(path: str) -> str:
    """Canonical path with symlinks and '..' components resolved."""
    return os.path.realpath(os.path.abspath(path))


def path_in_roots(path: str, roots: List[str]) -> bool:
    real = normalize_path(path)
    for r in roots:
        root = normalize_path(r)
        if real == root or real.startswith(root.rstrip(os.sep) + os.sep):
            return True
    return False


class Policy:
    def __init__(self, cfg: DaemonConfig, store: Store, clock: Callable[[], float] = time.time):
        self.cfg, self.store, self.clock = cfg, store, clock

    def evaluate(self, action: Action, event: dict, allowed_targets: Optional[List[str]] = None) -> Decision:
        cfg = self.cfg
        risk = _BASE_RISK.get(action.type, 10)
        reasons: List[str] = []

        if action.type == "report_only":
            return Decision(AUTO, 0, [constant.POLICY_REPORT_ONLY])
        if cfg.mode == "off":
            return Decision(DENY, risk, [constant.POLICY_MODE_OFF])

        if action.type in ("reset_failed", "restart_service"):
            unit = action.unit
            targets = allowed_targets if allowed_targets is not None else ([event["unit"]] if event.get("unit") else [])
            if unit not in targets:
                return Decision(DENY, risk, [constant.POLICY_UNRELATED_UNIT.format(unit, targets or constant.NONE_LABEL)])
            if matches_any(unit, ["limon-daemon*"]):
                return Decision(DENY, risk, [constant.POLICY_SELF_RESTART])
            risk = max(risk, danger.assess_command(f"systemctl restart {unit}").score)
            protected = matches_any(unit, cfg.protected_units)
            if protected:
                risk = max(risk, 6)
                reasons.append(constant.POLICY_PROTECTED_UNIT.format(unit))
        elif action.type == "edit_file":
            protected = True  # file editing is never automatic
            if not cfg.allowed_roots:
                return Decision(DENY, risk, [constant.POLICY_EDIT_DISABLED])
            real = normalize_path(action.path)
            if not path_in_roots(real, cfg.allowed_roots):
                return Decision(DENY, risk, [constant.PATH_OUTSIDE_ROOTS.format(real)])
            # use '/' separators so the same rule works on Windows and POSIX
            real_slash = real.replace("\\", "/")
            if any(p in real_slash + "/" or real_slash.endswith(p) for p in _NEVER_EDIT):
                return Decision(DENY, risk, [constant.POLICY_SENSITIVE_FILE.format(real)])
            risk = max(risk, danger.assess_file_write(real, is_overwrite=True).score)
            reasons.append(constant.POLICY_CONTENT_CHANGE)
        else:
            return Decision(DENY, risk, [constant.POLICY_UNKNOWN_ACTION.format(action.type)])

        # loop / rate limits
        now = self.clock()
        if event.get("fix_attempts", 0) >= cfg.max_fix_attempts_per_event:
            return Decision(DENY, risk, [constant.POLICY_FIX_LIMIT.format(cfg.max_fix_attempts_per_event)])
        key = action.unit or action.path
        if cfg.max_actions_per_unit_per_hour and self.store.count_actions(now - 3600, key) >= cfg.max_actions_per_unit_per_hour:
            return Decision(DENY, risk, [constant.POLICY_HOURLY_LIMIT.format(key, cfg.max_actions_per_unit_per_hour)])
        if self.store.count_actions(now - 86400) >= cfg.max_actions_per_day:
            return Decision(DENY, risk, [constant.POLICY_DAILY_LIMIT.format(cfg.max_actions_per_day)])

        auto_ok = (
            cfg.mode == "auto"
            and not protected
            and action.type in cfg.auto_actions
            and action.type in ("reset_failed", "restart_service")
            and risk <= cfg.auto_max_risk
            and bool(cfg.auto_units) and matches_any(action.unit, cfg.auto_units)
        )
        if auto_ok:
            return Decision(AUTO, risk, reasons + [constant.POLICY_AUTO_ALLOWED])
        if cfg.mode == "report":
            reasons.append(constant.POLICY_REPORT_MODE)
        elif risk > cfg.auto_max_risk or protected:
            reasons.append(constant.POLICY_RISK_APPROVAL)
        else:
            reasons.append(constant.POLICY_NOT_ALLOWLISTED)
        return Decision(APPROVAL, risk, reasons)
