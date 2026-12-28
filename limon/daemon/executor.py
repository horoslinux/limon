"""Safe execution of validated actions. No shell: service actions use argv through the adapter,
file edits use a normalized path + backup + atomic write."""

import datetime
import hashlib
import os
import shutil
import tempfile
from dataclasses import dataclass
from typing import Optional

from .. import constant
from .actions import Action
from .config import DaemonConfig
from .paths import Paths, ensure_private_dir
from .policy import normalize_path, path_in_roots

MAX_FILE_BYTES = 1_000_000


@dataclass
class ActionResult:
    ok: bool
    message: str
    rollback: Optional[dict] = None


class Executor:
    def __init__(self, cfg: DaemonConfig, paths: Paths, services):
        self.cfg, self.paths, self.services = cfg, paths, services

    def execute(self, action: Action) -> ActionResult:
        try:
            if action.type == "report_only":
                return ActionResult(True, constant.NO_ACTION)
            if action.type == "restart_service":
                ok, msg = self.services.restart(action.unit)
                return ActionResult(ok, f"restart {action.unit}: {msg}")
            if action.type == "reset_failed":
                ok, msg = self.services.reset_failed(action.unit)
                return ActionResult(ok, f"reset-failed {action.unit}: {msg}")
            if action.type == "edit_file":
                return self._edit_file(action)
        except Exception as e:  # the executor never brings the daemon down
            return ActionResult(False, constant.EXECUTOR_EXCEPTION.format(e))
        return ActionResult(False, constant.UNSUPPORTED_ACTION.format(action.type))

    # ---- file editing -------------------------------------------------------------
    def _backup(self, real: str) -> str:
        ensure_private_dir(self.paths.backups)
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        tag = hashlib.sha256(real.encode()).hexdigest()[:8]
        dest = os.path.join(self.paths.backups, f"{os.path.basename(real)}.{tag}.{ts}.bak")
        shutil.copy2(real, dest)
        os.chmod(dest, 0o600)
        return dest

    def _edit_file(self, a: Action) -> ActionResult:
        # the path is checked again at execution time (a symlink may have changed since the policy decision)
        if not self.cfg.allowed_roots:
            return ActionResult(False, constant.EDIT_DISABLED)
        real = normalize_path(a.path)
        if not path_in_roots(real, self.cfg.allowed_roots):
            return ActionResult(False, constant.PATH_OUTSIDE_ROOTS.format(real))
        if not os.path.isfile(real):
            return ActionResult(False, constant.FILE_NOT_FOUND.format(real))
        if os.path.getsize(real) > MAX_FILE_BYTES:
            return ActionResult(False, constant.FILE_TOO_LARGE)
        with open(real, "r", encoding="utf-8") as f:
            content = f.read()
        n = content.count(a.old_string)
        if n != 1:
            return ActionResult(False, constant.OLD_STRING_COUNT.format(n))
        updated = content.replace(a.old_string, a.new_string, 1)
        backup = self._backup(real)
        st = os.stat(real)
        # atomic write: temporary file in the same directory + os.replace; permissions are kept
        fd, tmp = tempfile.mkstemp(prefix=".limon-", dir=os.path.dirname(real))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(updated)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, st.st_mode & 0o7777)
            if hasattr(os, "chown") and os.geteuid() == 0:
                os.chown(tmp, st.st_uid, st.st_gid)
            os.replace(tmp, real)
        except Exception as e:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            return ActionResult(False, constant.WRITE_FAILED.format(e))
        return ActionResult(True, constant.FILE_EDITED.format(real, backup), rollback={"path": real, "backup": backup})

    def rollback(self, info: dict) -> ActionResult:
        """Restore from the backup (atomically)."""
        try:
            real, backup = info["path"], info["backup"]
            if not path_in_roots(real, self.cfg.allowed_roots):
                return ActionResult(False, constant.ROLLBACK_OUTSIDE_ROOTS)
            if os.path.dirname(os.path.abspath(backup)) != os.path.abspath(self.paths.backups):
                return ActionResult(False, constant.ROLLBACK_BAD_BACKUP)
            st = os.stat(real)
            fd, tmp = tempfile.mkstemp(prefix=".limon-", dir=os.path.dirname(real))
            os.close(fd)
            shutil.copyfile(backup, tmp)
            os.chmod(tmp, st.st_mode & 0o7777)
            os.replace(tmp, real)
            return ActionResult(True, constant.FILE_RESTORED.format(real))
        except Exception as e:
            return ActionResult(False, constant.ROLLBACK_FAILED.format(e))
