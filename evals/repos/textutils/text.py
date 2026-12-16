import re


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def word_count(text: str) -> int:
    return len(text.split())


def truncate(text: str, n: int, suffix: str = "...") -> str:
    """Return text unchanged if it fits in n characters, else cut so the result (with suffix) is n long."""
    if len(text) <= n:
        return text
    return text[: n - len(suffix)] + suffix


def is_palindrome(s: str) -> bool:
    t = re.sub(r"[^a-z0-9]", "", s.lower())
    return t == t[::-1]


def caesar(text: str, shift: int) -> str:
    out = []
    for ch in text:
        if ch.isalpha():
            base = ord("A") if ch.isupper() else ord("a")
            out.append(chr((ord(ch) - base + shift) % 26 + base))
        else:
            out.append(ch)
    return "".join(out)
