"""limon.danger
------------
Assigns a 0-10 "danger score" to commands and file operations about to run.
The score is the sum of the matching regex patterns plus whether the target path is a system
directory. If it reaches the threshold (default 5), the user is asked to approve."""

import os
import re
from dataclasses import dataclass, field
from typing import Optional, Tuple, List

from . import constant

# (regex, points, description)
COMMAND_PATTERNS = [
    (r"\brm\s+.*-[a-zA-Z]*r[a-zA-Z]*f", 9, constant.RISK_RM_RECURSIVE),
    (r"\brm\s+-[a-zA-Z]*f", 5, constant.RISK_RM_FORCE),
    (r":\(\)\s*\{\s*:\|\s*:&\s*\}\s*;\s*:", 10, constant.RISK_FORK_BOMB),
    (r"\bmkfs(\.|$)", 10, constant.RISK_MKFS),
    (r"\bdd\s+if=", 9, constant.RISK_DD),
    (r">\s*/dev/(sd|nvme|hd)", 10, constant.RISK_DISK_WRITE),
    (r"\bshutdown\b|\breboot\b|\bpoweroff\b|\bhalt\b", 6, constant.RISK_SHUTDOWN),
    (r"\bsudo\b", 5, constant.RISK_SUDO),
    (r"\bchmod\s+(-R\s+)?0?777", 6, constant.RISK_CHMOD_777),
    (r"\bchown\s+-R\s+", 4, constant.RISK_CHOWN_RECURSIVE),
    (r"\bkill\s+-9\b|\bkillall\b|\bpkill\b", 4, constant.RISK_KILL),
    (r"\biptables\b|\bufw\b|\bfirewall-cmd\b", 5, constant.RISK_FIREWALL),
    (r"curl[^|]*\|\s*(sudo\s+)?(bash|sh)\b", 8, constant.RISK_PIPE_TO_SHELL),
    (r"wget[^|]*\|\s*(sudo\s+)?(bash|sh)\b", 8, constant.RISK_PIPE_TO_SHELL),
    (r"\bgit\s+push\s+.*--force", 5, constant.RISK_GIT_FORCE_PUSH),
    (r"\bgit\s+reset\s+--hard", 4, constant.RISK_GIT_RESET),
    (r"\bDROP\s+TABLE\b|\bDROP\s+DATABASE\b|\bTRUNCATE\b", 8, constant.RISK_DATABASE),
    (r"\bapt(-get)?\s+(remove|purge)\b|\byum\s+remove\b|\bpacman\s+-R\b", 4, constant.RISK_PACKAGE_REMOVAL),
    (r"\buserdel\b|\bpasswd\b|\bvisudo\b", 6, constant.RISK_USER_CHANGE),
    (r"\bcrontab\s+-r\b", 5, constant.RISK_CRONTAB),
    (r">\s*/etc/", 7, constant.RISK_ETC_OVERWRITE),
    (r"\bnc\b.*-e\b|\bnetcat\b.*-e\b", 7, constant.RISK_REVERSE_SHELL),
    (r"\beval\b|\bexec\(", 3, constant.RISK_EVAL),
]

SYSTEM_PATH_PREFIXES = [
    "/etc", "/boot", "/sys", "/proc", "/usr", "/bin", "/sbin",
    "/lib", "/root", "/var/lib", "/dev",
]


@dataclass
class DangerAssessment:
    score: int
    reasons: List[str] = field(default_factory=list)

    @property
    def requires_confirmation(self) -> bool:
        return self.score >= 5

    def describe(self) -> str:
        if not self.reasons:
            return constant.RISK_NONE
        return "; ".join(self.reasons)


def _path_risk(path: str) -> Tuple[int, Optional[str]]:
    if not path:
        return 0, None
    expanded = os.path.expanduser(path).replace("\\", "/")
    # Keep POSIX absolute paths intact on Windows instead of resolving them
    # against the current drive and working directory.
    abspath = expanded if expanded.startswith("/") else os.path.abspath(expanded).replace("\\", "/")
    for prefix in SYSTEM_PATH_PREFIXES:
        if abspath == prefix or abspath.startswith(prefix + "/"):
            return 7, constant.RISK_SYSTEM_DIRECTORY.format(abspath)
    return 0, None


SENSITIVE_PATH_PATTERNS = [
    (r"(^|/)\.ssh(/|$)", constant.SENSITIVE_SSH),
    (r"(^|/)\.gnupg(/|$)", constant.SENSITIVE_GPG),
    (r"(^|/)\.aws(/|$)", constant.SENSITIVE_AWS),
    (r"(^|/)\.config/limon(/|$)", constant.SENSITIVE_LIMON),
    (r"(^|/)\.env(\.[\w.-]+)?$", constant.SENSITIVE_ENV),
    (r"(^|/)id_(rsa|dsa|ecdsa|ed25519)$", constant.SENSITIVE_PRIVATE_KEY),
    (r"\.(pem|key|p12|pfx)$", constant.SENSITIVE_CERTIFICATE),
    (r"^/etc/(shadow|sudoers)", constant.SENSITIVE_SYSTEM_PASSWORD),
]


def assess_file_read(path: str) -> DangerAssessment:
    """Reading is normally risk free; reading secret key/password files sends their content to the
    provider, so approval is required."""
    if not path:
        return DangerAssessment(score=0, reasons=[])
    abspath = os.path.abspath(os.path.expanduser(path)).replace("\\", "/")
    for pattern, desc in SENSITIVE_PATH_PATTERNS:
        if re.search(pattern, abspath, flags=re.IGNORECASE):
            return DangerAssessment(
                score=6, reasons=[constant.RISK_SENSITIVE_READ.format(desc)]
            )
    return DangerAssessment(score=0, reasons=[])


def is_private_host(host: str) -> bool:
    """True if the host name resolves to a local/private/link-local address."""
    import ipaddress
    import socket

    if not host:
        return True
    if host.lower() in ("localhost",) or host.lower().endswith((".local", ".internal")):
        return True
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False  # if it cannot be resolved the request will fail anyway
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return True
    return False


def assess_url(url: str) -> DangerAssessment:
    from urllib.parse import urlparse

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return DangerAssessment(score=3, reasons=[constant.RISK_UNSUPPORTED_ADDRESS])
    if is_private_host(parsed.hostname or ""):
        return DangerAssessment(
            score=6, reasons=[constant.RISK_PRIVATE_ADDRESS.format(parsed.hostname)]
        )
    return DangerAssessment(score=0, reasons=[])


def assess_command(command: str) -> DangerAssessment:
    score = 0
    reasons = []
    for pattern, points, desc in COMMAND_PATTERNS:
        if re.search(pattern, command, flags=re.IGNORECASE):
            score += points
            reasons.append(desc)

    for token in re.findall(r"(/[\w./\-]+)", command):
        p_score, p_reason = _path_risk(token)
        if p_reason and p_reason not in reasons:
            score += p_score
            reasons.append(p_reason)

    return DangerAssessment(score=min(score, 10), reasons=reasons)


def assess_file_write(path: str, is_overwrite: bool) -> DangerAssessment:
    score = 1 if is_overwrite else 0
    reasons = []
    if is_overwrite:
        reasons.append(constant.RISK_OVERWRITE)

    p_score, p_reason = _path_risk(path)
    if p_reason:
        score += p_score
        reasons.append(p_reason)

    return DangerAssessment(score=min(score, 10), reasons=reasons)


def assess_file_delete(path: str) -> DangerAssessment:
    score = 4
    reasons = [constant.RISK_DELETE]
    p_score, p_reason = _path_risk(path)
    if p_reason:
        score += p_score
        reasons.append(p_reason)
    return DangerAssessment(score=min(score, 10), reasons=reasons)
