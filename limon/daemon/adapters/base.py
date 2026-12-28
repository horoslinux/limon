"""Platform adapter interfaces. Platforms other than systemd/journald (OpenRC, launchd,
Windows services...) can be added by implementing these."""

import re
from typing import Dict, List, Optional

UNIT_NAME_PATTERN = re.compile(r"^[A-Za-z0-9:_.@\-]+\.[a-z]+$")


class UnsupportedPlatformError(RuntimeError):
    """The platform / service manager is not supported."""


class ServiceManager:
    name = "base"

    def list_failed(self) -> List[str]:
        raise NotImplementedError

    def show(self, unit: str) -> Dict[str, str]:
        """Properties such as ActiveState, SubState, Result, NRestarts..."""
        raise NotImplementedError

    def is_healthy(self, unit: str) -> bool:
        raise NotImplementedError

    def restart(self, unit: str) -> "tuple":
        """(ok, mesaj)"""
        raise NotImplementedError

    def reset_failed(self, unit: str) -> "tuple":
        raise NotImplementedError


class LogSource:
    name = "base"

    def tail(self, unit: str, lines: int, since_seconds: Optional[int] = None) -> List[dict]:
        """[{ts, priority, ident, message}] eskiden yeniye."""
        raise NotImplementedError

    def error_counts(self, since_seconds: int) -> Dict[str, dict]:
        """{unit: {"count": n, "sample": "last error message"}} (priority <= err)."""
        raise NotImplementedError


class HealthProbe:
    def disk_usage(self, mounts: List[str]) -> List[dict]:
        """[{mount, percent, free_bytes}]"""
        raise NotImplementedError
