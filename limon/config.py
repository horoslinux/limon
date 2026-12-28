"Store user settings in ~/.config/limon/config.json."

import json
import os

CONFIG_DIR = os.environ.get("LIMON_CONFIG_DIR") or os.path.expanduser("~/.config/limon")  # Can be overridden for system-wide daemon installations.
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

DEFAULT_MODELS = {
    "openai": "gpt-4.1",
    "gemini": "gemini-flash-latest",
    "claude": "claude-sonnet-5-5",
    "ollama": "llama3.1",
}

def suggest_model(provider: str, current_model: str = "", provider_changed: bool = False) -> str:
    "Return the current model or the new provider's default when the provider changes."
    default = DEFAULT_MODELS.get(provider, "")
    if provider_changed or not current_model:
        return default
    # Do not suggest another provider's default model from an older config.
    other_defaults = {m for p, m in DEFAULT_MODELS.items() if p != provider}
    if current_model in other_defaults:
        return default
    return current_model


DEFAULTS = {
    "provider": "claude",
    "model": DEFAULT_MODELS["claude"],
    "danger_threshold": 5,
    "ollama_host": "http://localhost:11434",
    "api_keys": {
        "openai": "",
        "gemini": "",
        "claude": "",
    },
}


def load_config() -> dict:
    if not os.path.exists(CONFIG_PATH):
        return dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            raw = f.read().strip()
        if not raw:
            return dict(DEFAULTS)
        data = json.loads(raw)
    except (json.JSONDecodeError, OSError):
        # Back up a corrupt or empty config before returning to defaults.
        try:
            corrupt_backup = CONFIG_PATH + ".corrupt"
            os.replace(CONFIG_PATH, corrupt_backup)
        except OSError:
            pass
        return dict(DEFAULTS)
    merged = dict(DEFAULTS)
    merged.update(data)
    merged["api_keys"] = {**DEFAULTS["api_keys"], **data.get("api_keys", {})}
    return merged


def save_config(cfg: dict) -> None:
    os.makedirs(CONFIG_DIR, exist_ok=True)
    tmp_path = CONFIG_PATH + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, CONFIG_PATH)  # Atomic replacement.
    os.chmod(CONFIG_PATH, 0o600)


def get_api_key(cfg: dict, provider: str) -> str:
    "Read the key from configuration, then from the environment."
    env_map = {
        "openai": "OPENAI_API_KEY",
        "gemini": "GEMINI_API_KEY",
        "claude": "ANTHROPIC_API_KEY",
    }
    key = cfg.get("api_keys", {}).get(provider, "")
    if key:
        return key
    return os.environ.get(env_map.get(provider, ""), "")
