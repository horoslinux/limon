"""
limon.cli
---------
Terminal arayüzü: REPL döngüsü, tool onay promptları, renkli çıktı ve
`limon config` ile ilk kurulum sihirbazı.
"""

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

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
RED = "\033[31m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
BLUE = "\033[34m"
MAGENTA = "\033[35m"
CYAN = "\033[36m"

BANNER = f"""
{YELLOW}{BOLD}  ██╗     ██╗███╗   ███╗ ██████╗ ███╗   ██╗{RESET}
{YELLOW}{BOLD}  ██║     ██║████╗ ████║██╔═══██╗████╗  ██║{RESET}
{YELLOW}{BOLD}  ██║     ██║██╔████╔██║██║   ██║██╔██╗ ██║{RESET}
{YELLOW}{BOLD}  ██║     ██║██║╚██╔╝██║██║   ██║██║╚██╗██║{RESET}
{YELLOW}{BOLD}  ███████╗██║██║ ╚═╝ ██║╚██████╔╝██║ ╚████║{RESET}
{YELLOW}{BOLD}  ╚══════╝╚═╝╚═╝     ╚═╝ ╚═════╝ ╚═╝  ╚═══╝{RESET}
{DIM}  Your AI command assistant{RESET}
"""

TOOL_ICONS = {
    "read_file": "📄",
    "write_file": "✏️",
    "edit_file": "🔧",
    "grep": "🔎",
    "glob": "🗂️",
    "web_fetch": "🌐",
    "delete_file": "🗑️",
    "list_dir": "📁",
    "run_command": "🖥️",
    "get_current_datetime": "🕒",
}


class CLIToolDecision(ToolDecision):
    def on_tool_start(self, tool_name, args):
        icon = TOOL_ICONS.get(tool_name, "🔧")
        summary = _summarize_args(tool_name, args)
        print(f"{DIM}{icon} {tool_name} {summary}{RESET}")

    def on_tool_result(self, tool_name, result):
        first_line = result.strip().splitlines()[0] if result.strip() else ""
        if "HATA" in first_line:
            print(f"{RED}  ✗ {first_line}{RESET}")

    def ask(self, tool_name: str, args: dict, assessment: DangerAssessment) -> bool:
        icon = TOOL_ICONS.get(tool_name, "🔧")
        summary = _summarize_args(tool_name, args)
        bar = "█" * assessment.score + "░" * (10 - assessment.score)
        color = RED if assessment.score >= 8 else YELLOW
        print()
        print(f"{color}{BOLD}⚠ APPROVAL REQUIRED{RESET}  [{color}{bar}{RESET}] {assessment.score}/10")
        print(f"  {icon} {BOLD}{tool_name}{RESET} {summary}")
        print(f"  {DIM}Reason: {assessment.describe()}{RESET}")
        try:
            answer = input(f"  Continue? [{GREEN}y{RESET}es / {RED}n{RESET}o]: ").strip().lower()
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
    """Seçim listesiyle model seçtirir (canlı liste; alınamazsa elle giriş).
    Sihirbaz ve REPL'deki /model tarafından kullanılır."""
    from .models import list_models
    from .picker import choose_model

    provider = cfg["provider"]
    suggested = cfgmod.suggest_model(
        provider, cfg.get("model", ""), provider_changed=bool(previous_provider) and provider != previous_provider
    )

    def fetch():
        key = cfgmod.get_api_key(cfg, provider)
        if provider != "ollama" and not key:
            raise RuntimeError("an API key is required to fetch the list")
        try:
            return list_models(provider, api_key=key, ollama_host=cfg.get("ollama_host", ""))
        except Exception as e:
            raise RuntimeError(humanize_provider_error(e))

    print(f"\n{BOLD}Select a model{RESET} ({provider})")
    return choose_model(suggested, fetch, current=cfg.get("model", ""))


def run_setup_wizard():
    cfg = cfgmod.load_config()
    print(BANNER)
    print("Initial setup / settings\n")

    try:
        print("Select a provider:")
        for i, p in enumerate(PROVIDER_CHOICES, 1):
            marker = " (current)" if p == cfg["provider"] else ""
            print(f"  {i}. {p}{marker}")
        previous_provider = cfg["provider"]
        choice = input(f"Selection [{PROVIDER_CHOICES.index(cfg['provider'])+1}]: ").strip()
        if choice:
            try:
                cfg["provider"] = PROVIDER_CHOICES[int(choice) - 1]
            except (ValueError, IndexError):
                print(f"{RED}Invalid selection; keeping the current provider.{RESET}")

        # Sıra: sağlayıcı -> anahtar/host -> model. Canlı model listesi için anahtar önce gerekir.
        if cfg["provider"] in ("openai", "gemini", "claude"):
            current = cfg["api_keys"].get(cfg["provider"], "")
            masked = (current[:4] + "..." + current[-4:]) if len(current) > 8 else ("(none)" if not current else current)
            key = input(f"{cfg['provider']} API key [{masked}]: ").strip()
            if key:
                cfg["api_keys"][cfg["provider"]] = key
        else:
            host = input(f"Ollama host [{cfg.get('ollama_host')}]: ").strip()
            if host:
                cfg["ollama_host"] = host

        cfg["model"] = select_model(cfg, previous_provider=previous_provider)

        threshold = input(f"Approval threshold (0-10) [{cfg.get('danger_threshold')}]: ").strip()
        if threshold:
            try:
                cfg["danger_threshold"] = max(0, min(10, int(threshold)))
            except ValueError:
                pass
    except (EOFError, KeyboardInterrupt):
        print(f"\n{YELLOW}Setup cancelled; changes were not saved.{RESET}")
        sys.exit(1)

    cfgmod.save_config(cfg)
    print(f"\n{GREEN}✓ Ayarlar kaydedildi:{RESET} {cfgmod.CONFIG_PATH}\n")


def build_provider(cfg: dict):
    provider_name = cfg["provider"]
    api_key = cfgmod.get_api_key(cfg, provider_name)
    if provider_name != "ollama" and not api_key:
        print(f"{RED}Error: {provider_name} is missing an API key.{RESET}")
        print(f"  Run 'limon config' or set the environment variable.")
        sys.exit(1)
    try:
        return create_provider(
            provider_name, api_key=api_key, model=cfg["model"], ollama_host=cfg.get("ollama_host", "")
        )
    except RuntimeError as e:
        print(f"{RED}Error: {e}{RESET}")
        sys.exit(1)


def repl(cfg: dict):
    provider = build_provider(cfg)
    agent = Agent(provider, danger_threshold=cfg.get("danger_threshold", 5))
    decision = CLIToolDecision()

    print(BANNER)
    print(f"{DIM}provider: {cfg['provider']} | model: {cfg['model']} | threshold: {cfg.get('danger_threshold')}{RESET}")
    from .agent import find_project_instructions
    proj = find_project_instructions()
    if proj:
        print(f"{DIM}project instructions loaded: {proj[0]}{RESET}")
    print(f"{DIM}/model: select model | /config: settings | /reset: clear conversation | exit / Ctrl+D to quit{RESET}\n")

    while True:
        try:
            user_input = input(f"{CYAN}{BOLD}> {RESET}").strip()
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
            print(f"{DIM}provider: {cfg['provider']} | model: {cfg['model']} | threshold: {cfg.get('danger_threshold')}{RESET}")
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
            print(f"{DIM}provider: {cfg['provider']} | model: {cfg['model']} | threshold: {cfg.get('danger_threshold')}{RESET}")
            continue
        if user_input.lower() in ("/reset",):
            agent.history = []
            print(f"{DIM}Conversation history cleared.{RESET}")
            continue

        attempts = 0
        while True:
            try:
                answer = agent.run_turn(user_input, decision)
                break
            except ProviderError as e:
                print(f"{RED}Error: {e}{RESET}")
                if e.retry_after is None or attempts >= 1:
                    answer = ""
                    break
                attempts += 1
                wait = int(e.retry_after) + 1
                print(f"{YELLOW}Retrying in {wait} seconds...{RESET}")
                time.sleep(wait)
                continue
            except Exception as e:
                print(f"{RED}Error: {e}{RESET}")
                answer = ""
                break

        if answer:
            print(answer)
        print()


def show_models(provider: str = ""):
    """`limon models [sağlayıcı]`: sağlayıcının canlı model listesini yazdır."""
    from .models import list_models

    cfg = cfgmod.load_config()
    provider = provider or cfg["provider"]
    api_key = cfgmod.get_api_key(cfg, provider)
    if provider != "ollama" and not api_key:
        print(f"{RED}Error: {provider} is missing an API key.{RESET} 'limon config' to configure it.")
        sys.exit(1)
    try:
        models = list_models(provider, api_key=api_key, ollama_host=cfg.get("ollama_host", ""))
    except Exception as e:
        print(f"{RED}Error: {humanize_provider_error(e)}{RESET}")
        sys.exit(1)
    if not models:
        print(f"{YELLOW}{provider} has no available models.{RESET}")
        return
    current = cfg["model"] if provider == cfg["provider"] else ""
    print(f"{BOLD}{provider}{RESET} models ({len(models)}):")
    for m in models:
        mark = f"  {GREEN}← selected{RESET}" if m == current else ""
        print(f"  {m}{mark}")
    print(f"\n{DIM}To select: limon config{RESET}")


def uninstall():
    """Limon ayarlarını ve yapılandırma dosyalarını kaldır."""
    print(f"{YELLOW}{BOLD}⚠ Warning: Limon configuration will be deleted!{RESET}\n")
    print(f"This will delete the following files:")
    print(f"  {cfgmod.CONFIG_DIR}/\n")
    
    try:
        confirm = input(f"Are you sure? [{RED}n{RESET}o / {GREEN}y{RESET}es]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print(f"\n{YELLOW}Operation cancelled.{RESET}")
        return
    
    if confirm not in ("e", "evet", "y", "yes"):
        print(f"{YELLOW}Operation cancelled.{RESET}")
        return
    
    try:
        if os.path.exists(cfgmod.CONFIG_DIR):
            shutil.rmtree(cfgmod.CONFIG_DIR)
            print(f"\n{GREEN}✓ Limon configuration deleted.{RESET}")
        else:
            print(f"\n{YELLOW}No configuration files exist.{RESET}")
    except Exception as e:
        print(f"{RED}Error: {e}{RESET}")
        sys.exit(1)
    
    print(f"\nTo remove the package completely:")
    print(f"  {CYAN}\"{sys.executable}\" -m pip uninstall limon{RESET}")
    shortcut = shutil.which("limon")
    if shortcut:
        print(f"You can then remove the shortcut: {shortcut}")


def main():
    parser = argparse.ArgumentParser(prog="limon", description="Your AI command assistant")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("config", help="Configure provider, API key and threshold")
    sub.add_parser("uninstall", help="Remove Limon configuration and settings")
    p_models = sub.add_parser("models", help="Show the provider's current models")
    p_models.add_argument("provider", nargs="?", choices=PROVIDER_CHOICES, help="default: configured provider")
    p_update = sub.add_parser("update", help="Update Limon to the latest version")
    p_update.add_argument("--check", action="store_true", help="Check for updates only")
    from .daemon.cli import add_parsers as add_daemon_parsers
    add_daemon_parsers(sub)  # daemon, events, diagnose, approvals, approve, reject
    parser.add_argument("-V", "--version", action="version", version=f"limon {__version__}")
    parser.add_argument("-p", "--prompt", help="Run a single prompt without opening the REPL")
    args = parser.parse_args()

    if args.command == "update":
        from .update import run_update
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
        print(f"{YELLOW}Limon does not appear to be configured yet.{RESET}")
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
                print(f"{RED}Error: {e}{RESET}")
                if e.retry_after is None or attempts >= 1:
                    break
                attempts += 1
                wait = int(e.retry_after) + 1
                print(f"{YELLOW}Retrying in {wait} seconds...{RESET}")
                time.sleep(wait)
                continue
            except Exception as e:
                print(f"{RED}Error: {e}{RESET}")
                sys.exit(1)
        return

    repl(cfg)


def entrypoint():
    """Konsol betiği (limon.exe / limon) buradan başlar; beklenmedik
    Ctrl+C / EOF durumlarında çirkin bir traceback yerine temiz çıkış yapar."""
    # Windows'ta konsol kod sayfası (ör. cp1254) her Unicode simgeyi (←, █, emoji)
    # kodlayamaz; çıktı yönlendirildiğinde UnicodeEncodeError ile çökmek yerine
    # kodlanamayan karakterleri '?' ile değiştir.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print(f"\n{DIM}Exiting.{RESET}")
        sys.exit(0)


if __name__ == "__main__":
    entrypoint()
