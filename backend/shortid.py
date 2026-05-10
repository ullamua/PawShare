"""8-char alphanumeric short ID generator"""
import secrets
import string

ALPHABET = string.ascii_lowercase + string.digits


def generate(length: int = 8) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def slugify(text: str) -> str:
    safe = []
    for ch in text.strip().lower():
        if ch.isalnum():
            safe.append(ch)
        elif ch in (" ", "-", "_"):
            safe.append("-")
    slug = "".join(safe).strip("-")
    return slug or "video"
