"Run the assistant loop and return tool results to the model until it responds."

import locale
from typing import Callable, List, Optional

from . import constant
from . import danger
from .errors import ProviderError, humanize_provider_error
from .tools import TOOL_DEFINITIONS, TOOL_IMPLEMENTATIONS
from .providers.base import BaseProvider, ToolCall

MAX_TOOL_ITERATIONS = 12

SYSTEM_PROMPT = constant.AGENT_SYSTEM_PROMPT


PROJECT_FILE = "LIMON.md"
MAX_PROJECT_FILE_CHARS = 20_000


def find_project_instructions(start_dir: Optional[str] = None) -> Optional[tuple]:
    "Find the nearest LIMON.md and return its path and content, or None."
    import os

    cur = os.path.abspath(start_dir or os.getcwd())
    home = os.path.expanduser("~")
    while True:
        candidate = os.path.join(cur, PROJECT_FILE)
        if os.path.isfile(candidate):
            try:
                try:
                    with open(candidate, "r", encoding="utf-8") as f:
                        content = f.read(MAX_PROJECT_FILE_CHARS)
                except UnicodeDecodeError:
                    with open(candidate, "r", encoding=locale.getpreferredencoding(False), errors="replace") as f:
                        content = f.read(MAX_PROJECT_FILE_CHARS)
                return candidate, content
            except OSError:
                return None
        parent = os.path.dirname(cur)
        if parent == cur or cur == home:  # Stop at the home directory.
            return None
        cur = parent


def build_system_prompt(start_dir: Optional[str] = None) -> str:
    found = find_project_instructions(start_dir)
    if not found:
        return SYSTEM_PROMPT
    path, content = found
    return (
        SYSTEM_PROMPT
        + constant.PROJECT_INSTRUCTIONS_PROMPT.format(path)
        + "<project_instructions>\n" + content.strip() + "\n</project_instructions>\n"
    )


class ToolDecision:
    "Interface for requesting approval from the user."

    def ask(self, tool_name: str, args: dict, assessment: danger.DangerAssessment) -> bool:
        raise NotImplementedError

    def on_tool_start(self, tool_name: str, args: dict):
        pass

    def on_tool_result(self, tool_name: str, result: str):
        pass


def _assess_tool_call(tool_def: dict, args: dict) -> danger.DangerAssessment:
    kind = tool_def.get("danger", "none")
    if kind == "command":
        return danger.assess_command(args.get("command", ""))
    if kind == "file_write":
        import os
        path = os.path.expanduser(args.get("path", ""))
        return danger.assess_file_write(path, is_overwrite=os.path.exists(path))
    if kind == "file_delete":
        return danger.assess_file_delete(args.get("path", ""))
    if kind == "file_read":
        return danger.assess_file_read(args.get("path", "."))
    if kind == "network":
        return danger.assess_url(args.get("url", ""))
    return danger.DangerAssessment(score=0, reasons=[])


class Agent:
    def __init__(self, provider: BaseProvider, danger_threshold: int = 5):
        self.provider = provider
        self.danger_threshold = danger_threshold
        self.history: List[dict] = []
        self.tool_defs_by_name = {t["name"]: t for t in TOOL_DEFINITIONS}
        self.system_prompt = build_system_prompt()

    def run_turn(self, user_message: str, decision: ToolDecision) -> str:
        self.history.append({"role": "user", "content": user_message})

        for _ in range(MAX_TOOL_ITERATIONS):
            try:
                result = self.provider.chat(self.system_prompt, self.history, TOOL_DEFINITIONS)
            except ProviderError:
                raise
            except Exception as e:
                raise humanize_provider_error(e)

            if not result.tool_calls:
                text = result.text or constant.EMPTY_RESPONSE
                self.history.append({"role": "assistant", "content": text})
                return result.text

            tool_results = []
            for tc in result.tool_calls:
                tool_def = self.tool_defs_by_name.get(tc.name)
                if tool_def is None:
                    tool_results.append(constant.UNKNOWN_TOOL.format(tc.name))
                    continue

                assessment = _assess_tool_call(tool_def, tc.arguments)
                threshold = self.danger_threshold
                if assessment.score >= threshold:
                    approved = decision.ask(tc.name, tc.arguments, assessment)
                    if not approved:
                        tool_results.append(
                            constant.ACTION_CANCELLED
                        )
                        continue

                decision.on_tool_start(tc.name, tc.arguments)
                impl = TOOL_IMPLEMENTATIONS[tc.name]
                try:
                    tool_output = impl(tc.arguments)
                except Exception as e:
                    tool_output = constant.TOOL_EXECUTION_FAILED.format(e)
                decision.on_tool_result(tc.name, tool_output)
                tool_results.append(tool_output)

            self.provider.append_tool_results(
                self.history, result.raw_assistant_message, result.tool_calls, tool_results
            )

        return constant.TOO_MANY_TOOL_CALLS
