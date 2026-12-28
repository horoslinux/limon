"""Web search (opt-in). Goal: find the known cause or fix of a current error.

Why client side and provider independent?
  Providers' built-in web search runs the query on their side, where we cannot see or filter it,
  differs between providers and does not exist in Ollama. Here the model only proposes a QUERY
  TEXT (the typed `search_web` tool); we sanitize it, run it, filter the results and return them
  as "untrusted data".

Security:
  - Off by default; enabling it means accepting that queries go to the search service you chose.
  - Query: secrets, IPs, e-mail addresses, home paths, URLs, long random strings and IDs are removed
    and it is limited to 120 characters. (Host names cannot be removed automatically: you can review
    every query sent in the 'web_search' records of the audit log.)
  - Only result title/snippet/URL are read; result pages are NOT downloaded (no SSRF or in-page
    prompt injection surface).
  - Results are given in a <data> block; the policy engine still validates every action itself.
  - There is a round limit per diagnosis and a daily query limit; on errors the model is told and
    the daemon keeps running."""

import datetime
import os
import re
from typing import Callable, List
from urllib.parse import urlparse

from .. import constant
from .redact import redact, safe

MAX_QUERY_CHARS = 120
BRAVE_URL = "https://api.search.brave.com/res/v1/web/search"

SEARCH_TOOL = {
    "name": "search_web",
    "description": (
        constant.SEARCH_TOOL_DESCRIPTION
    ),
    "parameters": {
        "type": "object",
        "properties": {"query": {"type": "string", "description": constant.SEARCH_QUERY_DESCRIPTION}},
        "required": ["query"],
    },
}

_STRIP = [
    re.compile(r"https?://\S+"),
    re.compile(r"\b[\w.+-]+@[\w-]+(\.[\w-]+)+\b"),                                  # e-mail
    re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b"),                            # IPv4
    re.compile(r"\b(?:[0-9a-fA-F]{1,4}:){2,7}[0-9a-fA-F]{0,4}\b"),                  # IPv6 / MAC
    re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"),  # UUID
    re.compile(r"(?:/home|/root|/Users)/[^\s\"']*"),                                # home directory paths
    re.compile(r"\b[A-Za-z0-9+/=_\-]{24,}\b"),                                      # long random string / token
]


def sanitize_query(q) -> str:
    """Clean the model's proposed query before it leaves the machine. Returns '' if nothing is left."""
    if not isinstance(q, str):
        return ""
    q = redact(q)
    for rx in _STRIP:
        q = rx.sub(" ", q)
    q = q.replace(constant.REDACTED, " ")
    q = re.sub(r"[\x00-\x1f\"'`<>{}|\\]", " ", q)
    q = re.sub(r"\s+", " ", q).strip()
    if len(q) > MAX_QUERY_CHARS:
        q = q[:MAX_QUERY_CHARS].rsplit(" ", 1)[0]
    return q if len(re.findall(r"[A-Za-zÇĞİÖŞÜçğıöşü]{3,}", q)) >= 1 else ""


class SearchBackend:
    name = "base"

    def search(self, query: str, count: int) -> List[dict]:
        """[{title, url, snippet}]"""
        raise NotImplementedError


class SearxngBackend(SearchBackend):
    """Your self-hosted SearXNG (json output must be enabled in settings.yml)."""
    name = "searxng"

    def __init__(self, base_url: str, timeout: int = 15):
        u = urlparse(base_url)
        if u.scheme not in ("http", "https") or not u.netloc:
            raise ValueError(constant.SEARCH_BAD_URL)
        self.base, self.timeout = base_url.rstrip("/"), timeout

    def search(self, query, count):
        import requests
        r = requests.get(self.base + "/search", params={"q": query, "format": "json", "safesearch": 1},
                         timeout=self.timeout, allow_redirects=False, headers={"User-Agent": "limon-daemon"})
        if r.status_code != 200:
            raise RuntimeError(constant.SEARXNG_HTTP_ERROR.format(r.status_code))
        return [{"title": x.get("title", ""), "url": x.get("url", ""), "snippet": x.get("content", "")}
                for x in (r.json().get("results") or [])[:count]]


class BraveBackend(SearchBackend):
    name = "brave"

    def __init__(self, api_key: str, endpoint: str = BRAVE_URL, timeout: int = 15):
        if not api_key:
            raise ValueError(constant.BRAVE_KEY_REQUIRED)
        self.key, self.endpoint, self.timeout = api_key, endpoint, timeout

    def search(self, query, count):
        import requests
        r = requests.get(self.endpoint, params={"q": query, "count": count}, timeout=self.timeout, allow_redirects=False,
                         headers={"X-Subscription-Token": self.key, "Accept": "application/json", "User-Agent": "limon-daemon"})
        if r.status_code != 200:
            raise RuntimeError(constant.BRAVE_HTTP_ERROR.format(r.status_code))
        return [{"title": x.get("title", ""), "url": x.get("url", ""), "snippet": x.get("description", "")}
                for x in ((r.json().get("web") or {}).get("results") or [])[:count]]


def build_backend(dcfg, cfg: dict) -> tuple:
    """(backend | None, warning | None). With incomplete config the daemon runs without search."""
    mode = dcfg.web_search
    if mode == "off":
        return None, None
    try:
        if mode == "searxng":
            return SearxngBackend(dcfg.web_search_url), None
        if mode == "brave":
            key = (cfg.get("api_keys", {}) or {}).get("brave") or os.environ.get("BRAVE_API_KEY", "")
            return BraveBackend(key), None
    except ValueError as e:
        return None, constant.SEARCH_UNAVAILABLE.format(mode, e)
    return None, None


class WebSearcher:
    """Rate limit + sanitizing + formatting. search() never raises."""

    def __init__(self, backend: SearchBackend, cfg, store, audit, clock: Callable[[], float]):
        self.backend, self.cfg, self.store, self.audit, self.clock = backend, cfg, store, audit, clock
        self.max_rounds = cfg.web_search_max_rounds

    def _take_quota(self) -> bool:
        day = datetime.datetime.fromtimestamp(self.clock()).strftime("%Y%m%d")
        key = f"websearch:{day}"
        n = int(self.store.kv_get(key, "0") or 0)
        if n >= self.cfg.web_search_daily_limit:
            return False
        self.store.kv_set(key, str(n + 1))
        return True

    def search(self, raw_query) -> str:
        q = sanitize_query(raw_query)
        if not q:
            return constant.SEARCH_EMPTY_QUERY
        if not self._take_quota():
            self.audit.write("web_search_blocked", reason=constant.SEARCH_DAILY_LIMIT_REASON)
            return constant.SEARCH_DAILY_LIMIT
        try:
            results = self.backend.search(q, self.cfg.web_search_results)
        except Exception as e:
            self.audit.write("web_search", query=q, backend=self.backend.name, error=str(e))
            return constant.SEARCH_FAILED.format(safe(str(e), 150, False))
        self.audit.write("web_search", query=q, backend=self.backend.name, results=len(results))
        if not results:
            return constant.SEARCH_NO_RESULTS
        lines = []
        for i, r in enumerate(results, 1):
            host = urlparse(r["url"]).netloc[:80]
            lines.append(f"{i}. {safe(r['title'], 150, False)} ({host})\n   {safe(r['snippet'], 300, False)}")
        body = "\n".join(lines).replace(constant.DATA_END, "")
        return (constant.SEARCH_RESULTS + body + "\n" + constant.DATA_END)
