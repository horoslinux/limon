"A numbered terminal model picker using the standard library."

from .. import constant

from typing import Callable, List, Optional

PAGE = 25


def choose_model(
    suggested: str,
    fetch: Callable[[], List[str]],
    ask: Optional[Callable[[str], str]] = None,
    say: Optional[Callable[[str], None]] = None,
    current: str = "",
) -> str:
    "Select a model from the live list, or enter a name if the list is unavailable.\\nThe caller may supply input and output functions for testing."
    ask = ask or input
    say = say or print
    default = suggested or current
    try:
        models = list(fetch())
    except Exception as e:  # Network, key, or quota errors should not prevent manual selection.
        say(constant.COULD_NOT_FETCH_THE_LIVE_MODEL.format(e))
        models = []

    if not models:
        name = ask(constant.MODEL_NAME.format(default)).strip()
        return name or default

    # Show the suggested or current model first, even if it is absent from the list.
    ordered = [m for m in models if m != default]
    if default:
        ordered.insert(0, default)
    flt = ""
    while True:
        shown = [m for m in ordered if flt.lower() in m.lower()] if flt else ordered
        say("")
        if not shown:
            say(constant.MATCHES_NO_MODELS_ENTER_TO_CLEAR.format(flt))
        for i, m in enumerate(shown[:PAGE], 1):
            tags = []
            if m == default:
                tags.append("default" if m not in models else constant.PICKER_SUGGESTED_TAG)
                if m not in models:
                    tags[-1] += constant.PICKER_NOT_IN_LIST
            say(f"  {i:>2}. {m}" + (f"  ({tags[0]})" if tags else ""))
        if len(shown) > PAGE:
            say(constant.MORE_MODELS_FILTER_WITH_TEXT.format(len(shown) - PAGE))
        raw = ask(constant.MODEL_NUMBER_NAME_FILTER_ENTER.format(default)).strip()
        if not raw:
            return default
        if raw.startswith("/"):
            flt = raw[1:].strip()
            continue
        if raw.isdigit():
            idx = int(raw)
            if 1 <= idx <= min(len(shown), PAGE):
                return shown[idx - 1]
            say(constant.INVALID_SELECTION_NUMBER.format(raw, min(len(shown), PAGE)))
            continue
        return raw  # Accept a custom or new model name.
