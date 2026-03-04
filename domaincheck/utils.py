from __future__ import annotations

import re


_HOST_RE = re.compile(
    r"^(?=.{1,253}$)(?!-)[A-Za-z0-9-]{1,63}(?<!-)(\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))*\.?$"
)


def normalize_domain(value: str) -> str:
    v = (value or "").strip().lower()
    v = re.sub(r"^https?://", "", v)
    v = v.split("/")[0]
    v = v.rstrip(".")
    return v


def is_valid_domain(value: str) -> bool:
    if not value:
        return False
    return _HOST_RE.match(value) is not None and "." in value
