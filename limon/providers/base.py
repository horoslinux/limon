"Common interface and message types for all providers."

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: Dict[str, Any]


@dataclass
class ChatResult:
    text: str
    tool_calls: List[ToolCall] = field(default_factory=list)
    raw_assistant_message: Any = None  # Provider-specific data to send back on the next turn.


class BaseProvider:
    name = "base"

    def __init__(self, api_key: str, model: str, **kwargs):
        self.api_key = api_key
        self.model = model

    def chat(self, system_prompt: str, history: List[dict], tools: List[dict]) -> ChatResult:
        raise NotImplementedError

    def append_tool_results(self, history: List[dict], assistant_msg: Any,
                             tool_calls: List[ToolCall], results: List[str]) -> None:
        "Append the assistant message and tool results in the provider's format."
        raise NotImplementedError
