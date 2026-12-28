"""Glob matching for unit names."""

import fnmatch
from typing import List


def matches_any(name: str, patterns: List[str]) -> bool:
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)
