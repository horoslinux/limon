"Terminal interface, interactive session, and setup wizard."

from . import constant
from .constant import RESET, BOLD, DIM, RED, GREEN, YELLOW, BLUE, MAGENTA, CYAN, BANNER, TOOL_ICONS

import argparse
import os
import shutil
import sys
import time

from . import __version__
from . import config as cfgmod
from .agent import Agent, ToolDecision
from .danger import DangerAssessment
from .errors import ProviderError, humanize_provider_error
from .providers import PROVIDER_CHOICES, create_provider





class CLIToolDecision(ToolDecision):
    def on_tool_start(self, tool_name, args):
        icon = TOOL_ICONS.get(tool_name, "🔧")
        summary = _summarize_args(tool_name, args)
        print(constant.TOOL_START.format(DIM, icon, tool_name, summary, RESET))

    def on_tool_result(self, tool_name, result):
        first_line = result.strip().splitlines()[0] if result.strip() else ""
        if "ERROR" in first_line:
            print(constant.TOOL_ERROR_LINE.format(RED, first_line, RESET))

    def ask(self, tool_name: str, args: dict, assessment: DangerAssessment) -> bool:
        icon = TOOL_ICONS.get(tool_name, "🔧")
        summary = _summarize_args(tool_name, args)
        bar = "█" * assessment.score + "░" * (10 - assessment.score)
        color = RED if assessment.score >= 8 else YELLOW
        print()
        print(constant.APPROVAL_REQUIRED_10.format(color, BOLD, RESET, color, bar, RESET, assessment.score))
        print(constant.TOOL_APPROVAL_DETAIL.format(icon, BOLD, tool_name, RESET, summary))
        print(constant.REASON.format(DIM, assessment.describe(), RESET))
        try:
            answer = input(constant.CONTINUE_YES_NO.format(GREEN, RESET, RED, RESET)).strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return False
        return answer in ("e", "evet", "y", "yes")


def _summarize_args(tool_name: str, args: dict) -> str:
    if tool_name == "run_command":
        return args.get("command", "")
    if tool_name in ("read_file", "write_file", "delete_file", "edit_file"):
        return args.get("path", "")
    if tool_name == "grep":
        return f"{args.get('pattern', '')} in {args.get('path', '.')}"
    if tool_name == "glob":
        return args.get("pattern", "")
    if tool_name == "web_fetch":
        return args.get("url", "")
    if tool_name == "list_dir":
        return args.get("path", ".")
    return str(args)


def select_model(cfg: dict, previous_provider: str = "") -> str:
    "Select a model from the live list or enter its name manually."
    from .services.models import list_models
    from .services.picker import choose_model

    provider = cfg["provider"]
    suggested = cfgmod.suggest_model(
        provider, cfg.get("model", ""), provider_changed=bool(previous_provider) and provider != previous_provider
    )

    def fetch():
        key = cfgmod.get_api_key(cfg, provider)
        if provider != "ollama" and not key:
            raise RuntimeError(constant.API_KEY_REQUIRED_FOR_LIST)
        try:
            return list_models(provider, api_key=key, ollama_host=cfg.get("ollama_host", ""))
        except Exception as e:
            raise RuntimeError(humanize_provider_error(e))

    print(constant.SELECT_A_MODEL.format(BOLD, RESET, provider))
    return choose_model(suggested, fetch, current=cfg.get("model", ""))


def run_setup_wizard():
    cfg = cfgmod.load_config()
    print(BANNER)
    print(constant.INITIAL_SETUP_SETTINGS)

    try:
        print(constant.SELECT_A_PROVIDER)
        for i, p in enumerate(PROVIDER_CHOICES, 1):
            marker = " (current)" if p == cfg["provider"] else ""
            print(constant.PROVIDER_OPTION.format(i, p, marker))
        previous_provider = cfg["provider"]
        choice = input(constant.SELECTION.format(PROVIDER_CHOICES.index(cfg['provider'])+1)).strip()
        if choice:
            try:
                cfg["provider"] = PROVIDER_CHOICES[int(choice) - 1]
            except (ValueError, IndexError):
                print(constant.INVALID_SELECTION_KEEPING_THE_CURRENT_PROVIDER.format(RED, RESET))

        # Select the provider, then the key or host, then the model. Live lists require a key.
        if cfg["provider"] in ("openai", "gemini", "claude"):
            current = cfg["api_keys"].get(cfg["provider"], "")
            masked = (current[:4] + "..." + current[-4:]) if len(current) > 8 else ("(none)" if not current else current)
            key = input(constant.API_KEY.format(cfg['provider'], masked)).strip()
            if key:
                cfg["api_keys"][cfg["provider"]] = key
        else:
            host = input(constant.OLLAMA_HOST.format(cfg.get('ollama_host'))).strip()
            if host:
                cfg["ollama_host"] = host

        cfg["model"] = select_model(cfg, previous_provider=previous_provider)

        threshold = input(constant.APPROVAL_THRESHOLD_0_10.format(cfg.get('danger_threshold'))).strip()
        if threshold:
            try:
                cfg["danger_threshold"] = max(0, min(10, int(threshold)))
            except ValueError:
                pass
    except (EOFError, KeyboardInterrupt):
        print(constant.SETUP_CANCELLED_CHANGES_WERE_NOT_SAVED.format(YELLOW, RESET))
        sys.exit(1)

    cfgmod.save_config(cfg)
    print(constant.SETTINGS_SAVED.format(GREEN, RESET, cfgmod.CONFIG_PATH))


def build_provider(cfg: dict):
    provider_name = cfg["provider"]
    api_key = cfgmod.get_api_key(cfg, provider_name)
    if provider_name != "ollama" and not api_key:
        print(constant.MISSING_API_KEY.format(RED, provider_name, RESET))
        print(constant.RUN_LIMON_CONFIG_OR_SET_THE)
        sys.exit(1)
    try:
        return create_provider(
            provider_name, api_key=api_key, model=cfg["model"], ollama_host=cfg.get("ollama_host", "")
        )
    except RuntimeError as e:
        print(constant.ERROR.format(RED, e, RESET))
        sys.exit(1)


def repl(cfg: dict):
    provider = build_provider(cfg)
    agent = Agent(provider, danger_threshold=cfg.get("danger_threshold", 5))
    decision = CLIToolDecision()

    print(BANNER)
    print(constant.PROVIDER_MODEL_THRESHOLD.format(DIM, cfg['provider'], cfg['model'], cfg.get('danger_threshold'), RESET))
    from .agent import find_project_instructions
    proj = find_project_instructions()
    if proj:
        print(constant.PROJECT_INSTRUCTIONS_LOADED.format(DIM, proj[0], RESET))
    print(constant.REPL_HELP.format(DIM, RESET))

    while True:
        try:
            user_input = input(constant.INPUT_PROMPT.format(CYAN, BOLD, RESET)).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not user_input:
            continue
        if user_input.lower() in ("exit", "quit", ":q"):
            break
        if user_input.lower() in ("/config",):
            run_setup_wizard()
            cfg = cfgmod.load_config()
            provider = build_provider(cfg)
            agent = Agent(provider, danger_threshold=cfg.get("danger_threshold", 5))
            print(constant.PROVIDER_MODEL_THRESHOLD.format(DIM, cfg['provider'], cfg['model'], cfg.get('danger_threshold'), RESET))
            continue
        if user_input.lower() in ("/model",):
            try:
                cfg["model"] = select_model(cfg)
            except (EOFError, KeyboardInterrupt):
                print()
                continue
            cfgmod.save_config(cfg)
            provider = build_provider(cfg)
            agent = Agent(provider, danger_threshold=cfg.get("danger_threshold", 5))
            print(constant.PROVIDER_MODEL_THRESHOLD.format(DIM, cfg['provider'], cfg['model'], cfg.get('danger_threshold'), RESET))
            continue
        if user_input.lower() in ("/reset",):
            agent.history = []
            print(constant.CONVERSATION_HISTORY_CLEARED.format(DIM, RESET))
            continue

        attempts = 0
        while True:
            try:
                answer = agent.run_turn(user_input, decision)
                break
            except ProviderError as e:
                print(constant.ERROR.format(RED, e, RESET))
                if e.retry_after is None or attempts >= 1:
                    answer = ""
                    break
                attempts += 1
                wait = int(e.retry_after) + 1
                print(constant.RETRYING_IN_SECONDS.format(YELLOW, wait, RESET))
                time.sleep(wait)
                continue
            except Exception as e:
                print(constant.ERROR.format(RED, e, RESET))
                answer = ""
                break

        if answer:
            print(answer)
        print()


def show_models(provider: str = ""):
    "Print the provider's current model list."
    from .services.models import list_models

    cfg = cfgmod.load_config()
    provider = provider or cfg["provider"]
    api_key = cfgmod.get_api_key(cfg, provider)
    if provider != "ollama" and not api_key:
        print(constant.MISSING_API_KEY_CONFIG_HINT.format(RED, provider, RESET))
        sys.exit(1)
    try:
        models = list_models(provider, api_key=api_key, ollama_host=cfg.get("ollama_host", ""))
    except Exception as e:
        print(constant.ERROR.format(RED, humanize_provider_error(e), RESET))
        sys.exit(1)
    if not models:
        print(constant.HAS_NO_AVAILABLE_MODELS.format(YELLOW, provider, RESET))
        return
    current = cfg["model"] if provider == cfg["provider"] else ""
    print(constant.MODELS.format(BOLD, provider, RESET, len(models)))
    for m in models:
        mark = f"  {GREEN}← selected{RESET}" if m == current else ""
        print(constant.INDENTED_TEXT.format(m, mark))
    print(constant.TO_SELECT_LIMON_CONFIG.format(DIM, RESET))


def uninstall():
    "Remove Limon configuration files."
    print(constant.CONFIG_DELETE_WARNING.format(YELLOW, BOLD, RESET))
    print(constant.THIS_WILL_DELETE_THE_FOLLOWING_FILES)
    print(constant.INDENTED_LINE.format(cfgmod.CONFIG_DIR))
    
    try:
        confirm = input(constant.ARE_YOU_SURE_NO_YES.format(RED, RESET, GREEN, RESET)).strip().lower()
    except (EOFError, KeyboardInterrupt):
        print(constant.OPERATION_CANCELLED_2.format(YELLOW, RESET))
        return
    
    if confirm not in ("e", "evet", "y", "yes"):
        print(constant.OPERATION_CANCELLED.format(YELLOW, RESET))
        return
    
    try:
        if os.path.exists(cfgmod.CONFIG_DIR):
            shutil.rmtree(cfgmod.CONFIG_DIR)
            print(constant.LIMON_CONFIGURATION_DELETED.format(GREEN, RESET))
        else:
            print(constant.NO_CONFIGURATION_FILES_EXIST.format(YELLOW, RESET))
    except Exception as e:
        print(constant.ERROR.format(RED, e, RESET))
        sys.exit(1)
    
    print(constant.TO_REMOVE_THE_PACKAGE_COMPLETELY)
    print(constant.PIP_UNINSTALL_COMMAND.format(CYAN, sys.executable, RESET))
    shortcut = shutil.which("limon")
    if shortcut:
        print(constant.YOU_CAN_THEN_REMOVE_THE_SHORTCUT.format(shortcut))


def main():
    parser = argparse.ArgumentParser(prog="limon", description=constant.CLI_DESCRIPTION)
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("config", help=constant.CONFIG_HELP)
    sub.add_parser("uninstall", help=constant.UNINSTALL_HELP)
    p_models = sub.add_parser("models", help=constant.MODELS_HELP)
    p_models.add_argument("provider", nargs="?", choices=PROVIDER_CHOICES, help=constant.PROVIDER_HELP)
    p_update = sub.add_parser("update", help=constant.UPDATE_HELP)
    p_update.add_argument("--check", action="store_true", help=constant.UPDATE_CHECK_HELP)
    from .daemon.cli import add_parsers as add_daemon_parsers
    add_daemon_parsers(sub)  # daemon, events, diagnose, approvals, approve, reject
    parser.add_argument("-V", "--version", action="version", version=f"limon {__version__}")
    parser.add_argument("-p", "--prompt", help=constant.PROMPT_HELP)
    args = parser.parse_args()

    if args.command == "update":
        from .services.update import run_update
        sys.exit(run_update(check_only=args.check))

    if args.command in ("daemon", "events", "diagnose", "approvals", "approve", "reject"):
        from .daemon.cli import dispatch as daemon_dispatch
        sys.exit(daemon_dispatch(args) or 0)

    cfg = cfgmod.load_config()

    if args.command == "models":
        show_models(args.provider or "")
        return

    if args.command == "config":
        run_setup_wizard()
        return

    if args.command == "uninstall":
        uninstall()
        return

    if not cfgmod.get_api_key(cfg, cfg["provider"]) and cfg["provider"] != "ollama":
        print(constant.SETUP_REQUIRED.format(YELLOW, RESET))
        run_setup_wizard()
        cfg = cfgmod.load_config()

    if args.prompt:
        provider = build_provider(cfg)
        agent = Agent(provider, danger_threshold=cfg.get("danger_threshold", 5))
        decision = CLIToolDecision()
        attempts = 0
        while True:
            try:
                print(agent.run_turn(args.prompt, decision))
                break
            except ProviderError as e:
                print(constant.ERROR.format(RED, e, RESET))
                if e.retry_after is None or attempts >= 1:
                    break
                attempts += 1
                wait = int(e.retry_after) + 1
                print(constant.RETRYING_IN_SECONDS.format(YELLOW, wait, RESET))
                time.sleep(wait)
                continue
            except Exception as e:
                print(constant.ERROR.format(RED, e, RESET))
                sys.exit(1)
        return

    repl(cfg)


def entrypoint():
    "Run the console entry point and handle interruption cleanly."
    # Windows console code pages may not encode every Unicode character.
    # Replace unsupported characters instead of failing when output is redirected.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print(constant.EXITING.format(DIM, RESET))
        sys.exit(0)


if __name__ == "__main__":
    entrypoint()
