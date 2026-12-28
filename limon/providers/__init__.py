from .. import constant
from .base import BaseProvider, ChatResult, ToolCall
from .claude_provider import ClaudeProvider
from .gemini_provider import GeminiProvider
from .ollama_provider import OllamaProvider
from .openai_provider import OpenAIProvider

PROVIDER_CHOICES = ["openai", "gemini", "claude", "ollama"]


def create_provider(provider_name: str, api_key: str, model: str, ollama_host: str = "http://localhost:11434") -> BaseProvider:
    if provider_name == "openai":
        return OpenAIProvider(api_key=api_key, model=model)
    elif provider_name == "gemini":
        return GeminiProvider(api_key=api_key, model=model)
    elif provider_name == "claude":
        return ClaudeProvider(api_key=api_key, model=model)
    elif provider_name == "ollama":
        return OllamaProvider(api_key=api_key, model=model, host=ollama_host)
    else:
        raise ValueError(constant.UNKNOWN_PROVIDER.format(provider_name))
