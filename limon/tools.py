"Implement the tools available to the assistant."

import datetime
import fnmatch
import glob as globmod
import os
import re
import shutil
import subprocess
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

from . import constant

BACKUP_DIR_NAME = ".limon_backups"


def get_current_datetime(_args: dict) -> str:
    now = datetime.datetime.now()
    weekdays = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    return (
        f"{now.strftime('%Y-%m-%d %H:%M:%S')} "
        f"({weekdays[now.weekday()]}, {now.day} "
        f"{['January','February','March','April','May','June','July','August','September','October','November','December'][now.month-1]} "
        f"{now.year})"
    )


def read_file(args: dict) -> str:
    path = os.path.expanduser(args["path"])
    if not os.path.exists(path):
        return constant.TOOL_FILE_NOT_FOUND.format(path)
    if os.path.getsize(path) > 2_000_000:
        return constant.TOOL_FILE_TOO_LARGE.format(path)
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except Exception as e:
        return constant.TOOL_READ_FAILED.format(e)

    start, end = args.get("start_line"), args.get("end_line")
    if start is None and end is None:
        return f"--- {path} ({len(content)} characters) ---\n{content}"

    lines = content.splitlines()
    total = len(lines)
    s = max(1, int(start or 1))
    e = min(total, int(end or total))
    if s > total:
        return constant.TOOL_START_LINE_TOO_LARGE.format(s, total, path)
    if e < s:
        return constant.TOOL_END_LINE_TOO_SMALL.format(e, s)
    numbered = "\n".join(f"{i}\t{lines[i - 1]}" for i in range(s, e + 1))
    return f"--- {path} (lines {s}-{e} / {total}) ---\n{numbered}"


def list_dir(args: dict) -> str:
    path = os.path.expanduser(args.get("path", "."))
    if not os.path.isdir(path):
        return constant.TOOL_DIRECTORY_NOT_FOUND.format(path)
    entries = sorted(os.listdir(path))
    lines = []
    for e in entries:
        full = os.path.join(path, e)
        tag = "/" if os.path.isdir(full) else ""
        lines.append(f"{e}{tag}")
    return constant.TOOL_DIRECTORY_HEADER.format(path) + "\n".join(lines) if lines else constant.TOOL_DIRECTORY_EMPTY.format(path)


def _make_backup(path: str) -> str:
    os.makedirs(os.path.join(os.path.dirname(path) or ".", BACKUP_DIR_NAME), exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")  # Include microseconds to avoid overwriting backups.
    backup_dir = os.path.join(os.path.dirname(path) or ".", BACKUP_DIR_NAME)
    backup_path = os.path.join(backup_dir, f"{os.path.basename(path)}.{ts}.bak")
    n = 1
    while os.path.exists(backup_path):
        backup_path = os.path.join(backup_dir, f"{os.path.basename(path)}.{ts}_{n}.bak")
        n += 1
    shutil.copy2(path, backup_path)
    return backup_path


def write_file(args: dict) -> str:
    path = os.path.expanduser(args["path"])
    content = args.get("content", "")
    existed = os.path.exists(path)
    backup_msg = ""
    if existed:
        try:
            backup_path = _make_backup(path)
            backup_msg = constant.TOOL_BACKUP_CREATED.format(backup_path)
        except Exception as e:
            backup_msg = constant.TOOL_BACKUP_FAILED.format(e)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
    except Exception as e:
        return constant.TOOL_WRITE_FAILED.format(e)
    return constant.TOOL_WROTE.format(path, len(content), backup_msg)


def edit_file(args: dict) -> str:
    "Replace an exact text fragment in a file."
    path = os.path.expanduser(args["path"])
    old = args.get("old_string", "")
    new = args.get("new_string", "")
    replace_all = bool(args.get("replace_all", False))

    if not os.path.isfile(path):
        return constant.TOOL_FILE_NOT_FOUND.format(path)
    if not old:
        return constant.TOOL_OLD_STRING_EMPTY
    if old == new:
        return constant.TOOL_STRINGS_IDENTICAL
    try:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()
    except Exception as e:
        return constant.TOOL_READ_FAILED.format(e)

    count = content.count(old)
    if count == 0:
        return constant.TOOL_OLD_STRING_NOT_FOUND
    if count > 1 and not replace_all:
        return (
            constant.TOOL_OLD_STRING_AMBIGUOUS.format(count)
        )

    updated = content.replace(old, new) if replace_all else content.replace(old, new, 1)
    backup_msg = ""
    try:
        backup_msg = constant.TOOL_BACKUP_CREATED.format(_make_backup(path))
    except Exception as e:
        backup_msg = constant.TOOL_BACKUP_FAILED.format(e)
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(updated)
    except Exception as e:
        return constant.TOOL_WRITE_FAILED.format(e)
    n = count if replace_all else 1
    return constant.TOOL_EDITED.format(path, n, backup_msg)


SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", BACKUP_DIR_NAME, ".mypy_cache", ".pytest_cache"}
SENSITIVE_FILE_RE = re.compile(r"(^\.env(\..*)?$|^id_(rsa|dsa|ecdsa|ed25519)(\.pub)?$|\.pem$|\.key$|^credentials$)", re.I)


def _iter_files(root: str):
    if os.path.isfile(root):
        yield root
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            yield os.path.join(dirpath, name)


def grep(args: dict) -> str:
    "Search file contents with a regular expression."
    pattern = args["pattern"]
    root = os.path.expanduser(args.get("path", "."))
    file_glob = args.get("glob")
    max_results = min(int(args.get("max_results", 100)), 500)
    flags = re.IGNORECASE if args.get("ignore_case") else 0
    try:
        rx = re.compile(pattern, flags)
    except re.error as e:
        return constant.TOOL_BAD_REGEX.format(e)
    if not os.path.exists(root):
        return constant.TOOL_PATH_NOT_FOUND.format(root)

    results = []
    files_scanned = 0
    for fp in _iter_files(root):
        name = os.path.basename(fp)
        if SENSITIVE_FILE_RE.search(name):
            continue
        if file_glob and not fnmatch.fnmatch(name, file_glob):
            continue
        try:
            if os.path.getsize(fp) > 2_000_000:
                continue
            with open(fp, "rb") as fb:
                if b"\0" in fb.read(2048):
                    continue  # binary file
            with open(fp, "r", encoding="utf-8", errors="replace") as f:
                files_scanned += 1
                for lineno, line in enumerate(f, 1):
                    if rx.search(line):
                        results.append(f"{fp}:{lineno}: {line.rstrip()[:300]}")
                        if len(results) >= max_results:
                            break
        except OSError:
            continue
        if len(results) >= max_results:
            break

    if not results:
        return constant.TOOL_NO_MATCHES.format(files_scanned)
    head = constant.TOOL_MATCHES_HEADER.format(len(results), files_scanned)
    if len(results) >= max_results:
        head += constant.TOOL_RESULT_LIMIT.format(max_results)
    return head + "\n" + "\n".join(results)


def glob_files(args: dict) -> str:
    "List files matching a glob pattern."
    pattern = args["pattern"]
    root = os.path.expanduser(args.get("path", "."))
    if not os.path.isdir(root):
        return constant.TOOL_DIRECTORY_NOT_FOUND.format(root)
    matches = []
    for p in globmod.glob(os.path.join(root, pattern), recursive=True):
        parts = set(os.path.relpath(p, root).split(os.sep))
        if parts & SKIP_DIRS:
            continue
        matches.append(p)
    matches.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    if not matches:
        return constant.TOOL_NO_MATCHING_FILES
    shown = matches[:200]
    extra = constant.TOOL_MORE_FILES.format(len(matches) - 200) if len(matches) > 200 else ""
    return constant.TOOL_FILES_HEADER.format(len(matches)) + "\n".join(shown) + extra


class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "head"}
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "pre"}

    def __init__(self):
        super().__init__()
        self.parts = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def web_fetch(args: dict) -> str:
    "Fetch a web page as readable text."
    import requests
    from . import danger

    url = args["url"]
    max_chars = min(int(args.get("max_chars", 8000)), 30000)
    if urlparse(url).scheme not in ("http", "https"):
        return constant.TOOL_HTTP_ONLY
    start_private = danger.is_private_host(urlparse(url).hostname or "")

    try:
        for _ in range(5):  # follow redirects manually: block escaping from a public address to a local one
            resp = requests.get(
                url, timeout=20, allow_redirects=False, stream=True,
                headers={"User-Agent": "limon/1.0 (+https://github.com/horoslinux/limon)"},
            )
            if resp.is_redirect and resp.headers.get("Location"):
                url = urljoin(url, resp.headers["Location"])
                if urlparse(url).scheme not in ("http", "https"):
                    return constant.TOOL_BAD_REDIRECT
                if not start_private and danger.is_private_host(urlparse(url).hostname or ""):
                    return constant.TOOL_PRIVATE_REDIRECT
                continue
            break
        else:
            return constant.TOOL_TOO_MANY_REDIRECTS
        raw = resp.raw.read(2_000_000, decode_content=True)
    except Exception as e:
        return constant.TOOL_FETCH_FAILED.format(e)

    ctype = resp.headers.get("Content-Type", "")
    if resp.status_code >= 400:
        return constant.TOOL_HTTP_ERROR.format(resp.status_code, url)
    text = raw.decode(resp.encoding or "utf-8", errors="replace")
    if "html" in ctype.lower() or text.lstrip().lower().startswith(("<!doctype", "<html")):
        parser = _TextExtractor()
        try:
            parser.feed(text)
        except Exception:
            pass
        text = "".join(parser.parts)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    truncated = len(text) > max_chars
    body = text[:max_chars]
    return constant.TOOL_FETCH_RESULT.format(url, resp.status_code, len(text), body) + (
        constant.TOOL_TRUNCATED.format(max_chars, len(text)) if truncated else ""
    )


def delete_file(args: dict) -> str:
    path = os.path.expanduser(args["path"])
    if not os.path.exists(path):
        return constant.TOOL_FILE_NOT_FOUND.format(path)
    try:
        backup_path = _make_backup(path)
        os.remove(path)
    except Exception as e:
        return constant.TOOL_DELETE_FAILED.format(e)
    return constant.TOOL_DELETED.format(path, backup_path)


def run_command(args: dict) -> str:
    command = args["command"]
    try:
        timeout = max(1, min(int(args.get("timeout", 60)), 600))  # the model may block for at most 10 minutes
    except (TypeError, ValueError):
        timeout = 60
    try:
        result = subprocess.run(
            command, shell=True, capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        return constant.TOOL_COMMAND_TIMEOUT.format(timeout)
    except Exception as e:
        return constant.TOOL_COMMAND_FAILED.format(e)

    output = constant.TOOL_COMMAND_RESULT.format(command, result.returncode)
    if result.stdout:
        output += f"--- stdout ---\n{result.stdout[-4000:]}\n"
    if result.stderr:
        output += f"--- stderr ---\n{result.stderr[-4000:]}\n"
    return output.strip()


# Provider-independent tool definitions in JSON Schema style.
TOOL_DEFINITIONS = [
    {
        "name": "get_current_datetime",
        "description": constant.DATETIME_DESCRIPTION,
        "parameters": {"type": "object", "properties": {}, "required": []},
        "danger": "none",
    },
    {
        "name": "read_file",
        "description": (
            constant.READ_FILE_DESCRIPTION
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": constant.PARAM_FILE_PATH},
                "start_line": {"type": "integer", "description": constant.PARAM_FIRST_LINE},
                "end_line": {"type": "integer", "description": constant.PARAM_LAST_LINE},
            },
            "required": ["path"],
        },
        "danger": "file_read",
    },
    {
        "name": "list_dir",
        "description": constant.LIST_DIR_DESCRIPTION,
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": constant.PARAM_DIRECTORY}},
            "required": [],
        },
        "danger": "file_read",
    },
    {
        "name": "grep",
        "description": (
            constant.GREP_DESCRIPTION
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": constant.PARAM_REGEX},
                "path": {"type": "string", "description": constant.PARAM_FILE_OR_DIRECTORY},
                "glob": {"type": "string", "description": constant.PARAM_FILENAME_FILTER},
                "ignore_case": {"type": "boolean", "description": constant.PARAM_IGNORE_CASE},
                "max_results": {"type": "integer", "description": constant.PARAM_MAX_RESULTS},
            },
            "required": ["pattern"],
        },
        "danger": "file_read",
    },
    {
        "name": "glob",
        "description": constant.GLOB_DESCRIPTION,
        "parameters": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": constant.PARAM_GLOB},
                "path": {"type": "string", "description": constant.PARAM_START_DIRECTORY},
            },
            "required": ["pattern"],
        },
        "danger": "file_read",
    },
    {
        "name": "web_fetch",
        "description": (
            constant.WEB_FETCH_DESCRIPTION
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": constant.PARAM_URL},
                "max_chars": {"type": "integer", "description": constant.PARAM_MAX_CHARS},
            },
            "required": ["url"],
        },
        "danger": "network",
    },
    {
        "name": "write_file",
        "description": constant.WRITE_FILE_DESCRIPTION,
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": constant.PARAM_FILE_PATH},
                "content": {"type": "string", "description": constant.PARAM_CONTENT},
            },
            "required": ["path", "content"],
        },
        "danger": "file_write",
    },
    {
        "name": "edit_file",
        "description": (
            constant.EDIT_FILE_DESCRIPTION
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": constant.PARAM_FILE_PATH},
                "old_string": {"type": "string", "description": constant.PARAM_OLD_STRING},
                "new_string": {"type": "string", "description": constant.PARAM_NEW_STRING},
                "replace_all": {"type": "boolean", "description": constant.PARAM_REPLACE_ALL},
            },
            "required": ["path", "old_string", "new_string"],
        },
        "danger": "file_write",
    },
    {
        "name": "delete_file",
        "description": constant.DELETE_FILE_DESCRIPTION,
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": constant.PARAM_FILE_PATH}},
            "required": ["path"],
        },
        "danger": "file_delete",
    },
    {
        "name": "run_command",
        "description": (
            constant.RUN_COMMAND_DESCRIPTION
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": constant.PARAM_COMMAND},
                "timeout": {"type": "integer", "description": constant.PARAM_TIMEOUT},
            },
            "required": ["command"],
        },
        "danger": "command",
    },
]

TOOL_IMPLEMENTATIONS = {
    "get_current_datetime": get_current_datetime,
    "read_file": read_file,
    "list_dir": list_dir,
    "write_file": write_file,
    "edit_file": edit_file,
    "grep": grep,
    "glob": glob_files,
    "web_fetch": web_fetch,
    "delete_file": delete_file,
    "run_command": run_command,
}
