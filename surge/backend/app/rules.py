"""Checks for personal information in text and reserved words in handles."""

import re
from pathlib import Path

_PHONE = re.compile(
    r"(?<!\d)(?:(?:\+91|0)[ -]?)?[6-9]\d{4}[ -]?\d{5}(?!\d)"
)
_AADHAAR = re.compile(r"(?<!\d)\d{4}[ -]?\d{4}[ -]?\d{4}(?!\d)")
_EMAIL = re.compile(
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
)

PERSONAL_INFO = (
    (_PHONE, "phone number"),
    (_AADHAAR, "Aadhaar-style number"),
    (_EMAIL, "email address"),
)

RESERVED_HANDLES = (
    "admin",
    "moderator",
    "surge",
    "official",
    "police",
    "government",
    "govt",
    "corporation",
    "mayor",
    "support",
)
DENYLIST_PATH = Path(__file__).resolve().parent.parent / "denylist.txt"
_HANDLE_MAP = str.maketrans(
    {"0": "o", "1": "i", "3": "e", "4": "a", "@": "a", "$": "s", "_": ""}
)


def find_personal_info(text: str | None) -> str | None:
    """Return the kind of personal information found, if any."""
    if not text:
        return None
    for pattern, kind in PERSONAL_INFO:
        if pattern.search(text):
            return kind
    return None


def normalize_handle(handle: str) -> str:
    """Lowercase a handle and undo common leet spellings."""
    return handle.lower().translate(_HANDLE_MAP)


def _load_denylist() -> tuple[str, ...]:
    if not DENYLIST_PATH.is_file():
        return ()
    words = []
    for line in DENYLIST_PATH.read_text(encoding="utf-8").splitlines():
        word = line.strip()
        if word and not word.startswith("#"):
            words.append(normalize_handle(word))
    return tuple(words)


DENYLIST_WORDS = _load_denylist()


def handle_is_allowed(handle: str) -> bool:
    """Reject handles that contain a reserved or denied word."""
    normalized = normalize_handle(handle)
    return not any(
        word in normalized for word in RESERVED_HANDLES + DENYLIST_WORDS
    )
