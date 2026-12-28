"""systemd install/uninstall. Two scopes:

  user   (default):    ~/.config/systemd/user/limon-daemon.service, NO root needed; the daemon runs
                       with the user's own privileges. It manages user session services and only
                       watches/reads system services (reading may need the 'systemd-journal' group).
  system (--system):   /etc/systemd/system/limon-daemon.service, a separate restricted 'limon' user
                       (NOT root). Root is needed once to install; the daemon does not run as root.
                       Services are managed without sudo, through a polkit rule that allows only
                       restart/reset-failed on specific units.

Safe to run again (idempotent): a file with unchanged content is not rewritten."""

import os
import re
import shutil
import sys
import tempfile
from typing import Callable, Iterable, List, Optional

from .. import constant
from .adapters import check_supported
from .proc import ProcResult, run as default_run

UNIT_NAME = "limon-daemon.service"
SERVICE_USER = "limon"
SYSTEM_UNIT_DIR = "/etc/systemd/system"
POLKIT_RULE = "/etc/polkit-1/rules.d/50-limon.rules"
SYSTEM_CONFIG_DIR = "/etc/limon"

_UNIT_NAME_RE = re.compile(r"^[A-Za-z0-9:_.@\-]+\.service$")


class InstallError(RuntimeError):
    pass


def _q(arg: str) -> str:
    """systemd ExecStart quoting: escapes ", \\, % and $."""
    arg = arg.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$")
    return f'"{arg}"'


def user_unit_dir() -> str:
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "systemd", "user")


def unit_path(scope: str) -> str:
    return os.path.join(SYSTEM_UNIT_DIR if scope == "system" else user_unit_dir(), UNIT_NAME)


# An unprivileged user manager cannot apply these on some distributions (e.g. 218/CAPABILITIES),
# so they are used only in the system scope.
_SYSTEM_ONLY_HARDENING = [
    "PrivateTmp=yes", "ProtectKernelTunables=yes", "ProtectKernelModules=yes", "ProtectControlGroups=yes",
]

_COMMON_HARDENING = [
    "NoNewPrivileges=yes", "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6", "RestrictNamespaces=yes",
    "LockPersonality=yes", "RestrictRealtime=yes", "RestrictSUIDSGID=yes", "SystemCallArchitectures=native",
    "UMask=0077",
]


def render_unit(scope: str, python_exe: str, allowed_roots: Iterable[str] = (), ipc_group: str = "") -> str:
    if scope not in ("user", "system"):
        raise InstallError(constant.INSTALL_BAD_SCOPE)
    exec_start = f"{_q(python_exe)} -m limon daemon run --scope {scope}"
    lines = [
        "[Unit]",
        constant.UNIT_DESCRIPTION.format(constant.UNIT_SYSTEM if scope == 'system' else constant.UNIT_USER_SESSION),
        "Documentation=https://github.com/horoslinux/limon",
    ]
    if scope == "system":
        lines.append("After=network-online.target systemd-journald.service")
    lines += ["StartLimitIntervalSec=300", "StartLimitBurst=5", "", "[Service]", "Type=simple",
              f"ExecStart={exec_start}", "Restart=on-failure", "RestartSec=10", "TimeoutStopSec=20"]
    lines += _COMMON_HARDENING
    lines += ["StateDirectory=limon", "StateDirectoryMode=0700", "RuntimeDirectory=limon",
              "RuntimeDirectoryMode=" + ("0750" if ipc_group else "0700")]
    if scope == "user":
        # Keys exported in a shell do not reach the service; optional environment file.
        lines.append("EnvironmentFile=-%h/.config/limon/limon.env")
    if scope == "system":
        lines += _SYSTEM_ONLY_HARDENING
        rw = " ".join(a for a in allowed_roots if a.startswith("/") and " " not in a)
        lines += [
            f"User={SERVICE_USER}", f"Group={SERVICE_USER}", "SupplementaryGroups=systemd-journal",
            f"Environment=LIMON_CONFIG_DIR={SYSTEM_CONFIG_DIR}",
            f"EnvironmentFile=-{SYSTEM_CONFIG_DIR}/limon.env",  # API keys live here (0640 root:limon) and are not embedded in the unit
            "ConfigurationDirectory=limon", "ConfigurationDirectoryMode=0750",
            "ProtectSystem=strict", "ProtectHome=yes", "PrivateDevices=yes", "ProtectClock=yes",
            "ProtectHostname=yes", "CapabilityBoundingSet=", "AmbientCapabilities=",
        ]
        if rw:
            lines.append(f"ReadWritePaths={rw}")
    lines += ["", "[Install]", "WantedBy=" + ("multi-user.target" if scope == "system" else "default.target"), ""]
    return "\n".join(lines)


def render_polkit_rule(units: Iterable[str]) -> str:
    """Allow the 'limon' user to restart / reset-failed ONLY the given units."""
    names = sorted({u for u in units if _UNIT_NAME_RE.match(u)})
    if not names:
        raise InstallError(constant.POLKIT_UNITS_REQUIRED)
    js_list = ", ".join('"' + n + '"' for n in names)
    return (
        constant.POLKIT_RULE_COMMENT + SERVICE_USER + '") return polkit.Result.NOT_HANDLED;\n'
        '  if (action.id !== "org.freedesktop.systemd1.manage-units") return polkit.Result.NOT_HANDLED;\n'
        "  var units = [" + js_list + "];\n"
        '  var verb = action.lookup("verb");\n'
        '  if ((verb === "restart" || verb === "reset-failed") && units.indexOf(action.lookup("unit")) !== -1) {\n'
        "    return polkit.Result.YES;\n"
        "  }\n"
        "  return polkit.Result.NO;\n"
        "});\n"
    )


def _atomic_write(path: str, content: str, mode: int = 0o644) -> bool:
    """False if the content is unchanged; True if it was written."""
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            if f.read() == content:
                return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".limon-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return True


class Installer:
    def __init__(self, scope: str, python_exe: Optional[str] = None, runner: Callable[..., ProcResult] = default_run,
                 say: Callable[[str], None] = print, check: bool = True):
        self.scope = scope
        self.python_exe = python_exe or sys.executable
        self._run = runner
        self.say = say
        if check:
            check_supported()

    def _ctl(self, *args) -> ProcResult:
        argv = ["systemctl"] + (["--user"] if self.scope == "user" else []) + list(args)
        return self._run(argv, timeout=30)

    def _need(self, res: ProcResult, what: str):
        if not res.ok:
            raise InstallError(constant.COMMAND_FAILED.format(what, (res.err or res.out).strip()[:300]))

    def _preflight(self):
        if self.scope == "user":
            if hasattr(os, "geteuid") and os.geteuid() == 0:
                raise InstallError(constant.INSTALL_USER_AS_ROOT)
            if not os.environ.get("XDG_RUNTIME_DIR"):
                raise InstallError(constant.INSTALL_NO_RUNTIME_DIR)
        else:
            if os.geteuid() != 0:
                raise InstallError(constant.INSTALL_NEEDS_ROOT)
            exe = os.path.realpath(self.python_exe)
            if exe.startswith("/home/") or exe.startswith("/root/"):
                raise InstallError(
                    constant.INSTALL_PYTHON_IN_HOME.format(exe)
                )

    def install(self, allowed_roots=(), polkit_units=(), ipc_group="", enable: bool = True, start: bool = False) -> List[str]:
        self._preflight()
        done = []
        if self.scope == "system":
            if not shutil.which("useradd") and not self._user_exists():
                raise InstallError(constant.INSTALL_NO_USERADD)
            if not self._user_exists():
                self._need(self._run(["useradd", "--system", "--user-group", "--home-dir", "/var/lib/limon",
                                      "--shell", "/usr/sbin/nologin", SERVICE_USER], timeout=30), "useradd")
                done.append(constant.SYSTEM_USER_CREATED.format(SERVICE_USER))
            os.makedirs(SYSTEM_CONFIG_DIR, exist_ok=True)
            shutil.chown(SYSTEM_CONFIG_DIR, "root", SERVICE_USER)
            os.chmod(SYSTEM_CONFIG_DIR, 0o750)
            if polkit_units:
                if _atomic_write(POLKIT_RULE, render_polkit_rule(polkit_units)):
                    done.append(constant.POLKIT_WRITTEN.format(POLKIT_RULE))
            else:
                done.append(constant.POLKIT_SKIPPED)
        unit = render_unit(self.scope, self.python_exe, allowed_roots, ipc_group)
        path = unit_path(self.scope)
        if _atomic_write(path, unit):
            done.append(constant.UNIT_WRITTEN.format(path))
        else:
            done.append(constant.UNIT_UP_TO_DATE.format(path))
        self._need(self._ctl("daemon-reload"), "systemctl daemon-reload")
        if enable:
            self._need(self._ctl("enable", UNIT_NAME), "systemctl enable")
            done.append(constant.AUTOSTART_ENABLED)
        if start:
            self._need(self._ctl("restart", UNIT_NAME), "systemctl restart")
            done.append(constant.SERVICE_STARTED)
        return done

    def _user_exists(self) -> bool:
        try:
            import pwd
            pwd.getpwnam(SERVICE_USER)
            return True
        except (KeyError, ImportError):
            return False

    def uninstall(self, purge: bool = False, state_dir: Optional[str] = None) -> List[str]:
        done = []
        if self.scope == "system" and hasattr(os, "geteuid") and os.geteuid() != 0:
            raise InstallError(constant.UNINSTALL_NEEDS_ROOT)
        self._ctl("disable", "--now", UNIT_NAME)  # fails if not installed; that is fine
        path = unit_path(self.scope)
        if os.path.exists(path):
            os.unlink(path)
            done.append(constant.UNIT_REMOVED.format(path))
        if self.scope == "system" and os.path.exists(POLKIT_RULE):
            os.unlink(POLKIT_RULE)
            done.append(constant.POLKIT_REMOVED.format(POLKIT_RULE))
        self._ctl("daemon-reload")
        if purge and state_dir and os.path.isdir(state_dir):
            shutil.rmtree(state_dir)
            done.append(constant.STATE_REMOVED.format(state_dir))
        elif state_dir:
            done.append(constant.STATE_KEPT.format(state_dir))
        return done
