"""The `limon daemon|events|diagnose|approvals|approve|reject` commands.
The main cli.py only adds the parsers and delegates here; other commands are unaffected."""

import datetime
import os
import re
import sys
from typing import Optional

from .. import constant
from .. import config as cfgmod

SCOPE_HELP = constant.SCOPE_HELP


def parse_duration(text: str) -> int:
    """'30m', '2h', '1d', '90s' -> saniye."""
    m = re.fullmatch(r"\s*(\d+)\s*([smhd]?)\s*", text or "")
    if not m:
        raise ValueError(constant.INVALID_DURATION.format(text))
    n, unit = int(m.group(1)), m.group(2) or "m"
    return n * {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]


def add_parsers(sub) -> None:
    def scope_arg(p):
        p.add_argument("--scope", choices=["user", "system"], help=SCOPE_HELP)

    p = sub.add_parser("daemon", help=constant.DAEMON_HELP)
    ds = p.add_subparsers(dest="daemon_cmd", required=True)
    for name, h in (("start", constant.DAEMON_START_HELP), ("stop", constant.DAEMON_STOP_HELP), ("status", constant.DAEMON_STATUS_HELP),
                    ("run", constant.DAEMON_RUN_HELP)):
        sp = ds.add_parser(name, help=h)
        scope_arg(sp)
    pi = ds.add_parser("install", help=constant.DAEMON_INSTALL_HELP)
    scope_arg(pi)
    pi.add_argument("--system", action="store_true", help=constant.DAEMON_SYSTEM_HELP)
    pi.add_argument("--python", help=constant.DAEMON_PYTHON_HELP)
    pi.add_argument("--start", action="store_true", help=constant.DAEMON_START_AFTER_HELP)
    pu = ds.add_parser("uninstall", help=constant.DAEMON_UNINSTALL_HELP)
    scope_arg(pu)
    pu.add_argument("--system", action="store_true")
    pu.add_argument("--purge", action="store_true", help=constant.DAEMON_PURGE_HELP)

    pe = sub.add_parser("events", help=constant.EVENTS_HELP)
    scope_arg(pe)
    pe.add_argument("-n", "--limit", type=int, default=20)
    pd = sub.add_parser("diagnose", help=constant.DIAGNOSE_HELP)
    scope_arg(pd)
    pd.add_argument("--last", default="30m", help=constant.DIAGNOSE_LAST_HELP)
    pa = sub.add_parser("approvals", help=constant.APPROVALS_HELP)
    scope_arg(pa)
    for name, h in (("approve", constant.APPROVE_HELP), ("reject", constant.REJECT_HELP)):
        sp = sub.add_parser(name, help=h)
        scope_arg(sp)
        sp.add_argument("task_id", help=constant.TASK_ID_HELP)


def _ts(t: float) -> str:
    return datetime.datetime.fromtimestamp(t).strftime("%m-%d %H:%M:%S") if t else "-"


def _setup(args, cfg: dict):
    from .config import from_cfg
    from .paths import resolve_paths
    dcfg = from_cfg(cfg)
    scope = getattr(args, "scope", None) or ("system" if getattr(args, "system", False) else None) or dcfg.scope
    dcfg.scope = scope
    return dcfg, resolve_paths(scope)


def make_provider_factory(cfg: dict):
    """Provider factory for the daemon. Unlike cli.build_provider it does NOT call sys.exit: it raises,
    and the daemon handles that with limited retries."""
    from ..providers import create_provider

    def factory():
        name = cfg["provider"]
        key = cfgmod.get_api_key(cfg, name)
        if name != "ollama" and not key:
            raise RuntimeError(constant.DAEMON_MISSING_API_KEY.format(name))
        return create_provider(name, api_key=key, model=cfg["model"], ollama_host=cfg.get("ollama_host", ""))
    return factory


def dispatch(args) -> Optional[int]:
    """Run a daemon-related command and return its exit code; return None for other commands."""
    cmd = args.command
    if cmd not in ("daemon", "events", "diagnose", "approvals", "approve", "reject"):
        return None
    try:
        cfg = cfgmod.load_config()
        dcfg, paths = _setup(args, cfg)
        if cmd == "daemon":
            return _daemon(args, cfg, dcfg, paths)
        return _client(args, cmd, dcfg, paths)
    except Exception as e:
        from .adapters.base import UnsupportedPlatformError
        from .install import InstallError
        if isinstance(e, (UnsupportedPlatformError, InstallError, ValueError, ConnectionError)):
            print(f"{constant.RED}Error: {e}{constant.RESET}")
            return 1
        raise


def _ctl(dcfg, *a):
    from .proc import run
    return run(["systemctl"] + (["--user"] if dcfg.scope == "user" else []) + list(a), timeout=30)


def _daemon(args, cfg, dcfg, paths) -> int:
    from .adapters import check_supported
    from .install import Installer, UNIT_NAME
    from .ipc import request
    sub = args.daemon_cmd

    if sub == "run":
        return _run_foreground(cfg, dcfg, paths)

    if sub in ("start", "stop"):
        check_supported()
        res = _ctl(dcfg, sub, UNIT_NAME)
        if not res.ok:
            hint = constant.DAEMON_INSTALL_FIRST_HINT if "not found" in res.err.lower() or "not-found" in res.err.lower() else ""
            print(constant.SYSTEMCTL_FAILED.format(constant.RED, sub, res.err.strip()[:200], constant.RESET, hint))
            return 1
        print(f"{constant.GREEN}✓ daemon {'started' if sub == 'start' else 'stopped'} ({dcfg.scope}){constant.RESET}")
        return 0

    if sub == "status":
        active = enabled = "?"
        try:
            check_supported()
            active = (_ctl(dcfg, "is-active", UNIT_NAME).out.strip() or "?")
            enabled = (_ctl(dcfg, "is-enabled", UNIT_NAME).out.strip() or "?")
        except Exception as e:
            print(constant.SYSTEMD_STATUS_UNAVAILABLE.format(constant.DIM, e, constant.RESET))
        print(constant.DAEMON_STATUS_LINE.format(constant.BOLD, constant.RESET, dcfg.scope, active, enabled))
        try:
            st = request(paths, "status", timeout=5)
            print(constant.DAEMON_STATUS_DETAIL.format(st['mode'], st['pid'], st['uptime'], st['version']))
            print(constant.DAEMON_STATUS_COUNTS.format(st['open_events'], st['pending_approvals']))
            return 0
        except (ConnectionError, RuntimeError) as e:
            print(constant.IPC_NOT_RESPONDING.format(constant.YELLOW, e, constant.RESET))
            return 3 if active != "active" else 1

    if sub == "install":
        ins = Installer(dcfg.scope, python_exe=args.python)  # dcfg.scope is already resolved in the order --system / --scope / config
        units = [u for u in dcfg.watch_units + dcfg.auto_units if "*" not in u and "?" not in u]
        for line in ins.install(allowed_roots=dcfg.allowed_roots, polkit_units=units, ipc_group=dcfg.ipc_group, start=args.start):
            print(f"{constant.GREEN}✓{constant.RESET} {line}")
        print(constant.DAEMON_REPORT_MODE_NOTICE.format(constant.DIM))
        if ins.scope == "user":
            if cfg["provider"] != "ollama" and not cfg.get("api_keys", {}).get(cfg["provider"]):
                print(constant.DAEMON_API_KEY_WARNING)
            print(constant.DAEMON_LINGER_HINT)
        else:
            print(constant.DAEMON_SYSTEM_KEY_HINT)
        print(constant.DAEMON_START_HINT.format(constant.RESET))
        return 0

    if sub == "uninstall":
        ins = Installer(dcfg.scope)
        for line in ins.uninstall(purge=args.purge, state_dir=paths.state_dir):
            print(f"{constant.GREEN}✓{constant.RESET} {line}")
        return 0
    return 1


def _run_foreground(cfg, dcfg, paths) -> int:
    from .adapters import detect_platform
    from .service import LimonDaemon
    platform = detect_platform(dcfg)
    try:
        if os.path.exists(cfgmod.CONFIG_PATH) and os.stat(cfgmod.CONFIG_PATH).st_mode & 0o077:
            print(constant.CONFIG_PERMISSIONS_WARNING.format(cfgmod.CONFIG_PATH), file=sys.stderr)
    except OSError:
        pass
    from .websearch import build_backend
    backend, warn = build_backend(dcfg, cfg)
    if warn:
        print(f"Warning: {warn}", file=sys.stderr)
    daemon = LimonDaemon(dcfg, paths, platform, make_provider_factory(cfg), search_backend=backend)
    if backend:
        print(constant.WEB_SEARCH_ENABLED.format(backend.name), flush=True)
    print(constant.DAEMON_RUNNING.format(dcfg.scope, dcfg.mode, paths.state_dir), flush=True)
    daemon.run_forever()
    return 0


def _client(args, cmd, dcfg, paths) -> int:
    from .ipc import request

    def call(op, params=None, timeout=20):
        return request(paths, op, params, timeout=timeout)

    if cmd == "events":
        try:
            events = call("events", {"limit": args.limit})["events"]
        except ConnectionError:
            events = _offline_events(paths, args.limit)
            if events is None:
                print(constant.NOT_RUNNING_NO_EVENTS.format(constant.YELLOW, constant.RESET))
                return 0
            print(constant.SHOWING_RECORDED_DATA.format(constant.DIM, constant.RESET))
        if not events:
            print(constant.NO_RECORDED_EVENTS)
            return 0
        for e in events:
            col = constant.RED if e["severity"] == "critical" else constant.YELLOW if e["severity"] == "warning" else constant.DIM
            print(f"{col}#{e['id']:<4}{constant.RESET} {_ts(e['last_seen'])}  {col}{e['severity']:<8}{constant.RESET} {e['status']:<18} x{e['count']:<3} {e['summary']}")
            if e.get("diagnosis"):
                print(f"      {constant.DIM}diagnosis: {e['diagnosis']}{constant.RESET}")
        return 0

    if cmd == "diagnose":
        window = parse_duration(args.last)
        print(constant.REQUESTING_DIAGNOSIS.format(constant.DIM, window // 60, constant.RESET))
        try:
            r = call("diagnose", {"window": window}, timeout=150)
        except ConnectionError:
            print(constant.DIAGNOSIS_NEEDS_DAEMON.format(constant.RED, constant.RESET))
            return 1
        if r.get("error") or "summary" not in r:
            print(constant.DIAGNOSIS_UNAVAILABLE.format(constant.RED, constant.RESET, r.get('error') or r.get('status'), constant.DIM, constant.RESET))
            return 1
        print(f"\n{constant.BOLD}{r['summary']}{constant.RESET}  [{r['severity']}, confidence {r['confidence']:.0%}]")
        if r["root_cause"]:
            print(constant.POSSIBLE_CAUSE.format(r['root_cause']))
        for t in r["tasks"]:
            st = {"pending": constant.TASK_PENDING_APPROVAL.format(constant.YELLOW, constant.RESET, t['id']), "denied": constant.TASK_DENIED_BY_POLICY.format(constant.RED, constant.RESET),
                  "executed": f"{constant.GREEN}executed{constant.RESET}"}.get(t["status"], t["status"])
            print(f"  • {t['action']['type']} {t['action'].get('unit') or t['action'].get('path', '')}  (risk {t['risk']}/10) → {st}")
            if t["status"] == "denied":
                print(f"    {constant.DIM}{t['reasons']}{constant.RESET}")
        for rej in r["rejected"]:
            print(constant.REJECTED_SUGGESTION.format(constant.DIM, rej, constant.RESET))
        return 0

    if cmd == "approvals":
        try:
            items = call("approvals")["approvals"]
        except ConnectionError:
            items = _offline_approvals(paths)
            print(constant.SHOWING_RECORDED_QUEUE.format(constant.DIM, constant.RESET))
        if not items:
            print(constant.NO_PENDING_APPROVALS)
            return 0
        for t in items:
            bar = "█" * t["risk"] + "░" * (10 - t["risk"])
            a = t["action"]
            print(f"{constant.BOLD}{t['id']}{constant.RESET}  [{bar}] {t['risk']}/10  {a['type']} {a.get('unit') or a.get('path', '')}")
            print(constant.APPROVAL_EVENT_REASONS.format(t['event'], t['reasons']))
            if a["type"] == "edit_file":
                print(f"    {constant.DIM}- {a['old_string'][:200]!r}\n    + {a['new_string'][:200]!r}{constant.RESET}")
            print(constant.APPROVAL_EXPIRES.format(_ts(t['expires']), t['id'], t['id']))
        return 0

    if cmd in ("approve", "reject"):
        try:
            r = call(cmd, {"id": args.task_id})
        except ConnectionError:
            r = _offline_decide(paths, dcfg, cmd, args.task_id)
            print(constant.DECISION_QUEUED.format(constant.YELLOW, constant.RESET))
        except RuntimeError as e:
            print(f"{constant.RED}Error: {e}{constant.RESET}")
            return 1
        print(f"{constant.GREEN}✓ {args.task_id}: {r['status']}{constant.RESET}" + (constant.DAEMON_WILL_EXECUTE if cmd == "approve" else ""))
        return 0
    return 1


# ---- direct access while the daemon is not running (same user only, protected by file permissions) ----

def _open_store(paths):
    from .store import Store
    return Store(paths.db) if os.path.exists(paths.db) else None


def _offline_events(paths, limit):
    st = _open_store(paths)
    if st is None:
        return None
    from .views import event_view
    out = [event_view(e) for e in st.list_events(limit)]
    st.close()
    return out


def _offline_approvals(paths):
    st = _open_store(paths)
    if st is None:
        return []
    from .approvals import Approvals
    from .views import approval_view
    out = [approval_view(st, t) for t in Approvals(st, 0).pending()]
    st.close()
    return out


def _offline_decide(paths, dcfg, cmd, task_id):
    from .approvals import ApprovalError, Approvals
    st = _open_store(paths)
    if st is None:
        raise ConnectionError(constant.STATE_DB_MISSING)
    try:
        a = Approvals(st, dcfg.approval_ttl)
        try:
            t = a.approve(task_id) if cmd == "approve" else a.reject(task_id)
        except ApprovalError as e:
            raise ValueError(str(e))
        return {"id": t["id"], "status": t["status"]}
    finally:
        st.close()
