"Check and install stable releases from GitHub."

from .. import constant

import os
import re
import subprocess
import sys
from typing import Optional, Tuple

from .. import __version__

REPO = "horoslinux/limon"
LATEST_RELEASE_API = f"https://api.github.com/repos/{REPO}/releases/latest"
STABLE_VERSION = re.compile(r"v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")


def parse_version(v: str) -> Tuple[int, ...]:
    "Return the first three numeric version components for comparison."
    nums = re.findall(r"\d+", v.split("-")[0].split("+")[0])
    return tuple(int(n) for n in nums[:3]) or (0,)


def latest_version() -> Optional[str]:
    "Return the latest stable GitHub version, or None."
    try:
        import requests

        response = requests.get(
            LATEST_RELEASE_API, timeout=10,
            headers={"Accept": "application/vnd.github+json"},
        )
        response.raise_for_status()
        release = response.json()
        tag = release.get("tag_name", "")
        if (release.get("draft") or release.get("prerelease")
                or not isinstance(tag, str) or not tag.startswith("v")
                or not STABLE_VERSION.fullmatch(tag)):
            return None
        return tag.lstrip("v")
    except Exception:
        return None


def install_kind() -> str:
    if os.path.isfile(os.path.join(sys.prefix, ".limon-extras")):
        return "script"
    parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if os.path.isdir(os.path.join(parent, ".git")):
        return "git"
    return "pip"


def run_update(check_only: bool = False, say=print) -> int:
    latest = latest_version()
    if latest is None or not STABLE_VERSION.fullmatch(latest):
        say(constant.COULD_NOT_RETRIEVE_THE_GITHUB_RELEASE)
        return 1
    if parse_version(latest) <= parse_version(__version__):
        say(constant.LIMON_IS_UP_TO_DATE_V.format(__version__))
        return 0
    say(constant.NEW_VERSION_V_INSTALLED_V.format(latest, __version__))
    if check_only:
        return 0
    if install_kind() == "git":
        say(constant.UPDATE_THIS_DEVELOPER_INSTALLATION_IN_YOUR)
        return 1
    extras = ""
    marker = os.path.join(sys.prefix, ".limon-extras")
    try:
        if os.path.isfile(marker):
            with open(marker, encoding="utf-8") as f:
                extras = f.read().strip()
            if extras and not all(x in ("all", "openai", "gemini", "claude") for x in extras.split(",")):
                raise ValueError(constant.INVALID_PROVIDER_SELECTION)
        suffix = f"[{extras}]" if extras else ""
        spec = f"limon{suffix} @ git+https://github.com/{REPO}.git@v{latest.lstrip('v')}"
        say(constant.INSTALLING_VERSION.format(latest))
        return subprocess.call([sys.executable, "-m", "pip", "install", "--upgrade", spec])
    except (OSError, ValueError) as e:
        say(constant.UPDATE_FAILED.format(e))
        return 1
