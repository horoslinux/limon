"""Collects and normalizes system events. Deduplication/cooldown lives in store.record_event;
this module only builds fingerprints and detects events."""

import hashlib
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List

from .. import constant
from .config import DaemonConfig
from .matching import matches_any
from .store import Store

KIND_UNIT_FAILED = "unit_failed"
KIND_UNIT_FLAPPING = "unit_flapping"
KIND_ERROR_BURST = "error_burst"
KIND_DISK = "disk_usage"
KIND_MANUAL = "manual_diagnose"

# resolve_missing is used only for kinds whose condition we can re-evaluate
AUTO_RESOLVED_KINDS = (KIND_UNIT_FAILED, KIND_UNIT_FLAPPING, KIND_ERROR_BURST, KIND_DISK)


@dataclass
class Event:
    kind: str
    unit: str
    severity: str
    summary: str
    fingerprint: str
    detail: Dict = field(default_factory=dict)


def make_fingerprint(kind: str, unit: str = "", key: str = "") -> str:
    return hashlib.sha256(f"{kind}|{unit}|{key}".encode()).hexdigest()[:24]


class EventCollector:
    """Builds the Event list from all sources in one scan."""

    def __init__(self, cfg: DaemonConfig, platform, store: Store, clock: Callable[[], float] = time.time):
        self.cfg, self.p, self.store, self.clock = cfg, platform, store, clock

    def _wanted(self, unit: str) -> bool:
        if matches_any(unit, self.cfg.ignore_units):
            return False
        return not self.cfg.watch_units or matches_any(unit, self.cfg.watch_units)

    def collect(self) -> List[Event]:
        events: List[Event] = []
        events += self._failed_units()
        events += self._error_bursts()
        events += self._disk()
        return events

    def _failed_units(self) -> List[Event]:
        out = []
        for unit in self.p.services.list_failed():
            if not self._wanted(unit):
                continue
            props = self.p.services.show(unit)
            out.append(Event(
                KIND_UNIT_FAILED, unit, "critical", constant.EVENT_UNIT_FAILED.format(unit, props.get('Result', '?')),
                make_fingerprint(KIND_UNIT_FAILED, unit), {"props": props},
            ))
        # restart loop: NRestarts grew by flap_threshold over the baseline
        for unit in list(self._candidate_units()):
            if not self._wanted(unit):
                continue
            props = self.p.services.show(unit)
            try:
                n = int(props.get("NRestarts", "0") or 0)
            except ValueError:
                continue
            key = f"nrestarts:{unit}"
            base = self.store.kv_get(key)
            if base is None:
                self.store.kv_set(key, str(n))
                continue
            if n < int(base):  # the counter was reset
                self.store.kv_set(key, str(n))
            elif n - int(base) >= self.cfg.flap_threshold:
                out.append(Event(
                    KIND_UNIT_FLAPPING, unit, "warning", constant.EVENT_UNIT_FLAPPING.format(unit, n - int(base)),
                    make_fingerprint(KIND_UNIT_FLAPPING, unit), {"props": props},
                ))
                self.store.kv_set(key, str(n))
        return out

    def _candidate_units(self):
        # track NRestarts only for explicitly watched units (do not query every service each scan)
        return [u for u in self.cfg.watch_units if "*" not in u and "?" not in u]

    def _error_bursts(self) -> List[Event]:
        out = []
        for unit, info in self.p.logs.error_counts(self.cfg.error_burst_window).items():
            if info["count"] < self.cfg.error_burst_threshold or not self._wanted(unit):
                continue
            out.append(Event(
                KIND_ERROR_BURST, unit, "warning",
                constant.EVENT_ERROR_BURST.format(unit, self.cfg.error_burst_window // 60 or 1, info['count']),
                make_fingerprint(KIND_ERROR_BURST, unit), {"count": info["count"], "sample": info["sample"]},
            ))
        return out

    def _disk(self) -> List[Event]:
        out = []
        for d in self.p.probe.disk_usage(self.cfg.disk_mounts):
            if d["percent"] >= self.cfg.disk_crit:
                level, sev = "crit", "critical"
            elif d["percent"] >= self.cfg.disk_warn:
                level, sev = "warn", "warning"
            else:
                continue
            out.append(Event(
                KIND_DISK, "", sev, constant.EVENT_DISK_USAGE.format(d['percent'], d['mount']),
                make_fingerprint(KIND_DISK, "", f"{d['mount']}:{level}"), {"disk": d},
            ))
        return out
