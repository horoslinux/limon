"""Platform selection. Only Linux + systemd is supported; others fail with a clear error."""

import os
import shutil
import sys
from dataclasses import dataclass

from ... import constant
from .base import HealthProbe, LogSource, ServiceManager, UnsupportedPlatformError
from .journald import JournaldSource
from .system import SystemProbe
from .systemd import SystemdManager


@dataclass
class Platform:
    services: ServiceManager
    logs: LogSource
    probe: HealthProbe


def systemd_available() -> bool:
    # sd_booted(): this directory exists only on systems booted with systemd
    return os.path.isdir("/run/systemd/system") and shutil.which("systemctl") is not None


def check_supported() -> None:
    if not sys.platform.startswith("linux"):
        raise UnsupportedPlatformError(
            constant.PLATFORM_LINUX_ONLY.format(sys.platform)
        )
    if not systemd_available():
        raise UnsupportedPlatformError(
            constant.PLATFORM_NO_SYSTEMD
        )
    if not shutil.which("journalctl"):
        raise UnsupportedPlatformError(constant.PLATFORM_NO_JOURNALCTL)


def detect_platform(cfg) -> Platform:
    check_supported()
    kw = dict(timeout=cfg.command_timeout)
    return Platform(
        services=SystemdManager(cfg.scope, max_output=cfg.command_max_output, **kw),
        logs=JournaldSource(cfg.scope, **kw),
        probe=SystemProbe(),
    )
