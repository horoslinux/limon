"Convert provider SDK errors into concise English messages and extract retry delays."

import re
from typing import Optional

from . import constant


class ProviderError(Exception):
    "A provider error suitable for display to the user."

    def __init__(self, message: str, retry_after: Optional[float] = None, raw: Optional[str] = None):
        super().__init__(message)
        self.retry_after = retry_after
        self.raw = raw


def _parse_retry_after(text: str) -> Optional[float]:
    # google-genai: "retryDelay': '41s'" or "Please retry in 41.34s"
    for pattern in (
        r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s",
        r"retry in\s+(\d+(?:\.\d+)?)s",
        r"retry-after['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)",
    ):
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            try:
                return float(m.group(1))
            except ValueError:
                pass
    return None


def _extract_field(text: str, key: str) -> Optional[str]:
    m = re.search(rf"['\"]{key}['\"]\s*:\s*['\"]([^'\"]+)['\"]", text)
    return m.group(1) if m else None


def humanize_provider_error(e: Exception) -> ProviderError:
    text = str(e)
    lower = text.lower()

    if "429" in text or "resource_exhausted" in lower or "rate limit" in lower or "quota" in lower:
        quota_id = _extract_field(text, "quotaId") or ""
        quota_value = _extract_field(text, "quotaValue")
        model = _extract_field(text, "model")
        retry_after = _parse_retry_after(text)
        is_daily = "day" in quota_id.lower()

        detail = ""
        if quota_value and model:
            detail = constant.QUOTA_DAILY_DETAIL.format(quota_value, model) if is_daily else constant.QUOTA_MODEL_DETAIL.format(quota_value, model)
        elif quota_value:
            detail = f" (limit: {quota_value})"

        if is_daily:
            # A short retry delay will not help with an exhausted daily quota.
            msg = (
                constant.DAILY_QUOTA_EXHAUSTED.format(detail)
            )
            return ProviderError(msg, retry_after=None, raw=text)

        msg = constant.RATE_LIMIT_REACHED.format(detail)
        if retry_after:
            msg += constant.RETRY_AFTER_SUFFIX.format(int(retry_after) + 1)
        else:
            msg += constant.WAIT_AND_RETRY_SUFFIX
        return ProviderError(msg, retry_after=retry_after, raw=text)

    if "401" in text or "unauthorized" in lower or "invalid api key" in lower or "authentication" in lower or "permission_denied" in lower:
        return ProviderError(
            constant.API_KEY_INVALID,
            raw=text,
        )

    if "timeout" in lower or "timed out" in lower:
        return ProviderError(constant.REQUEST_TIMED_OUT, raw=text)

    if "connection" in lower and ("refused" in lower or "error" in lower or "failed" in lower):
        return ProviderError(
            constant.PROVIDER_CONNECTION_FAILED,
            raw=text,
        )

    if "model not found" in lower or "does not exist" in lower or "404" in text:
        return ProviderError(
            constant.MODEL_NOT_FOUND,
            raw=text,
        )

    short = text if len(text) < 300 else text[:300] + "…"
    return ProviderError(constant.PROVIDER_ERROR.format(short), raw=text)